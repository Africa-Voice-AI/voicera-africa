"""
Jambonz Custom Speech Bridge for Msingi AI (sauti-asr + sauti-tts)

Implements the Jambonz Custom Speech API:
- WebSocket /transcribe  → routes audio to sauti-asr (msingiai/sauti-asr)
- HTTP POST /synthesize   → routes text to sauti-tts (msingiai/sauti-tts)
- WebSocket /synthesize   → streaming TTS variant

Jambonz sends:
  STT: LINEAR16 PCM audio at 8kHz via WebSocket binary frames
  TTS: HTTP POST with {text, language, voice, type}

We bridge to our existing Msingi AI servers:
  STT: http://localhost:8001/transcribe (sauti-asr)
  TTS: http://localhost:8002/tts/stream (sauti-tts)

Usage:
  python server.py --port 3456
  # Then in Jambonz portal, add custom speech vendor:
  #   STT WebSocket URL: ws://<this-server>:3456/transcribe
  #   TTS HTTP URL:      http://<this-server>:3456/synthesize
  #   API Key:           <your-api-key>
"""

import asyncio
import base64
import json
import os
import argparse
import struct
import numpy as np

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException
from fastapi.responses import Response
from scipy.signal import resample as scipy_resample
import httpx
import uvicorn

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=3456)
parser.add_argument("--stt-url", default=os.environ.get("STT_URL", "http://localhost:8001"))
parser.add_argument("--tts-url", default=os.environ.get("TTS_URL", "http://localhost:8002"))
parser.add_argument("--api-key", default=os.environ.get("JAMBONZ_API_KEY", "crane-ai-voicera"))
args = parser.parse_args()

app = FastAPI(title="Jambonz-Msingi Bridge")

STT_URL = args.stt_url
TTS_URL = args.tts_url
API_KEY = args.api_key

# Jambonz sends 8kHz LINEAR16, sauti-asr expects 16kHz
JAMBONZ_SAMPLE_RATE = 8000
SAUTI_ASR_SAMPLE_RATE = 16000


def verify_api_key(auth_header: str) -> bool:
    """Verify Bearer token from Jambonz."""
    if not auth_header:
        return False
    parts = auth_header.split(" ", 1)
    if len(parts) != 2 or parts[0] != "Bearer":
        return False
    return parts[1] == API_KEY


def resample_8k_to_16k(audio_8k: bytes) -> bytes:
    """Resample LINEAR16 PCM from 8kHz to 16kHz for sauti-asr."""
    samples = np.frombuffer(audio_8k, dtype=np.int16).astype(np.float32)
    if len(samples) == 0:
        return b""
    target_len = len(samples) * 2  # 8k -> 16k = 2x
    resampled = scipy_resample(samples, target_len)
    return resampled.astype(np.int16).tobytes()


# =============================================================================
# STT WebSocket: /transcribe
# Jambonz protocol:
#   -> JSON {type: "start", language, sampleRateHz, interimResults, ...}
#   -> binary audio frames (LINEAR16 PCM, 8kHz)
#   -> JSON {type: "stop"}
#   <- JSON {type: "transcription", alternatives: [{transcript, confidence}], is_final}
# =============================================================================

@app.websocket("/transcribe")
async def transcribe_ws(ws: WebSocket):
    # Check API key from headers
    auth = ws.headers.get("authorization", "")
    if not verify_api_key(auth):
        await ws.close(code=4003, reason="Unauthorized")
        return

    await ws.accept()

    audio_buffer = bytearray()
    config = {}
    collecting = False

    try:
        while True:
            message = await ws.receive()

            if message.get("type") == "websocket.disconnect":
                break

            # Text frame = JSON control message
            if "text" in message:
                data = json.loads(message["text"])
                msg_type = data.get("type", "")

                if msg_type == "start":
                    config = data
                    audio_buffer = bytearray()
                    collecting = True

                elif msg_type == "stop":
                    collecting = False
                    # Process accumulated audio
                    if len(audio_buffer) > 0:
                        transcript = await transcribe_audio(bytes(audio_buffer))
                        if transcript:
                            result = {
                                "type": "transcription",
                                "is_final": True,
                                "alternatives": [
                                    {"transcript": transcript, "confidence": 0.95}
                                ],
                                "channel": 0,
                                "language": config.get("language", "sw"),
                            }
                            await ws.send_json(result)

                    audio_buffer = bytearray()
                    # Jambonz expects us to close the WebSocket after final result
                    await ws.close()
                    return

            # Binary frame = audio data
            elif "bytes" in message and collecting:
                audio_buffer.extend(message["bytes"])

                # Send interim results every ~2 seconds of audio (32000 bytes at 8kHz 16bit)
                if config.get("interimResults") and len(audio_buffer) > 32000:
                    transcript = await transcribe_audio(bytes(audio_buffer))
                    if transcript:
                        interim = {
                            "type": "transcription",
                            "is_final": False,
                            "alternatives": [
                                {"transcript": transcript, "confidence": 0.8}
                            ],
                            "channel": 0,
                            "language": config.get("language", "sw"),
                        }
                        await ws.send_json(interim)

    except WebSocketDisconnect:
        pass
    except Exception as e:
        error_msg = {"type": "error", "error": str(e)}
        try:
            await ws.send_json(error_msg)
        except:
            pass


