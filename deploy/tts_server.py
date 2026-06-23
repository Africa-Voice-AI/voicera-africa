#!/usr/bin/env python3
"""
VoicERA Universal TTS Server

Serves any supported TTS model via:
  - /v1/audio/speech  (OpenAI-compatible, returns wav)
  - /tts              (VoicERA format, returns base64 NDJSON stream)
  - /health           (readiness check)

Supported model families:
  - MMS-TTS   (facebook/mms-tts-swh, facebook/mms-tts-lug, etc.)
  - Chatterbox (ResembleAI/chatterbox)
  - Coqui XTTS (tts_models/multilingual/multi-dataset/xtts_v2)
  - Any HF TTS model using the transformers text-to-audio pipeline

Usage:
  python tts_server.py --model facebook/mms-tts-swh --port 8002
  python tts_server.py --model ResembleAI/chatterbox --port 8002
"""

import argparse
import asyncio
import base64
import io
import json
import logging
import struct
from contextlib import asynccontextmanager

import numpy as np
import torch
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("tts_server")

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args():
    parser = argparse.ArgumentParser(
        description="VoicERA Universal TTS Server",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python tts_server.py --model facebook/mms-tts-swh\n"
            "  python tts_server.py --model facebook/mms-tts-lug --port 9002\n"
            "  python tts_server.py --model ResembleAI/chatterbox --port 8002\n"
        ),
    )
    parser.add_argument("--model", required=True, help="HuggingFace model ID or local path")
    parser.add_argument("--port", type=int, default=8002, help="Port to serve on (default: 8002)")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind (default: 0.0.0.0)")
    parser.add_argument("--device", default=None, help="Device override (cpu, cuda). Auto-detected if omitted.")
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Model state
# ---------------------------------------------------------------------------

class TTSState:
    def __init__(self):
        self.model = None
        self.tokenizer = None
        self.model_id: str = ""
        self.model_type: str = "unknown"  # mms | chatterbox | coqui | generic
        self.device: str = "cpu"
        self.sample_rate: int = 16000
        self.is_loaded: bool = False


state = TTSState()
_args = None


def detect_model_type(model_id: str) -> str:
    lower = model_id.lower()
    if "mms-tts" in lower:
        return "mms"
    if "chatterbox" in lower:
        return "chatterbox"
    if "xtts" in lower or "coqui" in lower:
        return "coqui"
    return "generic"


def load_model(model_id: str, device: str | None):
    state.model_id = model_id
    state.model_type = detect_model_type(model_id)
    state.device = device or ("cuda" if torch.cuda.is_available() else "cpu")

    logger.info("Loading %s (type=%s) on %s ...", model_id, state.model_type, state.device)

    if state.model_type == "mms":
        _load_mms(model_id)
    elif state.model_type == "chatterbox":
        _load_chatterbox(model_id)
    else:
        _load_generic(model_id)

    state.is_loaded = True
    logger.info("TTS model ready: %s (sr=%d) on %s", model_id, state.sample_rate, state.device)


def _load_mms(model_id: str):
    from transformers import VitsModel, AutoTokenizer

    state.tokenizer = AutoTokenizer.from_pretrained(model_id)
    state.model = VitsModel.from_pretrained(model_id).to(state.device).eval()
    state.sample_rate = state.model.config.sampling_rate

    # Warm up
    inputs = state.tokenizer("test", return_tensors="pt").to(state.device)
    with torch.no_grad():
        state.model(**inputs)


def _load_chatterbox(model_id: str):
    try:
        from chatterbox.tts import ChatterboxTTS
    except ImportError:
        raise RuntimeError(
            "chatterbox-tts not installed. Run: pip install chatterbox-tts torchaudio"
        )

    state.model = ChatterboxTTS.from_pretrained(state.device)
    state.sample_rate = 24000  # Chatterbox default
    state.tokenizer = None  # Chatterbox handles tokenization internally


def _load_generic(model_id: str):
    """Fallback: use transformers text-to-audio pipeline."""
    from transformers import pipeline as hf_pipeline

    pipe = hf_pipeline("text-to-audio", model=model_id, device=state.device)
    state.model = pipe
    # Try to detect sample rate from model config
    if hasattr(pipe.model, "config") and hasattr(pipe.model.config, "sampling_rate"):
        state.sample_rate = pipe.model.config.sampling_rate
    else:
        state.sample_rate = 16000
    state.tokenizer = None


# ---------------------------------------------------------------------------
# Synthesis
# ---------------------------------------------------------------------------

def synthesize(text: str) -> np.ndarray:
    """Synthesize text to float32 waveform. Returns shape (num_samples,)."""
    if state.model_type == "mms":
        return _synth_mms(text)
    elif state.model_type == "chatterbox":
        return _synth_chatterbox(text)
    else:
        return _synth_generic(text)


