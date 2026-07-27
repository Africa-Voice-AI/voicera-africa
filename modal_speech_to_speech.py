"""VoicERA Swahili speech-to-speech demo on Modal.

Deploys three components under one Modal app:

- ``SautiASR``  (GPU)  msingiai/sauti-asr, exposing the Msingi-compatible
  ``POST /transcribe`` REST interface used by voice_2_voice_server.
- ``SautiTTS``  (GPU)  msingiai/sauti_tts_v2 (Chatterbox Swahili LoRA),
  exposing the Msingi-compatible ``POST /tts/stream`` NDJSON interface
  plus a convenience ``POST /tts`` that returns a full WAV.
- ``demo``      (CPU)  browser speech-to-speech demo page + orchestrator
  API that chains mic audio -> ASR -> OpenAI-compatible LLM -> TTS.

Deploy:
    modal deploy modal_speech_to_speech.py

Smoke test (TTS -> ASR roundtrip inside Modal):
    modal run modal_speech_to_speech.py::run_smoke

Secrets used:
    huggingface-secret   HF token for model downloads (already in workspace)
    openai-api-key       OPENAI_API_KEY (+ optional OPENAI_BASE_URL, LLM_MODEL)

Optional voice cloning reference (otherwise the Chatterbox default voice
is used):
    modal volume put sauti-demo-assets reference.wav reference.wav
"""

import base64
import io
import json
import os
import re
from pathlib import Path

import modal

app = modal.App("voicera-s2s")

hf_cache_volume = modal.Volume.from_name("hf-hub-cache", create_if_missing=True)
assets_volume = modal.Volume.from_name("sauti-demo-assets", create_if_missing=True)

hf_secret = modal.Secret.from_name("huggingface-secret")
openai_secret = modal.Secret.from_name("openai-api-key")

HF_HOME = "/cache/huggingface"
TOOLKIT_DIR = "/opt/chatterbox-finetuning"
BASE_MODEL_DIR = f"{TOOLKIT_DIR}/pretrained_models"
REFERENCE_AUDIO = "/assets/reference.wav"

ASR_MODEL_ID = os.environ.get("SAUTI_ASR_MODEL_ID", "msingiai/sauti-asr")
# VoxCPM2 full SFT - best Swahili TTS in the Msingi bake-off
# (plain-SW CER 0.007 vs 0.022 for the previous Chatterbox LoRA).
TTS_MODEL_ID = os.environ.get("SAUTI_TTS_MODEL_ID", "msingiai/sauti-tts-swahili-voxcpm")

# VoxCPM generation settings (see the model card)
VOXCPM_CFG = float(os.environ.get("VOXCPM_CFG", "2.0"))
VOXCPM_TIMESTEPS = int(os.environ.get("VOXCPM_TIMESTEPS", "10"))
# Bound runaway generation. The default (4096 patches) allows ~10 min of audio;
# a conversational sentence needs a small fraction of that, so cap it to keep a
# pathological case from stalling the conversation.
VOXCPM_MAX_LEN = int(os.environ.get("VOXCPM_MAX_LEN", "800"))
# Model emits 48 kHz; serve 24 kHz to halve payload size on mobile networks
# (speech has no meaningful energy above 12 kHz).
TTS_NATIVE_SR = 48000
TTS_OUTPUT_SR = int(os.environ.get("SAUTI_TTS_OUTPUT_SR", "24000"))

TARGET_SAMPLE_RATE = 16000
MIN_SAMPLES = 1600

# --- Swahili text normalization for TTS ---------------------------------
# TTS models read digits poorly; LLMs emit them constantly ("KSh 1,500",
# "punguzo la 25%"). Convert numbers, currency, and percentages to Swahili
# words before synthesis.

_SW_ONES = ["sifuri", "moja", "mbili", "tatu", "nne", "tano", "sita", "saba", "nane", "tisa"]
_SW_TENS = {
    10: "kumi", 20: "ishirini", 30: "thelathini", 40: "arobaini", 50: "hamsini",
    60: "sitini", 70: "sabini", 80: "themanini", 90: "tisini",
}


def _sw_int_to_words(n: int) -> str:
    if n < 0:
        return "hasi " + _sw_int_to_words(-n)
    if n < 10:
        return _SW_ONES[n]
    if n < 100:
        tens, unit = divmod(n, 10)
        word = _SW_TENS[tens * 10]
        return word if unit == 0 else f"{word} na {_SW_ONES[unit]}"
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        word = f"mia {_SW_ONES[hundreds]}"
        if rest == 0:
            return word
        if rest < 10:
            return f"{word} na {_SW_ONES[rest]}"
        return f"{word} {_sw_int_to_words(rest)}"
    for value, name in ((1_000_000_000, "bilioni"), (1_000_000, "milioni"), (1000, "elfu")):
        if n >= value:
            major, rest = divmod(n, value)
            word = f"{name} {_sw_int_to_words(major)}"
            if rest == 0:
                return word
            if rest < 10:
                return f"{word} na {_SW_ONES[rest]}"
            return f"{word} {_sw_int_to_words(rest)}"
    return str(n)


def _sw_num_words(numstr: str) -> str:
    numstr = numstr.replace(",", "")
    if "." in numstr:
        whole, frac = numstr.split(".", 1)
        frac_words = " ".join(_SW_ONES[int(d)] for d in frac if d.isdigit())
        return f"{_sw_int_to_words(int(whole or 0))} nukta {frac_words}"
    return _sw_int_to_words(int(numstr))


