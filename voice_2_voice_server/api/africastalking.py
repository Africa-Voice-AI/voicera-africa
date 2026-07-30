"""Africa's Talking Voice integration (turn-based conversation loop).

Africa's Talking has no websocket media streaming, so live agents run as a
Record/Play loop: the caller speaks, AT records and posts the recording URL to
our callback, we run ASR -> LLM -> TTS, and reply with XML that plays the
agent's answer and records the next turn.

Setup:
  1. In the AT dashboard, point your voice number's callback URL at:
       {JOHNAIC_SERVER_URL}/at/answer?agent_id=<agent_id>
  2. Set AT_USERNAME / AT_API_KEY in .env (needed for outbound calls only).

The same agent configs, Msingi STT/TTS services (MSINGI_STT_URL/MSINGI_TTS_URL),
and per-org OpenAI integration keys used by the streaming pipeline are reused.
"""

import base64
import io
import json
import os
import time
import uuid
from pathlib import Path
from typing import Optional

import numpy as np
import requests
from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import FileResponse, Response
from loguru import logger

from .backend_utils import fetch_agent_config_from_backend, fetch_integration_key

router = APIRouter(prefix="/at", tags=["africastalking"])

AUDIO_DIR = Path(__file__).parent.parent / "storage" / "at_audio"
AUDIO_DIR.mkdir(parents=True, exist_ok=True)

AT_VOICE_API = "https://voice.africastalking.com/call"

# In-memory conversation state per AT call session
_sessions: dict[str, dict] = {}
_SESSION_TTL_S = 1800


def _public_url() -> str:
    return os.getenv("JOHNAIC_SERVER_URL", "http://localhost:7860").rstrip("/")


def _xml(content: str) -> Response:
    body = f'<?xml version="1.0" encoding="UTF-8"?><Response>{content}</Response>'
    return Response(content=body, media_type="application/xml")


def _record_action(agent_id: str) -> str:
    callback = f"{_public_url()}/at/answer?agent_id={agent_id}"
    return (
        f'<Record finishOnKey="#" maxLength="20" timeout="5" trimSilence="true" '
        f'playBeep="false" callbackUrl="{callback}"/>'
    )


def _cleanup_sessions() -> None:
    now = time.time()
    stale = [sid for sid, s in _sessions.items() if now - s["updated"] > _SESSION_TTL_S]
    for sid in stale:
        _sessions.pop(sid, None)


def _get_session(session_id: str, agent_id: str) -> dict:
    _cleanup_sessions()
    session = _sessions.get(session_id)
    if session is None:
        session = {"history": [], "agent_config": None, "agent_id": agent_id, "updated": time.time()}
        _sessions[session_id] = session
    session["updated"] = time.time()
    return session


async def _agent_config(session: dict) -> dict:
    if session["agent_config"] is None:
        session["agent_config"] = await fetch_agent_config_from_backend(session["agent_id"])
    return session["agent_config"]


def _download_recording(url: str) -> bytes:
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    return response.content


def _decode_to_pcm16k(audio_bytes: bytes) -> bytes:
    """Decode AT recording (wav/mp3) to 16 kHz mono s16le PCM."""
    import soundfile as sf

    data, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if sr != 16000:
        target_len = int(len(mono) / sr * 16000)
        mono = np.interp(
            np.linspace(0, len(mono) - 1, target_len), np.arange(len(mono)), mono
        )
    return (np.clip(mono, -1.0, 1.0) * 32767).astype(np.int16).tobytes()


def _transcribe(pcm16k: bytes) -> str:
    stt_url = (os.getenv("MSINGI_STT_URL") or "").rstrip("/")
    response = requests.post(
        f"{stt_url}/transcribe",
        json={"audio_b64": base64.b64encode(pcm16k).decode(), "language_id": "sw"},
        timeout=300,
    )
    response.raise_for_status()
    return (response.json().get("text") or "").strip()


def _llm_reply(agent_config: dict, history: list, transcript: str) -> str:
    from openai import OpenAI

    org_id = agent_config.get("org_id")
    api_key = None
    if org_id:
        api_key = fetch_integration_key(org_id, "OpenAI")
    api_key = api_key or os.getenv("OPENAI_API_KEY")
    if not api_key:
        return (
            "Samahani, huduma ya akili bandia haijasanidiwa bado. "
            "Tafadhali wasiliana na msimamizi."
        )

    llm_config = agent_config.get("llm_model") or {}
    llm_args = llm_config.get("args") or {}
    model = llm_config.get("model") or "gpt-4o-mini"
    try:
        max_tokens = max(64, min(int(llm_args.get("max_tokens", 220)), 600))
    except (TypeError, ValueError):
        max_tokens = 220
    try:
        temperature = max(0.0, min(float(llm_args.get("temperature", 0.2)), 2.0))
    except (TypeError, ValueError):
        temperature = 0.2
    system_prompt = agent_config.get("system_prompt") or (
        "Wewe ni msaidizi wa sauti anayezungumza Kiswahili sanifu. "
        "Jibu kwa ufupi, sentensi moja hadi mbili."
    )

    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(history[-12:])
    messages.append({"role": "user", "content": transcript})

    client = OpenAI(api_key=api_key)
    # Cap is a safety net only - a tight cap truncates Swahili mid-sentence
    completion = client.chat.completions.create(
        model=model, messages=messages, max_tokens=max_tokens, temperature=temperature
    )
    choice = completion.choices[0]
    reply = (choice.message.content or "").strip()
    if choice.finish_reason == "length":
        import re as _re

        match = _re.search(r"^(.*[.!?])[^.!?]*$", reply, flags=_re.S)
        if match and len(match.group(1)) >= len(reply) * 0.4:
            reply = match.group(1).strip()
    return reply


