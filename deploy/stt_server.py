#!/usr/bin/env python3
"""
VoicERA Universal STT Server

Serves any HuggingFace ASR model (Whisper, MMS, wav2vec2) via:
  - /v1/audio/transcriptions  (OpenAI-compatible)
  - /transcribe                (VoicERA format, base64 audio)
  - /health                    (readiness check)

Usage:
  python stt_server.py --model PaschalK/whisper-swahili-small --port 8001
  python stt_server.py --model facebook/mms-1b-all --port 8001 --language sw
"""

import argparse
import asyncio
import base64
import io
import logging
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
import torch
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("stt_server")

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args():
    parser = argparse.ArgumentParser(
        description="VoicERA Universal STT Server",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python stt_server.py --model PaschalK/whisper-swahili-small\n"
            "  python stt_server.py --model facebook/mms-1b-all --language sw\n"
            "  python stt_server.py --model openai/whisper-large-v3 --port 9001\n"
        ),
    )
    parser.add_argument("--model", required=True, help="HuggingFace model ID or local path")
    parser.add_argument("--port", type=int, default=8001, help="Port to serve on (default: 8001)")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind (default: 0.0.0.0)")
    parser.add_argument("--language", default=None, help="Language code for models that need it (e.g. sw, lg)")
    parser.add_argument("--device", default=None, help="Device override (cpu, cuda, cuda:0). Auto-detected if omitted.")
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Model state
# ---------------------------------------------------------------------------

class STTState:
    def __init__(self):
        self.pipeline = None
        self.model_id: str = ""
        self.model_type: str = "unknown"  # whisper | mms | wav2vec2 | generic
        self.device: str = "cpu"
        self.language: str | None = None
        self.sample_rate: int = 16000
        self.is_loaded: bool = False


state = STTState()
_args = None  # populated at module level for lifespan access


def detect_model_type(model_id: str) -> str:
    """Heuristic detection of ASR model family from model ID."""
    lower = model_id.lower()
    if "whisper" in lower:
        return "whisper"
    if "mms" in lower:
        return "mms"
    if "wav2vec2" in lower or "w2v" in lower:
        return "wav2vec2"
    return "generic"


def load_model(model_id: str, device: str | None, language: str | None):
    """Load ASR model via transformers pipeline for maximum compatibility."""
    from transformers import pipeline as hf_pipeline

    state.model_id = model_id
    state.model_type = detect_model_type(model_id)
    state.device = device or ("cuda:0" if torch.cuda.is_available() else "cpu")
    state.language = language

    logger.info("Loading %s (type=%s) on %s ...", model_id, state.model_type, state.device)

    pipe_kwargs = {
        "model": model_id,
        "device": state.device,
    }

    # Whisper models work best with the automatic-speech-recognition task
    # and generate_kwargs for language
    if state.model_type == "whisper":
        pipe_kwargs["task"] = "automatic-speech-recognition"
        state.pipeline = hf_pipeline(**pipe_kwargs)
        # Set default generate kwargs for whisper
        if state.language:
            state.pipeline.model.config.forced_decoder_ids = None
    else:
        pipe_kwargs["task"] = "automatic-speech-recognition"
        state.pipeline = hf_pipeline(**pipe_kwargs)

    # Warm up with 1s silence
    logger.info("Warming up ...")
    dummy = np.zeros(state.sample_rate, dtype=np.float32)
    _run_pipeline(dummy)

    state.is_loaded = True
    logger.info("STT model ready: %s on %s", model_id, state.device)


def _run_pipeline(audio_np: np.ndarray) -> str:
    """Run the pipeline and return transcribed text."""
    if len(audio_np) < 1600:  # < 0.1s at 16kHz
        return ""

    kwargs = {}
    if state.model_type == "whisper" and state.language:
        kwargs["generate_kwargs"] = {"language": state.language, "task": "transcribe"}

    try:
        result = state.pipeline(
            {"raw": audio_np, "sampling_rate": state.sample_rate},
            **kwargs,
        )
        text = result.get("text", "") if isinstance(result, dict) else ""
        return text.strip()
    except Exception as e:
        logger.error("Transcription error: %s", e)
        return ""


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    load_model(_args.model, _args.device, _args.language)
    yield
    del state.pipeline
    state.pipeline = None


app = FastAPI(
    title="VoicERA STT Server",
    version="1.0.0",
    lifespan=lifespan,
)


# -- VoicERA format ---------------------------------------------------------

class TranscribeRequest(BaseModel):
    audio_b64: str = Field(..., description="Base64-encoded raw int16 PCM audio at 16kHz")
    language_id: str = Field(default="sw", description="Language code")


class TranscribeResponse(BaseModel):
    text: str


@app.post("/transcribe", response_model=TranscribeResponse)
async def transcribe_voicera(request: TranscribeRequest):
    """VoicERA-format endpoint: base64 PCM int16 audio."""
    if not state.is_loaded:
        raise HTTPException(status_code=503, detail="Model still loading")

    audio_bytes = base64.b64decode(request.audio_b64)
    audio_np = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0

    loop = asyncio.get_event_loop()
    text = await loop.run_in_executor(None, _run_pipeline, audio_np)
    return TranscribeResponse(text=text)


# -- OpenAI-compatible format -----------------------------------------------

@app.post("/v1/audio/transcriptions")
async def transcribe_openai(
    file: UploadFile = File(...),
    model: str = Form(default=""),
    language: str = Form(default=""),
    response_format: str = Form(default="json"),
):
    """OpenAI-compatible /v1/audio/transcriptions endpoint.

    Accepts multipart form with an audio file (wav, mp3, flac, etc.).
    """
    if not state.is_loaded:
        raise HTTPException(status_code=503, detail="Model still loading")

    try:
        import soundfile as sf
        import librosa
    except ImportError:
        raise HTTPException(status_code=500, detail="soundfile/librosa not installed")

    # Read uploaded file into numpy
    content = await file.read()
    try:
        with tempfile.NamedTemporaryFile(suffix=Path(file.filename or "audio.wav").suffix) as tmp:
            tmp.write(content)
            tmp.flush()
            audio_np, sr = sf.read(tmp.name, dtype="float32")
    except Exception:
        # Fallback: try librosa for broader format support
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
                tmp.write(content)
                tmp.flush()
                audio_np, sr = librosa.load(tmp.name, sr=state.sample_rate, mono=True)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not decode audio: {e}")

    # Resample if needed
    if sr != state.sample_rate:
        import librosa
        audio_np = librosa.resample(audio_np, orig_sr=sr, target_sr=state.sample_rate)

    # Mono
    if audio_np.ndim > 1:
        audio_np = audio_np.mean(axis=1)

    loop = asyncio.get_event_loop()
    text = await loop.run_in_executor(None, _run_pipeline, audio_np)

    if response_format == "text":
        return JSONResponse(content=text, media_type="text/plain")

    return {"text": text}


# -- Health ------------------------------------------------------------------

@app.get("/health")
async def health():
    return {
        "status": "healthy" if state.is_loaded else "loading",
        "model": state.model_id,
        "model_type": state.model_type,
        "device": state.device,
        "language": state.language,
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    _args = parse_args()
    uvicorn.run(app, host=_args.host, port=_args.port)