def normalize_swahili_text(text: str) -> str:
    """Expand currency, percentages, and bare numbers into Swahili words."""
    text = re.sub(
        r"\b(?:KSh|Ksh|KES|TSh|Tsh|TZS|USh|UGX|Sh)\.?\s*(\d[\d,]*(?:\.\d+)?)",
        lambda m: "shilingi " + _sw_num_words(m.group(1)),
        text,
    )
    text = re.sub(
        r"(\d[\d,]*(?:\.\d+)?)\s*%",
        lambda m: "asilimia " + _sw_num_words(m.group(1)),
        text,
    )
    text = re.sub(r"\d[\d,]*(?:\.\d+)?", lambda m: _sw_num_words(m.group(0)), text)
    return text

# Shared GPU image: covers both the Whisper-style ASR stack and the
# Chatterbox + LoRA TTS stack (mirrors modal_sauti_tts_benchmark.py).
gpu_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git", "libsndfile1")
    .pip_install(
        "accelerate>=0.31,<1",
        "chatterbox-tts==0.1.2",
        "fastapi[standard]",
        "ffmpeg-python",
        "huggingface-hub>=0.24,<1",
        "librosa==0.11.0",
        "num2words",
        "numpy>=1.26,<3",
        "omegaconf",
        "pandas",
        "peft==0.17.1",
        "pyloudnorm",
        "safetensors",
        "silero-vad==6.2.0",
        "soundfile==0.13.1",
        "torch==2.6.0",
        "torchaudio==2.6.0",
        "torchvision==0.21.0",
        "tqdm",
        "transformers>=4.41,<5",
    )
    .run_commands(
        f"git clone --depth 1 https://github.com/gokhaneraslan/chatterbox-finetuning.git {TOOLKIT_DIR}",
        f"cd {TOOLKIT_DIR} && python setup.py",
    )
    .env({"HF_HOME": HF_HOME})
)

# TTS image: VoxCPM2 Swahili (msingiai/sauti-tts-swahili-voxcpm). Kept separate
# from the ASR/Chatterbox image so their pinned torch stacks can't conflict.
voxcpm_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git", "libsndfile1")
    .pip_install(
        "voxcpm",
        "fastapi[standard]",
        "huggingface-hub>=0.24,<1",
        "numpy>=1.26,<3",
        "scipy",
        "soundfile>=0.12",
    )
    .env({"HF_HOME": HF_HOME})
)

demo_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg")
    .pip_install("fastapi[standard]", "numpy>=1.26,<3", "openai>=1.30,<3")
)


def _export_hf_token() -> None:
    """Map whatever key name the huggingface secret uses onto HF_TOKEN."""
    if os.environ.get("HF_TOKEN"):
        return
    for key in ("HUGGINGFACE_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HF_API_TOKEN", "HUGGINGFACE_API_KEY"):
        value = os.environ.get(key)
        if value:
            os.environ["HF_TOKEN"] = value
            return


@app.cls(
    image=gpu_image,
    gpu="A10G",
    timeout=300,
    scaledown_window=600,
    secrets=[hf_secret],
    volumes={HF_HOME: hf_cache_volume},
)
@modal.concurrent(max_inputs=4)
class SautiASR:
    @modal.enter()
    def load(self):
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

        _export_hf_token()
        self.device = "cuda:0" if torch.cuda.is_available() else "cpu"
        torch_dtype = torch.float16 if torch.cuda.is_available() else torch.float32

        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            ASR_MODEL_ID,
            torch_dtype=torch_dtype,
            low_cpu_mem_usage=True,
            use_safetensors=True,
        )
        model.to(self.device)
        processor = AutoProcessor.from_pretrained(ASR_MODEL_ID)
        self.pipe = pipeline(
            "automatic-speech-recognition",
            model=model,
            tokenizer=processor.tokenizer,
            feature_extractor=processor.feature_extractor,
            torch_dtype=torch_dtype,
            device=self.device,
            chunk_length_s=25,
        )

        import numpy as np

        self.pipe(
            {"raw": np.zeros(TARGET_SAMPLE_RATE, dtype=np.float32), "sampling_rate": TARGET_SAMPLE_RATE},
            chunk_length_s=25,
            return_timestamps=False,
        )
        print(f"Sauti ASR ready on {self.device}")

    def _transcribe_np(self, audio_np) -> str:
        if len(audio_np) < MIN_SAMPLES:
            return ""
        result = self.pipe(
            {"raw": audio_np, "sampling_rate": TARGET_SAMPLE_RATE},
            chunk_length_s=25,
            return_timestamps=False,
        )
        text = result.get("text", "")
        return text.strip() if text else ""

    @modal.method()
    def transcribe_pcm(self, pcm16_bytes: bytes) -> str:
        """Transcribe 16 kHz mono s16le PCM bytes."""
        import numpy as np

        audio_np = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        return self._transcribe_np(audio_np)

    @modal.asgi_app()
    def web(self):
        import asyncio

        import numpy as np
        from fastapi import FastAPI
        from pydantic import BaseModel

        api = FastAPI(title="Sauti ASR (Modal)")

        class TranscribeRequest(BaseModel):
            audio_b64: str
            language_id: str = "sw"

        @api.post("/transcribe")
        async def transcribe(request: TranscribeRequest):
            audio_bytes = base64.b64decode(request.audio_b64)
            audio_np = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            text = await asyncio.get_event_loop().run_in_executor(None, self._transcribe_np, audio_np)
            return {"text": text}

        @api.get("/health")
        async def health():
            return {
                "status": "healthy",
                "device": str(self.device),
                "model": ASR_MODEL_ID,
                "provider": "Msingi AI (Modal)",
            }

        return api