def _synth_mms(text: str) -> np.ndarray:
    inputs = state.tokenizer(text, return_tensors="pt").to(state.device)
    with torch.no_grad():
        output = state.model(**inputs)
    return output.waveform.squeeze(0).cpu().numpy()


def _synth_chatterbox(text: str) -> np.ndarray:
    wav_tensor = state.model.generate(text)
    return wav_tensor.squeeze(0).cpu().numpy()


def _synth_generic(text: str) -> np.ndarray:
    result = state.model(text)
    audio = result["audio"]
    if isinstance(audio, torch.Tensor):
        audio = audio.cpu().numpy()
    if audio.ndim > 1:
        audio = audio.squeeze(0)
    return audio.astype(np.float32)


def waveform_to_wav_bytes(waveform: np.ndarray, sample_rate: int) -> bytes:
    """Convert float32 waveform to WAV bytes (int16 PCM)."""
    audio_int16 = (np.clip(waveform, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    # Write WAV header manually (no scipy dependency)
    num_samples = len(audio_int16)
    data_size = num_samples * 2  # int16 = 2 bytes
    buf.write(b"RIFF")
    buf.write(struct.pack("<I", 36 + data_size))
    buf.write(b"WAVE")
    buf.write(b"fmt ")
    buf.write(struct.pack("<I", 16))           # chunk size
    buf.write(struct.pack("<H", 1))            # PCM
    buf.write(struct.pack("<H", 1))            # mono
    buf.write(struct.pack("<I", sample_rate))   # sample rate
    buf.write(struct.pack("<I", sample_rate * 2))  # byte rate
    buf.write(struct.pack("<H", 2))            # block align
    buf.write(struct.pack("<H", 16))           # bits per sample
    buf.write(b"data")
    buf.write(struct.pack("<I", data_size))
    buf.write(audio_int16.tobytes())
    return buf.getvalue()


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    load_model(_args.model, _args.device)
    yield
    del state.model
    state.model = None


app = FastAPI(
    title="VoicERA TTS Server",
    version="1.0.0",
    lifespan=lifespan,
)


# -- OpenAI-compatible endpoint ---------------------------------------------

class SpeechRequest(BaseModel):
    model: str = Field(default="", description="Ignored; uses the loaded model")
    input: str = Field(..., min_length=1, max_length=5000, description="Text to synthesize")
    voice: str = Field(default="default", description="Voice identifier (unused for most models)")
    response_format: str = Field(default="wav", description="Output format (wav)")
    speed: float = Field(default=1.0, description="Speed factor (unused for most models)")


@app.post("/v1/audio/speech")
async def speech_openai(request: SpeechRequest):
    """OpenAI-compatible TTS endpoint. Returns WAV audio."""
    if not state.is_loaded:
        raise HTTPException(status_code=503, detail="Model still loading")

    loop = asyncio.get_event_loop()
    try:
        waveform = await loop.run_in_executor(None, synthesize, request.input)
    except Exception as e:
        logger.error("Synthesis failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Synthesis failed: {e}")

    wav_bytes = waveform_to_wav_bytes(waveform, state.sample_rate)
    return Response(content=wav_bytes, media_type="audio/wav")


# -- VoicERA format (NDJSON streaming) --------------------------------------

class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)
    speaker: str = Field(default="default")


@app.post("/tts")
async def tts_voicera(request: Request, tts_request: TTSRequest):
    """VoicERA-format endpoint: streams base64 audio chunks as NDJSON."""
    if not state.is_loaded:
        raise HTTPException(status_code=503, detail="Model still loading")

    async def generate_chunks():
        loop = asyncio.get_event_loop()
        try:
            waveform = await loop.run_in_executor(None, synthesize, tts_request.text)
        except Exception as e:
            yield json.dumps({"error": str(e)}) + "\n"
            return

        chunk_size = int(state.sample_rate * 0.5)  # 0.5s chunks
        for start in range(0, len(waveform), chunk_size):
            if await request.is_disconnected():
                return
            chunk = waveform[start : start + chunk_size]
            audio_int16 = (np.clip(chunk, -1.0, 1.0) * 32767).astype(np.int16)
            yield json.dumps({
                "audio": base64.b64encode(audio_int16.tobytes()).decode("utf-8"),
                "sample_rate": state.sample_rate,
                "samples": len(chunk),
            }) + "\n"

        yield json.dumps({"done": True}) + "\n"

    return StreamingResponse(
        generate_chunks(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# -- Health ------------------------------------------------------------------

@app.get("/health")
async def health():
    return {
        "status": "healthy" if state.is_loaded else "loading",
        "model": state.model_id,
        "model_type": state.model_type,
        "device": state.device,
        "sample_rate": state.sample_rate,
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    _args = parse_args()
    uvicorn.run(app, host=_args.host, port=_args.port)
