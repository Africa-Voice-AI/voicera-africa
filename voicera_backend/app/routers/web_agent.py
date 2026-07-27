"""Web voice channel for VoicERA agents.

Lets people talk to any configured agent from a browser (no telephony): the
client sends 16 kHz mono PCM16 audio, we run Sauti ASR -> LLM (the org's
OpenAI key) -> Sauti TTS, and return the spoken reply plus per-stage latency.

Reuses the same agent configs, Msingi speech services, and per-org integration
keys as the phone channel. Public (no auth) so demos can be shared.
"""

import base64
import json
import re
import time
from typing import Any, Dict, List, Optional

import requests
from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.services import agent_service, integration_service

router = APIRouter(prefix="/web-agent", tags=["web-agent"])

DEFAULT_SYSTEM_PROMPT = (
    "Wewe ni msaidizi wa sauti anayezungumza Kiswahili sanifu. "
    "Jibu kwa ufupi, sentensi moja hadi mbili."
)


class ConverseRequest(BaseModel):
    audio_b64: str = Field(..., description="audio, base64")
    mime_type: str = Field(
        default="audio/pcm",
        description="audio/pcm = raw 16k mono PCM16; anything else (webm/ogg/mp4/wav) is decoded with ffmpeg",
    )
    history: List[Dict[str, str]] = Field(default_factory=list)
    speak: bool = Field(
        default=True,
        description="False = return transcript+reply fast; client fetches voice via /speak",
    )


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    history: List[Dict[str, str]] = Field(default_factory=list)
    speak: bool = Field(default=False, description="also synthesize the reply")


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)


def _agent_config(agent_id: str) -> Dict[str, Any]:
    doc = agent_service.fetch_agent_config_by_id(agent_id)
    if not doc:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found")
    config = dict(doc.get("agent_config") or {})
    config["org_id"] = doc.get("org_id")
    config["agent_type"] = doc.get("agent_type")
    return config


def _decode_to_pcm16k_b64(audio_bytes: bytes) -> str:
    """Decode any browser audio container (webm/ogg/mp4/wav) to 16 kHz mono
    PCM16 via ffmpeg, returned base64 for the Sauti ASR."""
    import subprocess
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as handle:
        handle.write(audio_bytes)
        src = handle.name
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", src,
             "-ac", "1", "-ar", "16000", "-f", "s16le", "-acodec", "pcm_s16le", "-"],
            capture_output=True,
            timeout=60,
        )
        if result.returncode != 0:
            raise HTTPException(
                status_code=400,
                detail=f"Could not decode audio: {result.stderr.decode('utf-8', 'ignore')[:200]}",
            )
        return base64.b64encode(result.stdout).decode("utf-8")
    finally:
        import os as _os

        _os.unlink(src)


def _transcribe(audio_b64: str, language_id: str = "sw") -> str:
    url = settings.MSINGI_STT_URL.rstrip("/") + "/transcribe"
    response = requests.post(
        url, json={"audio_b64": audio_b64, "language_id": language_id}, timeout=300
    )
    response.raise_for_status()
    return (response.json().get("text") or "").strip()


def _llm_reply(
    config: Dict[str, Any], history: List[Dict[str, str]], transcript: str
) -> tuple[str, bool, Optional[str]]:
    org_id = config.get("org_id")
    api_key = integration_service.get_openai_api_key_for_org(org_id) if org_id else None
    if not api_key:
        return (f"Nimekusikia ukisema: {transcript}", False,
                "OpenAI key haijawekwa kwenye Integrations")
    try:
        from openai import OpenAI

        model = (config.get("llm_model") or {}).get("model") or "gpt-4o"
        system_prompt = config.get("system_prompt") or DEFAULT_SYSTEM_PROMPT
        messages = [{"role": "system", "content": system_prompt}]
        for turn in history[-12:]:
            if turn.get("role") in ("user", "assistant") and turn.get("content"):
                messages.append({"role": turn["role"], "content": str(turn["content"])[:2000]})
        messages.append({"role": "user", "content": transcript})

        client = OpenAI(api_key=api_key)
        # Brevity comes from the prompt; the cap is only a safety net. Swahili
        # tokenizes heavily, so a tight cap truncates mid-sentence.
        completion = client.chat.completions.create(
            model=model, messages=messages, max_tokens=300, temperature=0.7
        )
        choice = completion.choices[0]
        reply = (choice.message.content or "").strip()
        if not reply:
            raise RuntimeError("empty completion")
        # If the cap was still hit, never speak a half-sentence: trim to the
        # last complete sentence boundary.
        if choice.finish_reason == "length":
            import re

            match = re.search(r"^(.*[.!?])[^.!?]*$", reply, flags=re.S)
            if match and len(match.group(1)) >= len(reply) * 0.4:
                reply = match.group(1).strip()
        return reply, True, None
    except Exception as exc:  # keep the voice loop alive on any LLM failure
        return f"Nimekusikia ukisema: {transcript}", False, f"LLM error: {exc}"


