"""Nano-vLLM VoxCPM streaming TTS on Modal.

This is the GPU service for VoicERA's low-latency VoxCPM path.  Render hosts
the application services; this Modal app exposes the raw PCM ``/generate``
endpoint consumed by the backend browser channel and Pipecat phone channel.

Deploy:
    modal deploy modal_nanovllm_voxcpm.py
"""

import os

import modal


APP_NAME = "voicera-nanovllm-voxcpm"
UPSTREAM_COMMIT = "0ef61b0ba634dbf2fad9e916bc4fb696a3c0f51f"
# The public upstream VoxCPM2 checkpoint is a known safetensors release and
# supports Swahili. Override at deploy time only after confirming a fine-tune
# also has safetensors weights (Nano-vLLM intentionally cannot load .pt-only
# releases).
MODEL_ID = os.environ.get("NANOVLLM_MODEL_ID", "openbmb/VoxCPM2")
GPU_TYPE = os.environ.get("NANOVLLM_GPU", "A10G")
HF_HOME = "/cache/huggingface"
ASSETS_DIR = "/assets"

app = modal.App(APP_NAME)
hf_cache_volume = modal.Volume.from_name("hf-hub-cache", create_if_missing=True)
assets_volume = modal.Volume.from_name("sauti-demo-assets", create_if_missing=True)
hf_secret = modal.Secret.from_name("huggingface-secret")

# Nano-vLLM imports flash-attn at runtime.  Build it after the CUDA-enabled
# PyTorch wheel is installed, otherwise pip's isolated builder cannot see torch.
nanovllm_image = (
    modal.Image.from_registry("nvidia/cuda:12.6.3-devel-ubuntu22.04", add_python="3.11")
    .apt_install("build-essential", "ffmpeg", "git", "libsndfile1", "libsndfile1-dev", "ninja-build")
    .run_commands(
        "python -m pip install --upgrade pip setuptools wheel packaging psutil ninja",
        "python -m pip install --index-url https://download.pytorch.org/whl/cu126 "
        "torch==2.7.1 torchaudio==2.7.1",
        "python -m pip install --no-build-isolation flash-attn",
        "python -m pip install fastapi[standard] huggingface-hub librosa numpy pydantic "
        "soundfile torchcodec tqdm transformers xxhash",
        f"python -m pip install --no-deps git+https://github.com/a710128/nanovllm-voxcpm.git@{UPSTREAM_COMMIT}",
    )
    .env({"HF_HOME": HF_HOME})
)


def _hf_token_from_secret() -> None:
    """Accept the existing workspace secret's common Hugging Face key names."""
    if os.environ.get("HF_TOKEN"):
        return
    for name in ("HUGGINGFACE_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HF_API_TOKEN", "HUGGINGFACE_API_KEY"):
        if value := os.environ.get(name):
            os.environ["HF_TOKEN"] = value
            return