@app.cls(
    image=voxcpm_image,
    gpu="A10G",
    timeout=600,
    # VoxCPM takes ~170s to load (9.5 GB); stay warm longer so a pause in the
    # conversation doesn't cost a cold start.
    scaledown_window=1200,
    secrets=[hf_secret],
    volumes={HF_HOME: hf_cache_volume, "/assets": assets_volume},
)
@modal.concurrent(max_inputs=2)
class SautiTTS:
    @modal.enter()
    def load(self):
        import torch
        from voxcpm import VoxCPM

        _export_hf_token()
        self.model = VoxCPM.from_pretrained(TTS_MODEL_ID, load_denoiser=False)
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.sample_rate = TTS_OUTPUT_SR
        print(f"Sauti TTS (VoxCPM2 Swahili) ready on {self.device}, out_sr={self.sample_rate}")

    def _reference_audio(self, speaker: str = "default") -> str | None:
        # Named voices map to reference_<speaker>.wav on the assets volume
        # (e.g. "female", "male"); "default" falls back to reference.wav.
        if speaker and speaker != "default":
            named = Path(f"/assets/reference_{speaker}.wav")
            if named.exists():
                return str(named)
        path = os.environ.get("SAUTI_TTS_REF_AUDIO", REFERENCE_AUDIO)
        return path if Path(path).exists() else None

    def _set_seed(self, seed: int = 42):
        """VoxCPM cloning is stochastic: unseeded, every call re-rolls the
        timbre, so consecutive sentences sound like different speakers. Pinning
        the seed keeps one consistent voice per reference."""
        import random

        import numpy as np
        import torch

        random.seed(seed)
        np.random.seed(seed)
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)

    def _gen_kwargs(self, text: str, speaker: str) -> dict:
        reference = self._reference_audio(speaker)
        if not reference:
            raise RuntimeError(
                "VoxCPM needs a reference clip: upload one to the sauti-demo-assets "
                "volume as reference.wav (or reference_<speaker>.wav)"
            )
        # IMPORTANT (model card): pass reference_wav_path ONLY. Adding
        # prompt_wav_path/prompt_text makes VoxCPM generate prompt+target as one
        # sequence and splice it, which leaves an audible click and corrupts
        # words near the splice.
        return {
            "text": normalize_swahili_text(text),
            "reference_wav_path": reference,
            "cfg_value": VOXCPM_CFG,
            "inference_timesteps": VOXCPM_TIMESTEPS,
            "max_len": VOXCPM_MAX_LEN,
            "normalize": True,
            "denoise": False,
            "retry_badcase": False,  # low-latency serving; retries are for batch jobs
        }

    def _to_output_sr(self, wav):
        import numpy as np

        wav = np.asarray(wav, dtype=np.float32).squeeze()
        if wav.ndim > 1:
            wav = wav.mean(axis=0)
        if TTS_OUTPUT_SR != TTS_NATIVE_SR and len(wav):
            from math import gcd

            from scipy.signal import resample_poly

            g = gcd(TTS_OUTPUT_SR, TTS_NATIVE_SR)
            wav = resample_poly(wav, TTS_OUTPUT_SR // g, TTS_NATIVE_SR // g).astype(np.float32)
        return wav

    def _stream_waveform(self, text: str, speaker: str = "default"):
        """Yield audio chunks at self.sample_rate as VoxCPM generates them.

        Uses VoxCPM's native streaming generator so playback can start long
        before the sentence has finished synthesizing.
        """
        self._set_seed()
        for chunk in self.model._generate(streaming=True, **self._gen_kwargs(text, speaker)):
            out = self._to_output_sr(chunk)
            if len(out):
                yield out

    def _generate_waveform(self, text: str, speaker: str = "default"):
        """Synthesize text into a float32 waveform at self.sample_rate."""
        import numpy as np

        self._set_seed()
        wav = self._to_output_sr(self.model.generate(**self._gen_kwargs(text, speaker)))
        if not len(wav):
            raise RuntimeError("VoxCPM generated no audio")
        return np.asarray(wav, dtype=np.float32)

    @modal.method()
    def synthesize(self, text: str, speaker: str = "default") -> dict:
        """Return a full WAV (PCM16) for the given text."""
        import numpy as np
        import soundfile as sf

        waveform = self._generate_waveform(text, speaker)
        audio_int16 = (np.clip(waveform, -1.0, 1.0) * 32767).astype(np.int16)
        buffer = io.BytesIO()
        sf.write(buffer, audio_int16, self.sample_rate, format="WAV", subtype="PCM_16")
        return {"wav": buffer.getvalue(), "sample_rate": self.sample_rate}

    @modal.asgi_app()
    def web(self):
        import asyncio

        import numpy as np
        import soundfile as sf
        from fastapi import FastAPI, HTTPException, Request
        from fastapi.responses import Response, StreamingResponse
        from pydantic import BaseModel, Field

        api = FastAPI(title="Sauti TTS V2 (Modal)")

        class TTSRequest(BaseModel):
            text: str = Field(..., min_length=1, max_length=5000)
            description: str = Field(default="A clear, natural Swahili voice.")
            speaker: str = Field(default="default")
            play_steps_in_s: float = Field(default=0.5, gt=0, le=2.0)
            audio_prompt_path: str | None = Field(default=None)

        async def _waveform(text: str, speaker: str = "default"):
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, self._generate_waveform, text, speaker)

        @api.post("/tts/stream")
        async def stream_tts(request: Request, tts_request: TTSRequest):
            """NDJSON audio chunks emitted as VoxCPM generates them, so playback
            can start well before the sentence finishes synthesizing."""
            if not tts_request.text.strip():
                raise HTTPException(status_code=400, detail="Text cannot be empty")

            loop = asyncio.get_event_loop()

            def encode(chunk) -> str:
                audio_int16 = (np.clip(chunk, -1.0, 1.0) * 32767).astype(np.int16)
                return (
                    json.dumps(
                        {
                            "audio": base64.b64encode(audio_int16.tobytes()).decode("utf-8"),
                            "sample_rate": self.sample_rate,
                            "samples": len(chunk),
                        }
                    )
                    + "\n"
                )

            async def chunker():
                queue: asyncio.Queue = asyncio.Queue()
                SENTINEL = object()

                def produce():
                    try:
                        for chunk in self._stream_waveform(
                            tts_request.text, tts_request.speaker
                        ):
                            loop.call_soon_threadsafe(queue.put_nowait, chunk)
                    except Exception as exc:  # surface generation failures to the client
                        loop.call_soon_threadsafe(queue.put_nowait, exc)
                    finally:
                        loop.call_soon_threadsafe(queue.put_nowait, SENTINEL)

                loop.run_in_executor(None, produce)
                while True:
                    item = await queue.get()
                    if item is SENTINEL:
                        break
                    if isinstance(item, Exception):
                        yield json.dumps({"error": str(item)}) + "\n"
                        return
                    if await request.is_disconnected():
                        return
                    yield encode(item)
                yield json.dumps({"done": True}) + "\n"

            return StreamingResponse(
                chunker(),
                media_type="application/x-ndjson",
                headers={
                    "Cache-Control": "no-cache",
                    "X-Content-Type-Options": "nosniff",
                    "X-Accel-Buffering": "no",
                },
            )

        @api.post("/tts")
        async def tts(tts_request: TTSRequest):
            waveform = await _waveform(tts_request.text, tts_request.speaker)
            audio_int16 = (np.clip(waveform, -1.0, 1.0) * 32767).astype(np.int16)
            buffer = io.BytesIO()
            sf.write(buffer, audio_int16, self.sample_rate, format="WAV", subtype="PCM_16")
            return Response(content=buffer.getvalue(), media_type="audio/wav")

        @api.get("/health")
        async def health():
            return {
                "status": "healthy",
                "device": str(self.device),
                "sample_rate": self.sample_rate,
                "model": TTS_MODEL_ID,
                "base_model": "VoxCPM2 (full SFT)",
                "has_reference_audio": self._reference_audio() is not None,
                "voices": sorted(
                    ["default"]
                    + [p.stem.removeprefix("reference_") for p in Path("/assets").glob("reference_*.wav")]
                ),
            }

        return api