def _synthesize(config: Dict[str, Any], text: str) -> Optional[str]:
    url = settings.MSINGI_TTS_URL.rstrip("/") + "/tts"
    tts_config = config.get("tts_model") or {}
    payload = {
        "text": text,
        "speaker": tts_config.get("speaker") or "default",
        "description": tts_config.get("description") or "A clear, natural Swahili voice.",
    }
    response = requests.post(url, json=payload, timeout=600)
    response.raise_for_status()
    if not response.content:
        return None
    return base64.b64encode(response.content).decode("utf-8")


@router.get("/{agent_id}")
def get_web_agent(agent_id: str) -> Dict[str, Any]:
    """Public metadata for initializing the web voice UI."""
    config = _agent_config(agent_id)
    org_id = config.get("org_id")
    return {
        "agent_id": agent_id,
        "agent_type": config.get("agent_type"),
        "language": config.get("language"),
        "greeting_message": config.get("greeting_message") or "Habari! Nikusaidieje?",
        "voice": (config.get("tts_model") or {}).get("speaker") or "default",
        "llm_configured": bool(
            org_id and integration_service.get_openai_api_key_for_org(org_id)
        ),
    }


@router.post("/{agent_id}/chat")
def chat(agent_id: str, request: ChatRequest) -> Dict[str, Any]:
    """Text conversation turn (instant - no audio). Optionally speaks the reply."""
    config = _agent_config(agent_id)
    t0 = time.perf_counter()
    reply, llm_used, error = _llm_reply(config, request.history, request.message)
    llm_s = time.perf_counter() - t0

    audio_b64 = None
    tts_s = None
    if request.speak:
        t1 = time.perf_counter()
        try:
            audio_b64 = _synthesize(config, reply)
        except Exception as exc:
            error = f"{error + ' | ' if error else ''}TTS error: {exc}"
        tts_s = round(time.perf_counter() - t1, 2)

    return {
        "reply": reply,
        "llm_used": llm_used,
        "audio_b64": audio_b64,
        "timings": {"llm_s": round(llm_s, 2), **({"tts_s": tts_s} if tts_s is not None else {})},
        "error": error,
    }


class StreamRequest(BaseModel):
    message: Optional[str] = Field(default=None, max_length=4000)
    audio_b64: Optional[str] = None
    mime_type: str = "audio/wav"
    history: List[Dict[str, str]] = Field(default_factory=list)
    speak: bool = True


