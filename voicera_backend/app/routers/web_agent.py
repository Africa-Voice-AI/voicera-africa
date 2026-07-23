"""Web voice channel for VoicERA agents.

Lets people talk to any configured agent from a browser (no telephony): the
client sends 16 kHz mono PCM16 audio, we run Sauti ASR -> LLM (the org's
OpenAI key) -> Sauti TTS, and return the spoken reply plus per-stage latency.

Reuses the same agent configs, Msingi speech services, and per-org integration
keys as the phone channel. Public (no auth) so demos can be shared.
"""

import base64
import time
from typing import Any, Dict, List, Optional

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.config import settings
from app.services import agent_service, integration_service

router = APIRouter(prefix="/web-agent", tags=["web-agent"])

DEFAULT_SYSTEM_PROMPT = (
    "Wewe ni msaidizi wa sauti anayezungumza Kiswahili sanifu. "
    "Jibu kwa ufupi, sentensi moja hadi mbili."
)


class ConverseRequest(BaseModel):
    audio_b64: str = Field(..., description="16 kHz mono PCM16 audio, base64")
    history: List[Dict[str, str]] = Field(default_factory=list)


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
        completion = client.chat.completions.create(
            model=model, messages=messages, max_tokens=180, temperature=0.6
        )
        reply = (completion.choices[0].message.content or "").strip()
        if not reply:
            raise RuntimeError("empty completion")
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
    if len(audio_bytes) < 3200:  # < 0.1s of 16k PCM16
        return {"transcript": "", "reply": "", "audio_b64": None,
                "llm_used": False, "error": "Sauti fupi mno / audio too short"}

    t0 = time.perf_counter()
    try:
        transcript = _transcribe(request.audio_b64, config.get("language_id", "sw"))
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

    t2 = time.perf_counter()
    audio_b64 = None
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
            "tts_s": round(tts_s, 2),
            "total_s": round(asr_s + llm_s + tts_s, 2),
        },
        "error": error,
    }