SYSTEM_PROMPT = os.environ.get(
    "SYSTEM_PROMPT",
    "Wewe ni msaidizi wa sauti wa VoicERA kwa ajili ya watumiaji Afrika Mashariki. "
    "Jibu kwa Kiswahili sanifu na rafiki. Jibu kwa ufupi sana: sentensi moja hadi tatu. "
    "Usitumie markdown, orodha, emoji, wala alama maalum - jibu lako litasomwa kwa sauti. "
    "Kama mtumiaji akizungumza Kiingereza, jibu kwa Kiswahili isipokuwa akuombe Kiingereza.",
)

DEMO_HTML = """<!DOCTYPE html>
<html lang="sw">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kliniki Huduma &middot; VoicERA Africa</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  html, body { height: 100%; }
  body {
    font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
    background: #020617; color: #f1f5f9;
    overflow-x: hidden; position: relative;
  }
  .glow { position: fixed; border-radius: 50%; filter: blur(90px); pointer-events: none; z-index: 0; }
  .glow.a { width: 520px; height: 520px; background: rgba(16,185,129,.10); top: -160px; left: 50%; transform: translateX(-50%); }
  .glow.b { width: 400px; height: 400px; background: rgba(59,130,246,.10); bottom: 0; right: 0; }

  header {
    position: relative; z-index: 2; display: flex; align-items: center; justify-content: space-between;
    gap: 12px; padding: 14px 24px; border-bottom: 1px solid rgba(255,255,255,.06); flex-wrap: wrap;
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .logo {
    width: 38px; height: 38px; border-radius: 12px; display: flex; align-items: center; justify-content: center;
    background: linear-gradient(135deg, #34d399, #059669); font-size: 20px;
  }
  .brand h1 { font-size: 1.02rem; font-weight: 600; }
  .brand h1 span { color: #34d399; font-weight: 400; }
  .brand p { font-size: .74rem; color: #94a3b8; }
  .pills { display: flex; align-items: center; gap: 8px; }
  .pill {
    display: inline-flex; align-items: center; gap: 6px; font-size: .72rem; padding: 5px 12px;
    border-radius: 999px; border: 1px solid rgba(255,255,255,.10); color: #cbd5e1; background: rgba(255,255,255,.04);
    cursor: default;
  }
  .pill.ok { border-color: rgba(16,185,129,.35); background: rgba(16,185,129,.10); color: #6ee7b7; }
  .pill.bad { border-color: rgba(239,68,68,.35); background: rgba(239,68,68,.10); color: #fca5a5; }
  .pill button, button.pill { cursor: pointer; font: inherit; }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; animation: blink 1.6s infinite; }
  @keyframes blink { 50% { opacity: .35; } }

  main {
    position: relative; z-index: 1; max-width: 1080px; margin: 0 auto; padding: 24px;
    display: grid; grid-template-columns: 1fr 380px; gap: 28px;
  }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; } }

  .stage { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 58vh; }
  .orbwrap { position: relative; width: 280px; height: 280px; display: flex; align-items: center; justify-content: center; }
  canvas { position: absolute; inset: 0; }
  #orb {
    position: relative; width: 158px; height: 158px; border-radius: 50%; border: none; cursor: pointer;
    display: flex; align-items: center; justify-content: center; color: white;
    background: linear-gradient(135deg, #475569, #1e293b);
    box-shadow: 0 22px 60px rgba(100,116,139,.35); transition: transform .12s, background .25s, box-shadow .25s;
    -webkit-user-select: none; user-select: none; touch-action: none;
  }
  #orb:active { transform: scale(.95); }
  #orb.rec { background: linear-gradient(135deg, #10b981, #047857); box-shadow: 0 22px 70px rgba(16,185,129,.45); }
  #orb.proc { background: linear-gradient(135deg, #f59e0b, #b45309); box-shadow: 0 22px 70px rgba(245,158,11,.4); cursor: wait; }
  #orb.speak { background: linear-gradient(135deg, #3b82f6, #1d4ed8); box-shadow: 0 22px 70px rgba(59,130,246,.45); }
  #orb svg { width: 46px; height: 46px; }
  #orb .spin { animation: rot 1s linear infinite; }
  @keyframes rot { to { transform: rotate(360deg); } }

  .caption { text-align: center; margin-top: 22px; min-height: 56px; }
  .caption .big { font-size: 1.15rem; font-weight: 500; }
  .caption .sub { font-size: .84rem; color: #94a3b8; margin-top: 4px; }
  .chips { margin-top: 14px; display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; max-width: 430px; }
  .chips .hint { width: 100%; text-align: center; font-size: .72rem; color: #64748b; }
  .chips .c {
    font-size: .74rem; color: #cbd5e1; padding: 5px 12px; border-radius: 999px;
    border: 1px solid rgba(255,255,255,.10); background: rgba(255,255,255,.04);
  }

  .panel {
    display: flex; flex-direction: column; border-radius: 18px; min-height: 58vh; max-height: 74vh;
    border: 1px solid rgba(255,255,255,.09); background: rgba(255,255,255,.03); backdrop-filter: blur(8px);
  }
  .panel .head { padding: 12px 16px; border-bottom: 1px solid rgba(255,255,255,.05); font-size: .86rem; font-weight: 500; }
  .panel .head span { color: #34d399; margin-right: 6px; }
  #log { flex: 1; overflow-y: auto; padding: 16px; display: flex; flex-direction: column; gap: 10px; }
  #log .empty { color: #64748b; font-size: .84rem; text-align: center; margin-top: 42px; padding: 0 12px; }
  .msg { max-width: 86%; padding: 9px 14px; border-radius: 16px; font-size: .86rem; line-height: 1.45; animation: rise .25s ease; }
  @keyframes rise { from { opacity: 0; transform: translateY(10px); } }
  .msg.user { align-self: flex-end; background: rgba(16,185,129,.14); border: 1px solid rgba(16,185,129,.22); border-bottom-right-radius: 6px; }
  .msg.bot  { align-self: flex-start; background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.10); border-bottom-left-radius: 6px; }
  .meta { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 8px; }
  .meta .t {
    font-size: .62rem; color: #94a3b8; padding: 2px 8px; border-radius: 999px;
    background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.10);
  }
  .meta .echo { color: #fbbf24; border-color: rgba(251,191,36,.3); background: rgba(251,191,36,.10); }
  .panel .foot { padding: 10px 16px; border-top: 1px solid rgba(255,255,255,.05); font-size: .68rem; color: #64748b; }
</style>
</head>
<body>
<div class="glow a"></div><div class="glow b"></div>

<header>
  <div class="brand">
    <div class="logo">&#127973;</div>
    <div>
      <h1>Kliniki Huduma <span>&middot; VoicERA Africa</span></h1>
      <p>Msaidizi wa kliniki kwa Kiswahili &middot; Sauti ASR + TTS on Modal GPUs</p>
    </div>
  </div>
  <div class="pills">
    <span id="health" class="pill"><span class="dot"></span> checking&hellip;</span>
    <button id="reset" class="pill" style="display:none">&#8635; New conversation</button>
  </div>
</header>

<main>
  <section class="stage">
    <div class="orbwrap">
      <canvas id="viz" width="280" height="280"></canvas>
      <button id="orb" aria-label="Hold to talk">
        <svg id="icoMic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
          <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" x2="12" y1="19" y2="22"/>
        </svg>
        <svg id="icoSpin" class="spin" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" style="display:none">
          <path d="M21 12a9 9 0 1 1-6.2-8.56"/>
        </svg>
        <svg id="icoVol" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" style="display:none">
          <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="currentColor" stroke="none"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 5.5a9 9 0 0 1 0 13"/>
        </svg>
      </button>
    </div>
    <div class="caption">
      <p class="big" id="cap">Shikilia kitufe, ongea Kiswahili</p>
      <p class="sub" id="sub">Hold the orb (or the space bar), speak Swahili, release.</p>
    </div>
    <div class="chips" id="chips">
      <span class="hint">Jaribu kusema / Try saying:</span>
      <span class="c">&ldquo;Ningependa kuweka miadi.&rdquo;</span>
      <span class="c">&ldquo;Mko wazi saa ngapi?&rdquo;</span>
      <span class="c">&ldquo;Je, daktari yupo kesho asubuhi?&rdquo;</span>
      <span class="c">&ldquo;Nataka kubadilisha miadi yangu.&rdquo;</span>
    </div>
  </section>

  <section class="panel">
    <div class="head"><span>&#10022;</span> Conversation</div>
    <div id="log"><p class="empty">Your conversation will appear here &mdash; live transcript, AI reply, and per-stage GPU latency.</p></div>
    <div class="foot">Sauti ASR + Sauti TTS V2 (Msingi AI) &middot; A10G GPUs on Modal &middot; scales to zero when idle</div>
  </section>
</main>

<script>
const orb = document.getElementById('orb');
const cap = document.getElementById('cap');
const sub = document.getElementById('sub');
const log = document.getElementById('log');
const chips = document.getElementById('chips');
const healthEl = document.getElementById('health');
const resetBtn = document.getElementById('reset');
const canvas = document.getElementById('viz');
const cctx = canvas.getContext('2d');
const icons = { mic: document.getElementById('icoMic'), spin: document.getElementById('icoSpin'), vol: document.getElementById('icoVol') };

let stage = 'idle', recorder = null, chunksBuf = [], history = [], analyser = null, audioCtx = null, raf = 0, timerId = 0, t0 = 0;

// Kliniki Huduma persona (mirrors the dashboard agent's config)
const AGENT_PROMPT = "Wewe ni msaidizi wa sauti wa kliniki ya afya, unayezungumza Kiswahili sanifu. " +
  "Kazi zako: kusaidia wagonjwa kuweka miadi (jina, siku, na saa wanayopendelea), kutoa taarifa za saa za kazi " +
  "(Jumatatu hadi Ijumaa, saa mbili asubuhi hadi saa kumi na moja jioni; Jumamosi hadi saa sita mchana), " +
  "na kujibu maswali ya jumla kuhusu huduma za kliniki. Kanuni muhimu: jibu kwa sentensi moja hadi mbili tu; " +
  "usitoe ushauri wa kitabibu wala utambuzi wa ugonjwa - mwelekeze mgonjwa amwone daktari; dharura zielekezwe " +
  "hospitali mara moja; kuwa mpole, mwenye subira, na mwenye heshima, hasa kwa wazee; mtu akikuamkia Shikamoo " +
  "jibu Marahaba; usitumie orodha, alama za maandishi, wala emoji - majibu yako yatasomwa kwa sauti; " +
  "malizia kwa swali au hatua inayofuata.";
const AGENT_VOICE = "female";
const AGENT_GREETING = "Habari! Karibu kliniki yetu. Ningependa kukusaidia - ungependa kuweka miadi au una swali?";

fetch('api/health').then(r => r.json()).then(h => {
  if (h.status === 'healthy') {
    healthEl.className = 'pill ok';
    healthEl.innerHTML = '<span class="dot"></span> ' + (h.llm_configured ? 'LLM: ' + h.llm_model : 'Echo mode &mdash; no LLM key');
  } else { healthEl.className = 'pill bad'; healthEl.innerHTML = '<span class="dot"></span> Service offline'; }
}).catch(() => { healthEl.className = 'pill bad'; healthEl.innerHTML = '<span class="dot"></span> Unreachable'; });

function setStage(s) {
  stage = s;
  orb.className = s === 'recording' ? 'rec' : s === 'processing' ? 'proc' : s === 'speaking' ? 'speak' : '';
  icons.mic.style.display = (s === 'idle' || s === 'recording') ? '' : 'none';
  icons.spin.style.display = s === 'processing' ? '' : 'none';
  icons.vol.style.display = s === 'speaking' ? '' : 'none';
  draw();
}

function draw() {
  cctx.clearRect(0, 0, 280, 280);
  const bars = 72, inner = 92, cx = 140, cy = 140;
  let data = null;
  if (analyser && stage === 'recording') { data = new Uint8Array(analyser.frequencyBinCount); analyser.getByteFrequencyData(data); }
  for (let i = 0; i < bars; i++) {
    const a = (i / bars) * Math.PI * 2 - Math.PI / 2;
    let m = 3;
    if (data) { m = 4 + (data[Math.floor((i / bars) * data.length * 0.7)] / 255) * 44; }
    else if (stage === 'speaking') { m = 6 + Math.abs(Math.sin(Date.now() / 130 + i * .6)) * 26; }
    else if (stage === 'processing') {
      const spin = (Date.now() / 600) % (Math.PI * 2);
      const d = Math.abs(((a - spin + Math.PI * 3) % (Math.PI * 2)) - Math.PI);
      m = 3 + Math.max(0, Math.PI - d * 2.2) * 9;
    }
    cctx.strokeStyle = stage === 'recording' ? 'rgba(52,211,153,.9)' : stage === 'speaking' ? 'rgba(96,165,250,.9)'
      : stage === 'processing' ? 'rgba(251,191,36,.9)' : 'rgba(148,163,184,.35)';
    cctx.lineWidth = 3; cctx.lineCap = 'round';
    cctx.beginPath();
    cctx.moveTo(cx + Math.cos(a) * inner, cy + Math.sin(a) * inner);
    cctx.lineTo(cx + Math.cos(a) * (inner + m), cy + Math.sin(a) * (inner + m));
    cctx.stroke();
  }
  cancelAnimationFrame(raf);
  if (stage !== 'idle') raf = requestAnimationFrame(draw);
}
draw();

function addMsg(cls, text, timings, echo) {
  if (log.querySelector('.empty')) log.innerHTML = '';
  const div = document.createElement('div');
  div.className = 'msg ' + cls;
  div.textContent = text;
  if (cls === 'bot' && (timings || echo)) {
    const meta = document.createElement('div');
    meta.className = 'meta';
    if (echo) { const e = document.createElement('span'); e.className = 't echo'; e.textContent = 'echo mode'; meta.appendChild(e); }
    if (timings) {
      [['ASR', timings.asr_s], ['LLM', timings.llm_s], ['TTS', timings.tts_s], ['total', timings.total_s]].forEach(([k, v]) => {
        const s = document.createElement('span'); s.className = 't'; s.textContent = k + ' ' + Number(v).toFixed(1) + 's'; meta.appendChild(s);
      });
    }
    div.appendChild(meta);
  }
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
}

async function startRec() {
  if (stage !== 'idle') return;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioCtx = new AudioContext();
    analyser = audioCtx.createAnalyser(); analyser.fftSize = 256;
    audioCtx.createMediaStreamSource(stream).connect(analyser);
    recorder = new MediaRecorder(stream);
    chunksBuf = [];
    recorder.ondataavailable = e => chunksBuf.push(e.data);
    recorder.onstop = () => {
      stream.getTracks().forEach(t => t.stop());
      audioCtx.close().catch(() => {}); analyser = null;
      send(new Blob(chunksBuf, { type: recorder.mimeType }));
    };
    recorder.start();
    t0 = Date.now();
    timerId = setInterval(() => { cap.textContent = 'Inarekodi\\u2026 ' + ((Date.now() - t0) / 1000).toFixed(1) + 's'; }, 100);
    setStage('recording');
    sub.textContent = 'Ninakusikiliza \\u2014 ongea sasa \\u00b7 Listening';
  } catch (e) { sub.textContent = 'Microphone blocked \\u2014 allow mic access and retry'; }
}

function stopRec() {
  if (recorder && recorder.state === 'recording') { recorder.stop(); recorder = null; clearInterval(timerId); }
}

async function send(blob) {
  setStage('processing');
  cap.textContent = 'Inafikiria\\u2026';
  sub.textContent = history.length === 0 ? 'First turn warms up the GPUs (can take 1\\u20133 min)' : 'Inasindika\\u2026 \\u00b7 Processing';
  chips.style.display = 'none';
  try {
    const buf = new Uint8Array(await blob.arrayBuffer());
    let bin = '';
    for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
    const res = await fetch('api/converse', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ audio_b64: btoa(bin), mime_type: blob.type, history: history,
                             system_prompt: AGENT_PROMPT, speaker: AGENT_VOICE })
    });
    if (!res.ok) throw new Error('HTTP ' + res.status + ': ' + (await res.text()).slice(0, 200));
    const d = await res.json();
    if (!d.transcript) { setStage('idle'); cap.textContent = 'Sikukusikia vizuri'; sub.textContent = 'Didn\\u2019t catch that \\u2014 try again'; return; }
    addMsg('user', d.transcript);
    addMsg('bot', d.reply, d.timings, !d.llm_used);
    history.push({ role: 'user', content: d.transcript }, { role: 'assistant', content: d.reply });
    history = history.slice(-12);
    resetBtn.style.display = '';
    if (d.audio_b64) {
      const player = new Audio('data:audio/wav;base64,' + d.audio_b64);
      setStage('speaking'); cap.textContent = 'Inajibu\\u2026'; sub.textContent = 'Inazungumza \\u00b7 Speaking';
      player.onended = () => { setStage('idle'); cap.textContent = 'Shikilia kitufe, ongea Kiswahili'; sub.textContent = 'Hold the orb, speak Swahili, release.'; };
      await player.play().catch(() => { player.onended(); });
    } else {
      setStage('idle'); cap.textContent = 'Shikilia kitufe, ongea Kiswahili'; sub.textContent = d.error || '';
    }
  } catch (e) {
    setStage('idle'); cap.textContent = 'Hitilafu \\u00b7 Error'; sub.textContent = e.message || 'Something went wrong';
  }
}

function showGreeting() {
  addMsg('bot', AGENT_GREETING);
  history.push({ role: 'assistant', content: AGENT_GREETING });
}

resetBtn.onclick = () => {
  history = [];
  log.innerHTML = '';
  resetBtn.style.display = 'none'; chips.style.display = '';
  showGreeting();
};

showGreeting();

orb.addEventListener('mousedown', startRec);
window.addEventListener('mouseup', stopRec);
orb.addEventListener('touchstart', e => { e.preventDefault(); startRec(); });
orb.addEventListener('touchend', e => { e.preventDefault(); stopRec(); });
window.addEventListener('keydown', e => { if (e.code === 'Space' && !e.repeat && stage === 'idle') { e.preventDefault(); startRec(); } });
window.addEventListener('keyup', e => { if (e.code === 'Space' && stage === 'recording') { e.preventDefault(); stopRec(); } });
</script>
</body>
</html>"""


