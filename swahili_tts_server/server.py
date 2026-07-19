"""Swahili TTS Server using msingiai/sauti_tts_v2.

The MsingiAI Sauti TTS V2 model is a Chatterbox Swahili LoRA adapter.
It must be loaded on top of the Chatterbox backbone through the
chatterbox-finetuning toolkit.
"""

import asyncio
import base64
import json
import os
import random
import re
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

import numpy as np
import torch
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from huggingface_hub import snapshot_download
from loguru import logger
from pydantic import BaseModel, Field


MODEL_ID = os.getenv("SAUTI_TTS_MODEL_ID", "msingiai/sauti_tts_v2")
TOOLKIT_DIR = Path(os.getenv("CHATTERBOX_FINETUNING_DIR", "/opt/chatterbox-finetuning"))
BASE_MODEL_DIR = Path(os.getenv("CHATTERBOX_BASE_MODEL_DIR", TOOLKIT_DIR / "pretrained_models"))
ADAPTER_DIR = Path(
    os.getenv("SAUTI_TTS_ADAPTER_DIR", "/models/tts/msingiai-sauti-tts-v2/new_lang_adapter")
)
REFERENCE_AUDIO = os.getenv("SAUTI_TTS_REF_AUDIO", "/data/tts_reference/reference.wav")
DEFAULT_SAMPLE_RATE = 24000
DEFAULT_TEMPERATURE = float(os.getenv("SAUTI_TTS_TEMPERATURE", "0.8"))
DEFAULT_REPETITION_PENALTY = float(os.getenv("SAUTI_TTS_REPETITION_PENALTY", "1.2"))


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=5000)
    description: str = Field(default="A clear, natural Swahili voice.")
    speaker: str = Field(default="default")
    play_steps_in_s: float = Field(default=0.5, gt=0, le=2.0)
    audio_prompt_path: str | None = Field(default=None)


class ModelState:
    def __init__(self):
        self.engine = None
        self.sample_rate = DEFAULT_SAMPLE_RATE
        self.device = None
        self.is_loaded = False


state = ModelState()


def _require_toolkit() -> None:
    if not TOOLKIT_DIR.exists():
        raise RuntimeError(
            "Chatterbox fine-tuning toolkit not found. Set CHATTERBOX_FINETUNING_DIR "
            "or clone https://github.com/gokhaneraslan/chatterbox-finetuning and run setup.py."
        )
    if str(TOOLKIT_DIR) not in sys.path:
        sys.path.insert(0, str(TOOLKIT_DIR))


def _ensure_adapter() -> Path:
    adapter_config = ADAPTER_DIR / "adapter_config.json"
    adapter_model = ADAPTER_DIR / "adapter_model.safetensors"
    if adapter_config.exists() and adapter_model.exists():
        return ADAPTER_DIR

    logger.info(f"Downloading {MODEL_ID} LoRA adapter to {ADAPTER_DIR.parent}")
    snapshot_path = Path(
        snapshot_download(
            repo_id=MODEL_ID,
            local_dir=str(ADAPTER_DIR.parent),
            allow_patterns=["new_lang_adapter/*"],
        )
    )
    downloaded_adapter = snapshot_path / "new_lang_adapter"
    if not downloaded_adapter.exists():
        raise RuntimeError(f"Downloaded model did not contain new_lang_adapter: {snapshot_path}")
    return downloaded_adapter


def _resolve_reference_audio(requested_path: str | None = None) -> str:
    candidate = requested_path or REFERENCE_AUDIO
    if candidate and Path(candidate).exists():
        return candidate
    raise RuntimeError(
        "A Chatterbox reference audio prompt is required. Set SAUTI_TTS_REF_AUDIO "
        "or pass audio_prompt_path in the request."
    )


def _set_seed(seed: int = 42) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _load_sauti_engine():
    _require_toolkit()

    from peft import PeftModel
    from src.chatterbox_.models.t3.t3 import T3
    from src.chatterbox_.tts import ChatterboxTTS
    from src.config import TrainConfig
    from src.model import resize_and_load_t3_weights

    adapter_path = _ensure_adapter()
    device = "cuda" if torch.cuda.is_available() else "cpu"

    if not BASE_MODEL_DIR.exists():
        raise RuntimeError(
            f"Chatterbox base model directory not found: {BASE_MODEL_DIR}. "
            "Run the chatterbox-finetuning setup.py before starting the server."
        )

    cfg = TrainConfig()
    if cfg.is_turbo:
        raise RuntimeError(
            "msingiai/sauti_tts_v2 adapter targets the standard Chatterbox TTS backbone; "
            "set is_turbo=False in the chatterbox-finetuning config."
        )

    logger.info(f"Loading Chatterbox base model from {BASE_MODEL_DIR}")
    temp_engine = ChatterboxTTS.from_local(str(BASE_MODEL_DIR), device="cpu")
    pretrained_state = temp_engine.t3.state_dict()
    original_config = temp_engine.t3.hp
    original_config.text_tokens_dict_size = cfg.new_vocab_size
    if hasattr(original_config, "use_cache"):
        original_config.use_cache = False

    new_t3 = T3(hp=original_config)
    new_t3 = resize_and_load_t3_weights(new_t3, pretrained_state)

    del temp_engine
    del pretrained_state

    engine = ChatterboxTTS.from_local(str(BASE_MODEL_DIR), device="cpu")
    engine.t3 = new_t3
    logger.info(f"Loading Sauti TTS V2 LoRA adapter from {adapter_path}")
    engine.t3 = PeftModel.from_pretrained(engine.t3, str(adapter_path), is_trainable=False)

    engine.t3.to(device).eval()
    engine.s3gen.to(device).eval()
    engine.ve.to(device).eval()
    engine.device = device
    return engine, device


