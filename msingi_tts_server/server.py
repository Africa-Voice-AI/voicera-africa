"""
Msingi AI Sauti TTS Server
Uses msingiai/sauti-tts (F5-TTS fine-tuned for Swahili)
Serves the same /tts/stream NDJSON REST API as the existing TTS interface.

sauti-tts requires:
  - F5-TTS library (pip install f5-tts or from source)
  - A reference audio file for voice cloning
  - The model checkpoint and vocab from HuggingFace

Setup:
  pip install f5-tts
  huggingface-cli download msingiai/sauti-tts model_last.pt --local-dir ckpts/sauti_tts
  huggingface-cli download msingiai/sauti-tts vocab.txt --local-dir ckpts/sauti_tts
"""

import asyncio
import base64
import json
import os
import socket
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import numpy as np
import torch
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from loguru import logger

# F5-TTS imports — installed via pip install f5-tts
try:
    from f5_tts.api import F5TTS
    HAS_F5TTS = True
except ImportError:
    HAS_F5TTS = False
    logger.warning("f5-tts not installed. Install with: pip install f5-tts")


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)
    description: str = Field(default="A clear, natural Swahili voice.")
    speaker: str = Field(default="default")
    play_steps_in_s: float = Field(default=0.5, gt=0, le=2.0)


class ModelState:
    def __init__(self):
        self.tts = None
        self.sample_rate = 24000  # F5-TTS default
        self.ref_audio = None
        self.ref_text = None
        self.is_loaded = False


state = ModelState()

CKPT_DIR = os.environ.get("SAUTI_TTS_CKPT", "ckpts/sauti_tts")
REF_AUDIO = os.environ.get("SAUTI_TTS_REF_AUDIO", "ref_audio/default.wav")
REF_TEXT = os.environ.get("SAUTI_TTS_REF_TEXT", "Habari, karibu kwenye Sauti TTS.")


async def load_model():
    if not HAS_F5TTS:
        logger.error("f5-tts not installed!")
        return

    ckpt_path = os.path.join(CKPT_DIR, "model_last.pt")
    vocab_path = os.path.join(CKPT_DIR, "vocab.txt")

    if not os.path.exists(ckpt_path):
        logger.error(f"Checkpoint not found: {ckpt_path}")
        logger.info("Download with: huggingface-cli download msingiai/sauti-tts model_last.pt --local-dir ckpts/sauti_tts")
        return

    logger.info(f"Loading Msingi Sauti TTS from {ckpt_path}...")

    state.tts = F5TTS(
        model_type="F5-TTS",
        ckpt_file=ckpt_path,
        vocab_file=vocab_path,
    )

    # Load reference audio if available
    if os.path.exists(REF_AUDIO):
        state.ref_audio = REF_AUDIO
        state.ref_text = REF_TEXT
        logger.info(f"Reference audio: {REF_AUDIO}")
    else:
        logger.warning(f"No reference audio at {REF_AUDIO} — TTS will use default voice")

    state.is_loaded = True
    logger.info("Msingi Sauti TTS ready")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await load_model()
    yield
    state.tts = None


app = FastAPI(title="Msingi AI Sauti TTS Server", version="1.0.0", lifespan=lifespan)


def generate_audio_sync(text: str) -> np.ndarray:
    """Generate Swahili speech from text using F5-TTS."""
    wav, sr, _ = state.tts.infer(
        ref_file=state.ref_audio,
        ref_text=state.ref_text,
        gen_text=text,
    )
    state.sample_rate = sr
    return wav


async def generate_audio_chunks(
    request: Request,
    text: str,
) -> AsyncGenerator[bytes, None]:
    """Generate audio and stream in NDJSON chunks."""
    loop = asyncio.get_event_loop()
    waveform = await loop.run_in_executor(None, generate_audio_sync, text)

    chunk_size = int(state.sample_rate * 0.5)
    total_samples = len(waveform)

    for start in range(0, total_samples, chunk_size):
        if await request.is_disconnected():
            return

        chunk = waveform[start : start + chunk_size]
        audio_int16 = (np.clip(chunk, -1.0, 1.0) * 32767).astype(np.int16)

        chunk_data = {
            "audio": base64.b64encode(audio_int16.tobytes()).decode("utf-8"),
            "sample_rate": state.sample_rate,
            "samples": len(chunk),
        }
        yield json.dumps(chunk_data) + "\n"

    yield json.dumps({"done": True}) + "\n"


@app.post("/tts/stream")
async def stream_tts(request: Request, tts_request: TTSRequest):
    if not state.is_loaded:
        raise HTTPException(status_code=503, detail="Model not loaded")

    if not tts_request.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    return StreamingResponse(
        generate_audio_chunks(request=request, text=tts_request.text),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/health")
async def health():
    return {
        "status": "healthy" if state.is_loaded else "loading",
        "sample_rate": state.sample_rate,
        "model": "msingiai/sauti-tts",
        "provider": "Msingi AI",
        "has_ref_audio": state.ref_audio is not None,
    }


if __name__ == "__main__":
    config = uvicorn.Config(app, host="0.0.0.0", port=8002)
    server = uvicorn.Server(config)

    sock = config.bind_socket()
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    logger.info("TCP_NODELAY enabled")

    asyncio.run(server.serve(sockets=[sock]))