@app.function(
    image=demo_image,
    timeout=600,
    secrets=[openai_secret],
)
@modal.concurrent(max_inputs=20)
@modal.asgi_app()
def demo():
    import asyncio
    import subprocess
    import tempfile

    from fastapi import FastAPI, HTTPException
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import HTMLResponse
    from pydantic import BaseModel, Field

    api = FastAPI(title="VoicERA Speech-to-Speech Demo")
    api.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    asr = SautiASR()
    tts = SautiTTS()

    class ConverseRequest(BaseModel):
        audio_b64: str
        mime_type: str = "audio/webm"
        history: list[dict] = Field(default_factory=list)
        system_prompt: str | None = Field(default=None, max_length=4000)
        speaker: str = "default"

    def _decode_to_pcm16k(audio_bytes: bytes) -> bytes:
        """Convert any browser audio container to 16 kHz mono s16le PCM."""
        with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as handle:
            handle.write(audio_bytes)
            src = handle.name
        try:
            result = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-i", src, "-ac", "1", "-ar", str(TARGET_SAMPLE_RATE),
                    "-f", "s16le", "-acodec", "pcm_s16le", "-",
                ],
                capture_output=True,
                timeout=60,
            )
            if result.returncode != 0:
                raise HTTPException(
                    status_code=400,
                    detail=f"Could not decode audio: {result.stderr.decode('utf-8', 'ignore')[:300]}",
                )
            return result.stdout
        finally:
            os.unlink(src)

    def _llm_reply(
        transcript: str, history: list[dict], system_prompt: str | None = None
    ) -> tuple[str, bool, str | None]:
        """Return (reply, llm_used, error). Falls back to echo mode without a key."""
        api_key = os.environ.get("OPENAI_API_KEY", "")
        if not api_key or "REPLACE" in api_key.upper():
            return f"Nimekusikia ukisema: {transcript}", False, "OPENAI_API_KEY not configured in Modal secret 'openai-api-key'"
        try:
            from openai import OpenAI

            client = OpenAI()  # reads OPENAI_API_KEY / OPENAI_BASE_URL from env
            messages = [{"role": "system", "content": system_prompt or SYSTEM_PROMPT}]
            for turn in history[-12:]:
                if turn.get("role") in ("user", "assistant") and turn.get("content"):
                    messages.append({"role": turn["role"], "content": str(turn["content"])[:2000]})
            messages.append({"role": "user", "content": transcript})
            completion = client.chat.completions.create(
                model=os.environ.get("LLM_MODEL", "gpt-4o-mini"),
                messages=messages,
                max_tokens=200,
                temperature=0.7,
            )
            reply = (completion.choices[0].message.content or "").strip()
            if not reply:
                raise RuntimeError("empty completion")
            return reply, True, None
        except Exception as exc:  # keep the voice loop alive even if the LLM fails
            return f"Nimekusikia ukisema: {transcript}", False, f"LLM error: {exc}"

    @api.get("/", response_class=HTMLResponse)
    async def index():
        return DEMO_HTML

    @api.post("/api/converse")
    async def converse(request: ConverseRequest):
        import time

        audio_bytes = base64.b64decode(request.audio_b64)
        if not audio_bytes:
            raise HTTPException(status_code=400, detail="Empty audio")
        loop = asyncio.get_event_loop()
        pcm = await loop.run_in_executor(None, _decode_to_pcm16k, audio_bytes)
        if len(pcm) < MIN_SAMPLES * 2:
            return {"transcript": "", "reply": "", "audio_b64": None, "llm_used": False,
                    "error": "Audio too short"}

        t0 = time.perf_counter()
        transcript = await asr.transcribe_pcm.remote.aio(pcm)
        asr_s = time.perf_counter() - t0
        if not transcript:
            return {"transcript": "", "reply": "", "audio_b64": None, "llm_used": False,
                    "error": "No speech recognized"}

        t1 = time.perf_counter()
        reply, llm_used, error = await loop.run_in_executor(
            None, _llm_reply, transcript, request.history, request.system_prompt
        )
        llm_s = time.perf_counter() - t1

        audio_b64 = None
        sample_rate = None
        t2 = time.perf_counter()
        try:
            synth = await tts.synthesize.remote.aio(reply, request.speaker)
            audio_b64 = base64.b64encode(synth["wav"]).decode("utf-8")
            sample_rate = synth["sample_rate"]
        except Exception as exc:
            error = f"{error + ' | ' if error else ''}TTS error: {exc}"
        tts_s = time.perf_counter() - t2

        return {
            "transcript": transcript,
            "reply": reply,
            "llm_used": llm_used,
            "llm_model": os.environ.get("LLM_MODEL", "gpt-4o-mini") if llm_used else None,
            "audio_b64": audio_b64,
            "sample_rate": sample_rate,
            "timings": {
                "asr_s": round(asr_s, 2),
                "llm_s": round(llm_s, 2),
                "tts_s": round(tts_s, 2),
                "total_s": round(asr_s + llm_s + tts_s, 2),
            },
            "error": error,
        }

    @api.get("/api/health")
    async def health():
        return {
            "status": "healthy",
            "llm_configured": bool(
                os.environ.get("OPENAI_API_KEY")
                and "REPLACE" not in os.environ.get("OPENAI_API_KEY", "").upper()
            ),
            "llm_model": os.environ.get("LLM_MODEL", "gpt-4o-mini"),
            "llm_base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        }

    return api


@app.function(image=demo_image, timeout=1800)
def smoke(text: str = "Habari yako! Karibu kwenye jaribio la VoicERA.") -> dict:
    """TTS -> ASR roundtrip: synthesize Swahili, then transcribe the output."""
    import wave

    import numpy as np

    synth = SautiTTS().synthesize.remote(text)
    with wave.open(io.BytesIO(synth["wav"]), "rb") as reader:
        sample_rate = reader.getframerate()
        frames = reader.readframes(reader.getnframes())
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32)

    if sample_rate != TARGET_SAMPLE_RATE:
        duration = len(audio) / sample_rate
        target_len = int(duration * TARGET_SAMPLE_RATE)
        audio = np.interp(
            np.linspace(0, len(audio) - 1, target_len),
            np.arange(len(audio)),
            audio,
        )
    pcm16 = audio.astype(np.int16).tobytes()

    transcript = SautiASR().transcribe_pcm.remote(pcm16)
    return {
        "input_text": text,
        "tts_sample_rate": synth["sample_rate"],
        "tts_audio_seconds": round(len(frames) / 2 / sample_rate, 2),
        "asr_transcript": transcript,
    }


@app.local_entrypoint()
def run_smoke(text: str = "Habari yako! Karibu kwenye jaribio la VoicERA."):
    print(json.dumps(smoke.remote(text), indent=2, ensure_ascii=False))