async def transcribe_audio(audio_8k: bytes) -> str:
    """Send audio to sauti-asr and get transcription."""
    # Resample 8kHz -> 16kHz
    audio_16k = resample_8k_to_16k(audio_8k)
    if not audio_16k:
        return ""

    # Send to sauti-asr
    audio_b64 = base64.b64encode(audio_16k).decode("utf-8")

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{STT_URL}/transcribe",
            json={"audio_b64": audio_b64, "language_id": "sw"},
        )
        if resp.status_code == 200:
            return resp.json().get("text", "")
    return ""


# =============================================================================
# TTS HTTP: POST /synthesize
# Jambonz sends: {text, language, voice, type: "text"|"ssml"}
# We return: audio/wav body
# =============================================================================

@app.post("/synthesize")
async def synthesize(request: Request):
    auth = request.headers.get("authorization", "")
    if not verify_api_key(auth):
        raise HTTPException(status_code=403, detail="Unauthorized")

    body = await request.json()
    text = body.get("text", "")
    if not text:
        raise HTTPException(status_code=400, detail="No text provided")

    # Strip SSML tags if present (sauti-tts doesn't support SSML)
    if body.get("type") == "ssml":
        import re
        text = re.sub(r"<[^>]+>", "", text).strip()

    # Call sauti-tts
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(
            f"{TTS_URL}/tts/stream",
            json={"text": text, "description": "A clear Swahili voice."},
        )

    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail="TTS backend error")

    # Collect audio from NDJSON stream
    audio_data = bytearray()
    sample_rate = 24000
    for line in resp.text.strip().split("\n"):
        if not line.strip():
            continue
        chunk = json.loads(line)
        if "audio" in chunk:
            audio_data.extend(base64.b64decode(chunk["audio"]))
            sample_rate = chunk.get("sample_rate", 24000)
        elif chunk.get("done"):
            break

    if not audio_data:
        raise HTTPException(status_code=502, detail="TTS produced no audio")

    # Resample to 8kHz for telephony (Jambonz expects 8kHz for PSTN)
    audio_float = np.frombuffer(bytes(audio_data), dtype=np.int16).astype(np.float32) / 32768.0
    target_len = int(len(audio_float) * 8000 / sample_rate)
    audio_8k = scipy_resample(audio_float, target_len)
    audio_8k_int16 = (np.clip(audio_8k, -1.0, 1.0) * 32767).astype(np.int16)

    # Build WAV header for 8kHz mono 16bit
    wav_data = build_wav(audio_8k_int16.tobytes(), 8000)

    return Response(
        content=wav_data,
        media_type="audio/wav",
        headers={"Content-Type": "audio/wav"},
    )


def build_wav(pcm_data: bytes, sample_rate: int, channels: int = 1, bits: int = 16) -> bytes:
    """Build a WAV file from raw PCM data."""
    data_size = len(pcm_data)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,  # chunk size
        1,   # PCM format
        channels,
        sample_rate,
        sample_rate * channels * bits // 8,  # byte rate
        channels * bits // 8,  # block align
        bits,
        b"data",
        data_size,
    )
    return header + pcm_data


# =============================================================================
# Health check
# =============================================================================

@app.get("/health")
async def health():
    # Check backend services
    stt_ok = False
    tts_ok = False
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            r = await client.get(f"{STT_URL}/health")
            stt_ok = r.status_code == 200
        except:
            pass
        try:
            r = await client.get(f"{TTS_URL}/health")
            tts_ok = r.status_code == 200
        except:
            pass

    return {
        "status": "healthy" if (stt_ok and tts_ok) else "degraded",
        "stt": {"url": STT_URL, "healthy": stt_ok},
        "tts": {"url": TTS_URL, "healthy": tts_ok},
        "bridge": "jambonz-msingi",
        "api_key_configured": bool(API_KEY),
    }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=args.port)
