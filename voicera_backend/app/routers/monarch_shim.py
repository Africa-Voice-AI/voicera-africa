"""Monarch speech shim.

Serves the internal "Msingi" speech contract (`/transcribe`, `/tts`,
`/tts/stream`, `/health`) that the web-agent voice channel and the telephony
voice server already speak, and translates each call to Monarch's hosted Sauti
model (`model=sauti`) on the Africa Compute Fund platform.

Point `MSINGI_STT_URL` and `MSINGI_TTS_URL` (on both the backend and the voice
server) at `https://<backend-host>/msingi` and set `MONARCH_API_KEY` in the
backend environment. Nothing else in either codebase changes; rollback is
flipping the two URLs back.

Contract differences bridged here:

| Internal (Msingi)                         | Monarch                                   |
|-------------------------------------------|-------------------------------------------|
| `POST /transcribe {audio_b64,language_id}`| `POST /v1/voice/transcribe` multipart+Bearer |
|   raw 16 kHz mono PCM16, base64           |   `file=` (WAV container)                  |
| `POST /tts {text,speaker,description}`    | `POST /v1/voice/speech` multipart+Bearer   |
|   -> raw WAV bytes                        |   -> JSON `{audio_base64,...}`             |
| `POST /tts/stream` -> NDJSON PCM frames   | (no streaming) -> synthesize then chunk    |
| `GET /health` (also the warmup trigger)   | fire a background warm request             |
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import wave
from typing import Iterator, Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.config import settings

logger = logging.getLogger(__name__)

# Transient upstream failures worth retrying: 502/503/504 while Sauti
# cold-starts, 429 when Monarch throttles.
_RETRYABLE_STATUS = {429, 502, 503, 504}
# Codes meaningful enough to pass straight back to the caller instead of 502.
_PASSTHROUGH_STATUS = {401, 402, 403, 404, 413, 429, 503}


def _retry_after_seconds(response: httpx.Response) -> Optional[float]:
    """Parse a ``Retry-After`` header (delta-seconds only); ``None`` if absent."""
    raw = response.headers.get("retry-after")
    if raw and raw.strip().isdigit():
        return min(float(raw.strip()), 30.0)
    return None


def _upstream_error(kind: str, response: httpx.Response) -> HTTPException:
    status = response.status_code if response.status_code in _PASSTHROUGH_STATUS else 502
    return HTTPException(status_code=status, detail=f"Monarch {kind} {response.status_code}: {response.text[:200]}")

router = APIRouter(prefix="/msingi", tags=["msingi-shim"])

STT_PATH = "/v1/voice/transcribe"
TTS_PATH = "/v1/voice/speech"
VOICES_PATH = "/v1/voice/voices"

# Agent configs carry Chatterbox-era speaker names; map them onto Monarch's
# Sauti voice catalogue. Unknown / "default" / empty -> MONARCH_DEFAULT_VOICE.
_VOICE_ALIASES = {
    "female": "voc_sauti_female",
    "female1": "voc_sauti_female",
    "female2": "voc_sauti_female2",
    "male": "voc_sauti_male",
}


# --- pure helpers (unit-tested in tests/test_monarch_shim.py) ----------------

def monarch_voice_id(speaker: Optional[str], default: str) -> str:
    if not speaker:
        return default
    value = str(speaker).strip()
    if value.lower().startswith("voc_"):
        return value
    return _VOICE_ALIASES.get(value.lower()) or default


def monarch_language(language_id: Optional[str]) -> Optional[str]:
    """Normalize a caller language hint; ``None`` means let Monarch auto-detect."""
    if not language_id:
        return None
    value = str(language_id).strip().lower()
    if value in ("", "auto", "any", "mul", "multi", "und"):
        return None
    return value[:5]


def pcm16_to_wav(pcm: bytes, sample_rate: int = 16000) -> bytes:
    """Wrap raw mono s16le PCM in a WAV container for Monarch's file upload."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(pcm)
    return buffer.getvalue()