def _synthesize_to_file(agent_config: dict, text: str) -> Optional[str]:
    """TTS via the Msingi /tts interface (full WAV); returns served file name."""
    tts_url = (os.getenv("MSINGI_TTS_URL") or "").rstrip("/")
    tts_config = agent_config.get("tts_model") or {}
    payload = {
        "text": text,
        "speaker": tts_config.get("speaker") or "default",
        "description": tts_config.get("description") or "A clear, natural Swahili voice.",
    }
    response = requests.post(f"{tts_url}/tts", json=payload, timeout=600)
    response.raise_for_status()
    if not response.content:
        return None

    name = f"{uuid.uuid4().hex}.wav"
    (AUDIO_DIR / name).write_bytes(response.content)
    return name


@router.api_route("/answer", methods=["GET", "POST"])
async def at_answer(request: Request, agent_id: str = "kliniki_huduma"):
    """Africa's Talking voice callback: greets on call start, then loops turns."""
    form = await request.form()
    data = {key: str(value) for key, value in form.items()}
    session_id = data.get("sessionId", "unknown")
    is_active = data.get("isActive", "1")
    recording_url = data.get("recordingUrl") or ""

    logger.info(
        f"AT callback: session={session_id} active={is_active} "
        f"caller={data.get('callerNumber')} recording={'yes' if recording_url else 'no'}"
    )

    if is_active == "0":
        _sessions.pop(session_id, None)
        return Response(status_code=200)

    session = _get_session(session_id, agent_id)
    try:
        agent_config = await _agent_config(session)
    except Exception as exc:
        logger.error(f"AT: failed to fetch agent config for {agent_id}: {exc}")
        return _xml('<Say voice="woman">Samahani, huduma haipatikani kwa sasa.</Say>')

    try:
        if not recording_url:
            # Call start: play the agent's greeting, then record the caller
            greeting = agent_config.get("greeting_message") or "Habari! Karibu."
            name = _synthesize_to_file(agent_config, greeting)
            session["history"].append({"role": "assistant", "content": greeting})
            if name is None:
                return _xml(f'<Say voice="woman">{greeting}</Say>{_record_action(agent_id)}')
            return _xml(
                f'<Play url="{_public_url()}/at/audio/{name}"/>{_record_action(agent_id)}'
            )

        # Conversation turn
        pcm = _decode_to_pcm16k(_download_recording(recording_url))
        transcript = _transcribe(pcm)
        logger.info(f"AT session={session_id} caller said: {transcript!r}")
        if not transcript:
            name = _synthesize_to_file(
                agent_config, "Samahani, sikukusikia vizuri. Tafadhali rudia."
            )
            play = (
                f'<Play url="{_public_url()}/at/audio/{name}"/>'
                if name
                else '<Say voice="woman">Samahani, sikukusikia vizuri.</Say>'
            )
            return _xml(f"{play}{_record_action(agent_id)}")

        reply = _llm_reply(agent_config, session["history"], transcript)
        logger.info(f"AT session={session_id} agent reply: {reply!r}")
        session["history"].append({"role": "user", "content": transcript})
        session["history"].append({"role": "assistant", "content": reply})

        name = _synthesize_to_file(agent_config, reply)
        play = (
            f'<Play url="{_public_url()}/at/audio/{name}"/>'
            if name
            else f'<Say voice="woman">{reply}</Say>'
        )
        return _xml(f"{play}{_record_action(agent_id)}")
    except Exception as exc:
        logger.error(f"AT turn failed: {exc}")
        return _xml(
            '<Say voice="woman">Samahani, kuna hitilafu ya kiufundi. '
            "Tafadhali jaribu tena baadaye.</Say>"
        )


@router.get("/audio/{name}")
async def at_audio(name: str):
    """Serve synthesized reply audio for AT's Play action."""
    path = (AUDIO_DIR / name).resolve()
    if not path.is_file() or path.parent != AUDIO_DIR.resolve():
        return Response(status_code=404)
    return FileResponse(path, media_type="audio/wav")


@router.post("/call")
async def at_outbound_call(request: Request):
    """Initiate an outbound call via Africa's Talking."""
    body = await request.json()
    to_number = body.get("to")
    agent_id = body.get("agent_id", "kliniki_huduma")
    username = os.getenv("AT_USERNAME")
    api_key = os.getenv("AT_API_KEY")
    caller_id = os.getenv("AT_CALLER_ID")
    if not (username and api_key and caller_id):
        return {"status": "fail", "message": "AT_USERNAME / AT_API_KEY / AT_CALLER_ID not configured"}
    if not to_number:
        return {"status": "fail", "message": "'to' number is required"}

    response = requests.post(
        AT_VOICE_API,
        headers={"apiKey": api_key, "Accept": "application/json"},
        data={"username": username, "to": to_number, "from": caller_id},
        timeout=30,
    )
    logger.info(f"AT outbound call to {to_number} for agent {agent_id}: {response.status_code}")
    try:
        return {"status": "success", "response": response.json()}
    except ValueError:
        return {"status": "success", "response": response.text}