async def load_model():
    engine, device = await asyncio.to_thread(_load_sauti_engine)
    state.engine = engine
    state.device = device
    state.sample_rate = getattr(engine, "sr", DEFAULT_SAMPLE_RATE)
    state.is_loaded = True
    logger.info(f"Sauti TTS V2 ready on {device}, sample_rate={state.sample_rate}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await load_model()
    yield
    state.engine = None


app = FastAPI(title="Swahili TTS Server (Sauti TTS V2)", version="2.0.0", lifespan=lifespan)


def _generate_sentence_audio(text: str, audio_prompt_path: str) -> np.ndarray:
    from src.utils import trim_silence_with_vad

    wav_tensor = state.engine.generate(
        text=text,
        audio_prompt_path=audio_prompt_path,
        temperature=DEFAULT_TEMPERATURE,
        repetition_penalty=DEFAULT_REPETITION_PENALTY,
    )
    if isinstance(wav_tensor, tuple):
        wav_tensor = wav_tensor[0]
    wav_np = wav_tensor.squeeze().detach().cpu().numpy()
    return trim_silence_with_vad(wav_np, state.sample_rate)


def generate_audio_sync(text: str, audio_prompt_path: str) -> np.ndarray:
    _set_seed()
    sentences = re.split(r"(?<=[.?!])\s+", text.strip())
    chunks = []
    pause = np.zeros(int(state.sample_rate * 0.2), dtype=np.float32)
    for sentence in [item for item in sentences if item.strip()]:
        audio = _generate_sentence_audio(sentence, audio_prompt_path)
        if len(audio):
            chunks.append(audio.astype(np.float32))
            chunks.append(pause)
    if not chunks:
        raise RuntimeError("Sauti TTS V2 generated no audio")
    return np.concatenate(chunks)


async def generate_audio_chunks(
    request: Request,
    text: str,
    audio_prompt_path: str,
    play_steps_in_s: float,
) -> AsyncGenerator[bytes, None]:
    loop = asyncio.get_event_loop()
    waveform = await loop.run_in_executor(None, generate_audio_sync, text, audio_prompt_path)

    chunk_size = max(1, int(state.sample_rate * play_steps_in_s))
    for start in range(0, len(waveform), chunk_size):
        if await request.is_disconnected():
            return

        chunk = waveform[start : start + chunk_size]
        audio_int16 = (np.clip(chunk, -1.0, 1.0) * 32767).astype(np.int16)
        yield (
            json.dumps(
                {
                    "audio": base64.b64encode(audio_int16.tobytes()).decode("utf-8"),
                    "sample_rate": state.sample_rate,
                    "samples": len(chunk),
                }
            )
            + "\n"
        )

    yield json.dumps({"done": True}) + "\n"


@app.post("/tts/stream")
async def stream_tts(request: Request, tts_request: TTSRequest):
    if not state.is_loaded:
        raise HTTPException(status_code=503, detail="Model not loaded")
    if not tts_request.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    try:
        audio_prompt_path = _resolve_reference_audio(tts_request.audio_prompt_path)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return StreamingResponse(
        generate_audio_chunks(
            request=request,
            text=tts_request.text,
            audio_prompt_path=audio_prompt_path,
            play_steps_in_s=tts_request.play_steps_in_s,
        ),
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
        "model": MODEL_ID,
        "base_model": "ResembleAI/chatterbox",
        "adapter_dir": str(ADAPTER_DIR),
        "model_loaded": state.is_loaded,
        "has_reference_audio": Path(REFERENCE_AUDIO).exists(),
    }


if __name__ == "__main__":
    config = uvicorn.Config(app, host="0.0.0.0", port=int(os.getenv("PORT", "8002")))
    server = uvicorn.Server(config)

    sock = config.bind_socket()
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    logger.info("TCP_NODELAY enabled")

    asyncio.run(server.serve(sockets=[sock]))