def wav_to_pcm16(wav_bytes: bytes) -> tuple[bytes, int]:
    """Return (mono s16le PCM, sample_rate) from a PCM16 WAV."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as reader:
        if reader.getsampwidth() != 2:
            raise ValueError(f"expected 16-bit PCM WAV, got sampwidth={reader.getsampwidth()}")
        sample_rate = reader.getframerate()
        channels = reader.getnchannels()
        frames = reader.readframes(reader.getnframes())
    if channels > 1:
        import numpy as np

        interleaved = np.frombuffer(frames, dtype="<i2").reshape(-1, channels)
        frames = interleaved.mean(axis=1).astype("<i2").tobytes()
    return frames, sample_rate


def ndjson_pcm_frames(pcm: bytes, sample_rate: int, chunk_ms: int = 500) -> Iterator[str]:
    """Slice PCM into the NDJSON audio frames the Msingi stream consumers parse."""
    bytes_per_chunk = max(2, int(sample_rate * 2 * chunk_ms / 1000)) & ~1
    for start in range(0, len(pcm), bytes_per_chunk):
        chunk = pcm[start : start + bytes_per_chunk]
        if not chunk:
            continue
        yield json.dumps(
            {
                "audio": base64.b64encode(chunk).decode("ascii"),
                "sample_rate": sample_rate,
                "samples": len(chunk) // 2,
            }
        ) + "\n"
    yield json.dumps({"done": True}) + "\n"


# --- Monarch client --------------------------------------------------------

def _monarch_headers() -> dict:
    if not settings.MONARCH_API_KEY:
        raise HTTPException(status_code=503, detail="MONARCH_API_KEY is not configured")
    return {"Authorization": f"Bearer {settings.MONARCH_API_KEY}"}


async def _monarch_post(
    path: str,
    fields: dict,
    file: Optional[tuple] = None,
    *,
    timeout: Optional[float] = None,
    retries: Optional[int] = None,
) -> httpx.Response:
    # Monarch's docs use `curl -F`, i.e. multipart/form-data even without a file.
    parts: dict = {key: (None, str(value)) for key, value in fields.items()}
    if file is not None:
        parts["file"] = file
    url = settings.MONARCH_BASE_URL.rstrip("/") + path
    attempts = (settings.MONARCH_RETRIES if retries is None else retries) + 1
    last_exc: Optional[Exception] = None
    async with httpx.AsyncClient(timeout=timeout or settings.MONARCH_TIMEOUT_S) as client:
        for attempt in range(1, attempts + 1):
            response: Optional[httpx.Response] = None
            try:
                response = await client.post(url, files=parts, headers=_monarch_headers())
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                logger.warning("Monarch %s network error (attempt %d/%d): %s", path, attempt, attempts, exc)

            if response is not None:
                if response.status_code not in _RETRYABLE_STATUS or attempt == attempts:
                    return response
                throttled = response.status_code == 429
                logger.warning(
                    "Monarch %s returned %d (attempt %d/%d) — %s",
                    path, response.status_code, attempt, attempts,
                    "throttled" if throttled else "Sauti likely cold-starting",
                )
            else:
                throttled = False

            if attempt < attempts:
                retry_after = _retry_after_seconds(response) if response is not None else None
                base = 5 if throttled else 2
                await asyncio.sleep(retry_after if retry_after is not None else min(base * attempt, 15))
    raise HTTPException(status_code=502, detail=f"Monarch {path} unreachable: {last_exc}")


async def _monarch_transcribe(audio_b64: str, language_id: Optional[str]) -> str:
    wav = pcm16_to_wav(base64.b64decode(audio_b64), settings.MONARCH_STT_SAMPLE_RATE)
    fields = {"model": settings.MONARCH_MODEL, "diarize": "false", "timestamps": "false"}
    language = monarch_language(language_id)
    if language:
        fields["language"] = language
    response = await _monarch_post(STT_PATH, fields, file=("audio.wav", wav, "audio/wav"))
    if response.status_code != 200:
        raise _upstream_error("STT", response)
    return (response.json().get("text") or "").strip()


async def _monarch_speech(text: str, speaker: Optional[str]) -> bytes:
    fields = {
        "model": settings.MONARCH_MODEL,
        "text": text,
        "voice_id": monarch_voice_id(speaker, settings.MONARCH_DEFAULT_VOICE),
        "format": "wav",
    }
    if settings.MONARCH_TTS_LANGUAGE:
        fields["language"] = settings.MONARCH_TTS_LANGUAGE
    response = await _monarch_post(TTS_PATH, fields)
    if response.status_code != 200:
        raise _upstream_error("TTS", response)
    audio_b64 = response.json().get("audio_base64")
    if not audio_b64:
        raise HTTPException(status_code=502, detail="Monarch TTS returned no audio")
    return base64.b64decode(audio_b64)


async def _warm() -> None:
    """Fire small requests until Sauti is up so the first real turn isn't cold.

    Monarch's edge times out at ~60 s while a cold worker takes minutes, so this
    rides through the 502s with a larger retry budget than a live request gets.
    """
    fields = {
        "model": settings.MONARCH_MODEL,
        "text": "Habari.",
        "voice_id": settings.MONARCH_DEFAULT_VOICE,
        "format": "wav",
    }
    try:
        await _monarch_post(TTS_PATH, fields, retries=settings.MONARCH_WARM_RETRIES)
    except Exception:  # best-effort; the caller's own retry handles a real outage
        pass


# --- endpoints (the Msingi contract) --------------------------------------

class TranscribeRequest(BaseModel):
    audio_b64: str = Field(..., description="raw 16 kHz mono PCM16, base64")
    language_id: str = Field(default="sw")


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)
    speaker: str = Field(default="default")
    description: str = Field(default="")
    play_steps_in_s: float = Field(default=0.5, gt=0, le=5.0)


@router.post("/transcribe")
async def transcribe(request: TranscribeRequest) -> dict:
    try:
        text = await _monarch_transcribe(request.audio_b64, request.language_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Monarch STT error: {exc}")
    return {"text": text}


@router.post("/tts")
async def tts(request: TTSRequest) -> Response:
    audio = await _monarch_speech(request.text, request.speaker)
    return Response(content=audio, media_type="audio/wav")


@router.post("/tts/stream")
async def tts_stream(request: TTSRequest) -> StreamingResponse:
    async def generate():
        try:
            wav = await _monarch_speech(request.text, request.speaker)
            pcm, sample_rate = wav_to_pcm16(wav)
        except HTTPException as exc:
            yield json.dumps({"error": str(exc.detail)}) + "\n"
            return
        except Exception as exc:
            yield json.dumps({"error": f"Monarch TTS error: {exc}"}) + "\n"
            return
        for line in ndjson_pcm_frames(pcm, sample_rate, int(request.play_steps_in_s * 1000)):
            yield line

    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/health")
async def health(background_tasks: BackgroundTasks) -> dict:
    configured = bool(settings.MONARCH_API_KEY)
    if configured:
        background_tasks.add_task(_warm)
    return {
        "status": "healthy" if configured else "unconfigured",
        "provider": "monarch",
        "model": settings.MONARCH_MODEL,
        "base_url": settings.MONARCH_BASE_URL,
    }


@router.get("/voices")
async def voices() -> Response:
    # Even the catalogue call blocks on Sauti warmup, so give it the full budget.
    async with httpx.AsyncClient(timeout=settings.MONARCH_TIMEOUT_S) as client:
        response = await client.get(
            settings.MONARCH_BASE_URL.rstrip("/") + VOICES_PATH,
            params={"model": settings.MONARCH_MODEL},
            headers=_monarch_headers(),
        )
    return Response(content=response.content, status_code=response.status_code, media_type="application/json")
