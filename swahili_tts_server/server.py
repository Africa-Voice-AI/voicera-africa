"""
Swahili TTS Server using facebook/mms-tts-swh
Matches the Msingi /tts/stream NDJSON streaming REST API interface.
Fast on CPU — MMS-TTS is a VITS model, much lighter than Parler-TTS.
"""

import asyncio
import base64
import json
import socket
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import numpy as np
import torch
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from transformers import VitsModel, AutoTokenizer
from loguru import logger


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)
    description: str = Field(default="A clear, natural Swahili voice.")
    speaker: str = Field(default="default")
    play_steps_in_s: float = Field(default=0.5, gt=0, le=2.0)


class ModelState:
    def __init__(self):
        self.model = None
        self.tokenizer = None
        self.device = None
        self.sample_rate = None
        self.is_loaded = False


state = ModelState()


async def load_model():
    state.device = "cpu"  # MMS-TTS is fast on CPU
    model_name = "facebook/mms-tts-swh"
    logger.info(f"Loading {model_name} on {state.device}...")

    state.tokenizer = AutoTokenizer.from_pretrained(model_name)
    state.model = VitsModel.from_pretrained(model_name).to(state.device).eval()
    state.sample_rate = state.model.config.sampling_rate  # typically 16000
    state.is_loaded = True

    # Warm up
    inputs = state.tokenizer("Habari", return_tensors="pt").to(state.device)
    with torch.no_grad():
        state.model(**inputs)

    logger.info(f"Swahili TTS model ready, sample_rate={state.sample_rate}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await load_model()
    yield
    if state.model is not None:
        del state.model


app = FastAPI(title="Swahili TTS Server (MMS-TTS)", version="1.0.0", lifespan=lifespan)


def generate_audio_sync(text: str) -> np.ndarray:
    """Generate audio for the full text. MMS-TTS is fast enough to do this in one shot."""
    inputs = state.tokenizer(text, return_tensors="pt").to(state.device)
    with torch.no_grad():
        output = state.model(**inputs)
    # output.waveform shape: (1, num_samples)
    waveform = output.waveform.squeeze(0).cpu().numpy()
    return waveform


async def generate_audio_chunks(
    request: Request,
    text: str,
) -> AsyncGenerator[bytes, None]:
    """Generate audio and stream it in chunks matching the Msingi NDJSON format."""
    loop = asyncio.get_event_loop()
    waveform = await loop.run_in_executor(None, generate_audio_sync, text)

    # Split into chunks (~0.5s each) for streaming
    chunk_size = int(state.sample_rate * 0.5)
    total_samples = len(waveform)

    for start in range(0, total_samples, chunk_size):
        if await request.is_disconnected():
            return

        chunk = waveform[start : start + chunk_size]
        # Convert float32 [-1,1] to int16
        audio_int16 = (np.clip(chunk, -1.0, 1.0) * 32767).astype(np.int16)

        chunk_data = {
            "audio": base64.b64encode(audio_int16.tobytes()).decode("utf-8"),
            "sample_rate": state.sample_rate,
            "samples": len(chunk),
        }
        logger.info(f"Audio chunk: {len(audio_int16.tobytes())} bytes")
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
        "device": str(state.device),
        "sample_rate": state.sample_rate,
        "model": "facebook/mms-tts-swh",
        "model_loaded": state.is_loaded,
    }


if __name__ == "__main__":
    config = uvicorn.Config(app, host="0.0.0.0", port=8002)
    server = uvicorn.Server(config)

    sock = config.bind_socket()
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    logger.info("TCP_NODELAY enabled")

    asyncio.run(server.serve(sockets=[sock]))