@router.post("/{agent_id}/stream")
def stream_turn(agent_id: str, request: StreamRequest):
    """One streaming conversation turn, the way modern voice modes do it:

    NDJSON events - transcript first (voice input), then LLM token deltas as
    they generate, and per-sentence TTS audio pipelined so the first sentence
    is speaking while the rest is still being generated.
    """
    config = _agent_config(agent_id)

    def ev(obj: Dict[str, Any]) -> str:
        return json.dumps(obj, ensure_ascii=False) + "\n"

    def gen():
        import concurrent.futures

        t_start = time.perf_counter()
        transcript = (request.message or "").strip()
        asr_s = None

        if request.audio_b64:
            audio_bytes = base64.b64decode(request.audio_b64)
            if len(audio_bytes) < 2000:
                yield ev({"type": "error", "error": "Sauti fupi mno / audio too short"})
                return
            try:
                pcm_b64 = (
                    request.audio_b64
                    if request.mime_type in ("audio/pcm", "pcm16")
                    else _decode_to_pcm16k_b64(audio_bytes)
                )
                t0 = time.perf_counter()
                transcript = _transcribe(pcm_b64, config.get("language_id", "sw"))
                asr_s = round(time.perf_counter() - t0, 2)
            except HTTPException as exc:
                yield ev({"type": "error", "error": str(exc.detail)})
                return
            except Exception as exc:
                yield ev({"type": "error", "error": f"ASR error: {exc}"})
                return
            if not transcript:
                yield ev({"type": "error", "error": "Sikukusikia / no speech recognized",
                          "asr_s": asr_s})
                return
            yield ev({"type": "transcript", "text": transcript, "asr_s": asr_s})

        if not transcript:
            yield ev({"type": "error", "error": "Empty message"})
            return

        org_id = config.get("org_id")
        api_key = integration_service.get_openai_api_key_for_org(org_id) if org_id else None

        # Serialize synthesis: the GPU processes concurrent requests by sharing
        # capacity, so overlapping sentence 2 with sentence 1 delays the first
        # audio - which is the only latency the user actually feels. Generation
        # runs at ~1x realtime, so later sentences still keep up with playback.
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        futures: List[concurrent.futures.Future] = []
        emitted = 0
        first_audio_s: Optional[float] = None

        def synth(text: str) -> Optional[str]:
            try:
                return _synthesize(config, text)
            except Exception:
                return None

        def ready_events(block: bool):
            """Emit queued sentence audio in order; non-blocking unless asked."""
            nonlocal emitted, first_audio_s
            while emitted < len(futures):
                fut = futures[emitted]
                if not (block or fut.done()):
                    break
                audio = fut.result()
                if audio and first_audio_s is None:
                    first_audio_s = round(time.perf_counter() - t_start, 2)
                if audio:
                    yield ev({"type": "sentence_audio", "index": emitted, "audio_b64": audio})
                emitted += 1

        reply = ""
        llm_used = False
        error: Optional[str] = None
        t1 = time.perf_counter()

        if not api_key:
            reply = f"Nimekusikia ukisema: {transcript}"
            error = "OpenAI key haijawekwa kwenye Integrations"
            yield ev({"type": "delta", "text": reply})
            if request.speak:
                futures.append(executor.submit(synth, reply))
        else:
            try:
                from openai import OpenAI

                model = (config.get("llm_model") or {}).get("model") or "gpt-4o"
                system_prompt = config.get("system_prompt") or DEFAULT_SYSTEM_PROMPT
                messages = [{"role": "system", "content": system_prompt}]
                for turn in request.history[-12:]:
                    if turn.get("role") in ("user", "assistant") and turn.get("content"):
                        messages.append(
                            {"role": turn["role"], "content": str(turn["content"])[:2000]}
                        )
                messages.append({"role": "user", "content": transcript})

                client = OpenAI(api_key=api_key)
                completion = client.chat.completions.create(
                    model=model, messages=messages, max_tokens=300,
                    temperature=0.7, stream=True,
                )
                llm_used = True
                sentence_buf = ""
                for chunk in completion:
                    delta = (
                        chunk.choices[0].delta.content
                        if chunk.choices and chunk.choices[0].delta
                        else None
                    )
                    if not delta:
                        continue
                    reply += delta
                    sentence_buf += delta
                    yield ev({"type": "delta", "text": delta})
                    # Pipeline TTS: synthesize each sentence as soon as it
                    # completes. For the FIRST utterance also break at a clause
                    # boundary (comma/colon) so speech starts on a short phrase
                    # instead of waiting for a whole sentence - TTS time scales
                    # with length, so this is the biggest cut to time-to-voice.
                    while request.speak:
                        pattern = (
                            r"^(.{12,}?[,;:.!?])(\s+)" if not futures
                            else r"^(.+?[.!?])(\s+)"
                        )
                        match = re.search(pattern, sentence_buf, flags=re.S)
                        if not match:
                            break
                        sentence = match.group(1).strip()
                        sentence_buf = sentence_buf[match.end():]
                        if sentence:
                            futures.append(executor.submit(synth, sentence))
                    yield from ready_events(block=False)
                if request.speak and sentence_buf.strip():
                    futures.append(executor.submit(synth, sentence_buf.strip()))
            except Exception as exc:
                error = f"LLM error: {exc}"
                if not reply:
                    llm_used = False
                    reply = f"Nimekusikia ukisema: {transcript}"
                    yield ev({"type": "delta", "text": reply})
                    if request.speak:
                        futures.append(executor.submit(synth, reply))

        llm_s = round(time.perf_counter() - t1, 2)
        yield from ready_events(block=True)
        executor.shutdown(wait=False)

        timings: Dict[str, Any] = {"llm_s": llm_s,
                                   "total_s": round(time.perf_counter() - t_start, 2)}
        if asr_s is not None:
            timings["asr_s"] = asr_s
        if first_audio_s is not None:
            timings["ttfa_s"] = first_audio_s
        yield ev({"type": "done", "reply": reply, "llm_used": llm_used,
                  "error": error, "timings": timings})

    return StreamingResponse(
        gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{agent_id}/speak")
def speak(agent_id: str, request: SpeakRequest) -> Dict[str, Any]:
    """Synthesize text in the agent's voice. Used by the UI as a background
    fetch so text replies are never blocked by TTS (incl. GPU cold starts)."""
    config = _agent_config(agent_id)
    t0 = time.perf_counter()
    try:
        audio_b64 = _synthesize(config, request.text)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"TTS error: {exc}")
    return {"audio_b64": audio_b64, "tts_s": round(time.perf_counter() - t0, 2)}