@app.function(
    image=nanovllm_image,
    gpu=GPU_TYPE,
    # Default to scale-to-zero: min_containers=1 keeps an A10G running 24/7
    # (~$26/day). For a scheduled demo, deploy with NANOVLLM_MIN_CONTAINERS=1
    # to pin a warm GPU, and redeploy with 0 (or `modal app stop`) afterwards.
    min_containers=int(os.environ.get("NANOVLLM_MIN_CONTAINERS", "0")),
    timeout=900,
    scaledown_window=1200,
    secrets=[hf_secret],
    volumes={HF_HOME: hf_cache_volume, ASSETS_DIR: assets_volume},
)
@modal.concurrent(max_inputs=8)
@modal.asgi_app()
def web():
    """Expose a Nano-vLLM-compatible PCM streaming API on a Modal GPU."""
    import asyncio
    import base64
    import os
    from contextlib import asynccontextmanager
    from pathlib import Path
    from typing import Literal

    import numpy as np
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import StreamingResponse
    from pydantic import BaseModel, Field

    from nanovllm_voxcpm import VoxCPM

    class GenerateRequest(BaseModel):
        target_text: str = Field(..., min_length=1, max_length=2000)
        prompt_wav_base64: str | None = None
        prompt_wav_format: str | None = None
        prompt_text: str | None = None
        ref_audio_wav_base64: str | None = None
        ref_audio_wav_format: str | None = None
        max_generate_length: int = Field(default=800, ge=1, le=2000)
        temperature: float = Field(default=1.0, ge=0.0, le=2.0)
        cfg_value: float = Field(default=1.5, ge=0.0, le=5.0)
        # Keep the reference voice stable across independently generated
        # streaming sentences. Callers may still explicitly opt into a
        # different deterministic seed.
        seed: int | None = 20260730
        response_format: Literal["pcm"] = "pcm"

    async def _bytes_to_latents(server, encoded: str, audio_format: str, field: str) -> bytes:
        try:
            audio = base64.b64decode(encoded, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid base64 in {field}") from exc
        if not audio:
            raise HTTPException(status_code=400, detail=f"{field} is empty")
        return await server.encode_latents(audio, audio_format)

    @asynccontextmanager
    async def lifespan(api: FastAPI):
        _hf_token_from_secret()
        server = VoxCPM.from_pretrained(
            model=MODEL_ID,
            devices=[0],
            max_num_batched_tokens=8192,
            max_num_seqs=8,
            max_model_len=4096,
            gpu_memory_utilization=0.90,
            inference_timesteps=8,
        )
        await server.wait_for_ready()
        model_info = await server.get_model_info()
        api.state.server = server
        api.state.model_info = model_info
        api.state.reference_latents = None
        reference_path = Path(os.environ.get("NANOVLLM_REFERENCE_AUDIO", f"{ASSETS_DIR}/reference.wav"))
        if reference_path.is_file():
            api.state.reference_latents = await server.encode_latents(
                reference_path.read_bytes(), reference_path.suffix.lstrip(".") or "wav"
            )
        try:
            yield
        finally:
            await server.stop()

    api = FastAPI(title="VoicERA Nano-vLLM VoxCPM (Modal)", lifespan=lifespan)

    @api.get("/health")
    async def health():
        return {"status": "ok", "model": MODEL_ID, "upstream_commit": UPSTREAM_COMMIT}

    @api.get("/ready")
    async def ready():
        server = getattr(api.state, "server", None)
        if server is None:
            raise HTTPException(status_code=503, detail="Model is loading")
        return {"status": "ok"}

    @api.get("/info")
    async def info():
        model_info = api.state.model_info
        return {
            "model": {
                "sample_rate": int(model_info["sample_rate"]),
                "channels": int(model_info["channels"]),
                "feat_dim": int(model_info["feat_dim"]),
                "model_path": str(model_info["model_path"]),
            },
            "reference_audio_loaded": api.state.reference_latents is not None,
        }

    @api.post("/generate")
    async def generate(tts_request: GenerateRequest):
        if bool(tts_request.prompt_wav_base64) != bool(tts_request.prompt_wav_format):
            raise HTTPException(status_code=400, detail="prompt_wav_base64 and prompt_wav_format must be provided together")
        if tts_request.prompt_wav_base64 and not tts_request.prompt_text:
            raise HTTPException(status_code=400, detail="prompt_text is required with prompt audio")
        if bool(tts_request.ref_audio_wav_base64) != bool(tts_request.ref_audio_wav_format):
            raise HTTPException(status_code=400, detail="ref_audio_wav_base64 and ref_audio_wav_format must be provided together")

        server = api.state.server
        prompt_latents = None
        ref_latents = api.state.reference_latents
        if tts_request.prompt_wav_base64:
            prompt_latents = await _bytes_to_latents(
                server,
                tts_request.prompt_wav_base64,
                tts_request.prompt_wav_format or "wav",
                "prompt_wav_base64",
            )
        if tts_request.ref_audio_wav_base64:
            ref_latents = await _bytes_to_latents(
                server,
                tts_request.ref_audio_wav_base64,
                tts_request.ref_audio_wav_format or "wav",
                "ref_audio_wav_base64",
            )

        async def pcm_chunks():
            async for waveform in server.generate(
                target_text=tts_request.target_text,
                prompt_latents=prompt_latents,
                prompt_text=tts_request.prompt_text or "",
                ref_audio_latents=ref_latents,
                max_generate_length=tts_request.max_generate_length,
                temperature=tts_request.temperature,
                cfg_value=tts_request.cfg_value,
                seed=tts_request.seed,
            ):
                pcm = (np.clip(waveform, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
                if pcm:
                    yield pcm

        model_info = api.state.model_info
        return StreamingResponse(
            pcm_chunks(),
            media_type=f'audio/L16;rate={int(model_info["sample_rate"])};channels=1',
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "X-Audio-Sample-Rate": str(int(model_info["sample_rate"])),
                "X-Audio-Channels": "1",
                "X-Audio-Encoding": "s16le",
            },
        )

    return api