@router.post("/{agent_id}/converse")
def converse(agent_id: str, request: ConverseRequest) -> Dict[str, Any]:
    """One conversation turn: audio in -> transcript, spoken reply, timings."""
    config = _agent_config(agent_id)
    audio_bytes = base64.b64decode(request.audio_b64)
    if len(audio_bytes) < 2000:
        return {"transcript": "", "reply": "", "audio_b64": None,
                "llm_used": False, "error": "Sauti fupi mno / audio too short"}

    pcm_b64 = request.audio_b64
    if request.mime_type not in ("audio/pcm", "pcm16"):
        pcm_b64 = _decode_to_pcm16k_b64(audio_bytes)

    t0 = time.perf_counter()
    try:
        transcript = _transcribe(pcm_b64, config.get("language_id", "sw"))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ASR error: {exc}")
    asr_s = time.perf_counter() - t0

    if not transcript:
        return {"transcript": "", "reply": "", "audio_b64": None,
                "llm_used": False, "error": "Sikukusikia / no speech recognized",
                "timings": {"asr_s": round(asr_s, 2)}}

    t1 = time.perf_counter()
    reply, llm_used, error = _llm_reply(config, request.history, transcript)
    llm_s = time.perf_counter() - t1

    audio_b64 = None
    tts_s = 0.0
    if request.speak:
        t2 = time.perf_counter()
        try:
            audio_b64 = _synthesize(config, reply)
        except Exception as exc:
            error = f"{error + ' | ' if error else ''}TTS error: {exc}"
        tts_s = time.perf_counter() - t2

    return {
        "transcript": transcript,
        "reply": reply,
        "llm_used": llm_used,
        "audio_b64": audio_b64,
        "timings": {
            "asr_s": round(asr_s, 2),
            "llm_s": round(llm_s, 2),
            **({"tts_s": round(tts_s, 2)} if request.speak else {}),
            "total_s": round(asr_s + llm_s + tts_s, 2),
        },
        "error": error,
    }


@router.post("/warmup")
def warmup(background_tasks: BackgroundTasks) -> Dict[str, Any]:
    """Fire-and-forget pings that wake the GPU speech containers, so the
    first spoken turn doesn't pay the cold-start. Called when a chat opens."""

    def _ping(url: str) -> None:
        try:
            requests.get(url.rstrip("/") + "/health", timeout=300)
        except Exception:
            pass

    background_tasks.add_task(_ping, settings.MSINGI_STT_URL)
    background_tasks.add_task(_ping, settings.MSINGI_TTS_URL)
    return {"status": "warming"}
