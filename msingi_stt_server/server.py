"""
Msingi AI Sauti ASR Server
Uses msingiai/sauti-asr (Whisper-based, fine-tuned for Swahili)
Serves the same /transcribe REST API as the existing STT interface.
"""

import asyncio
import base64
import argparse

import numpy as np
import torch
from fastapi import FastAPI
from pydantic import BaseModel
import uvicorn
from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=8001)
parser.add_argument("--model", type=str, default="msingiai/sauti-asr")
args = parser.parse_args()

TARGET_SAMPLE_RATE = 16000
MIN_SAMPLES = 1600

app = FastAPI(title="Msingi AI Sauti ASR Server")
pipe = None
device = None


class TranscribeRequest(BaseModel):
    audio_b64: str
    language_id: str = "sw"


class TranscribeResponse(BaseModel):
    text: str


def transcribe_sync(audio_np: np.ndarray, language_id: str) -> str:
    try:
        if len(audio_np) < MIN_SAMPLES:
            return ""

        result = pipe(
            {"raw": audio_np, "sampling_rate": TARGET_SAMPLE_RATE},
            chunk_length_s=25,
            return_timestamps=False,
        )
        text = result.get("text", "")
        return text.strip() if text else ""

    except Exception as e:
        print(f"Transcription error: {e}")
        return ""


@app.on_event("startup")
async def load_model():
    global pipe, device
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    torch_dtype = torch.float16 if torch.cuda.is_available() else torch.float32

    print(f"Loading {args.model} on {device}...")

    model = AutoModelForSpeechSeq2Seq.from_pretrained(
        args.model,
        torch_dtype=torch_dtype,
        low_cpu_mem_usage=True,
        use_safetensors=True,
    )
    model.to(device)

    processor = AutoProcessor.from_pretrained(args.model)

    pipe = pipeline(
        "automatic-speech-recognition",
        model=model,
        tokenizer=processor.tokenizer,
        feature_extractor=processor.feature_extractor,
        torch_dtype=torch_dtype,
        device=device,
        chunk_length_s=25,
    )

    # Warm up
    dummy = np.zeros(TARGET_SAMPLE_RATE, dtype=np.float32)
    transcribe_sync(dummy, "sw")
    print(f"Msingi Sauti ASR ready ({args.model})")


@app.post("/transcribe", response_model=TranscribeResponse)
async def transcribe(request: TranscribeRequest):
    audio_bytes = base64.b64decode(request.audio_b64)
    audio_np = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0

    text = await asyncio.get_event_loop().run_in_executor(
        None, transcribe_sync, audio_np, request.language_id
    )

    return TranscribeResponse(text=text)


@app.get("/health")
async def health():
    return {
        "status": "healthy" if pipe is not None else "loading",
        "device": str(device),
        "model": args.model,
        "provider": "Msingi AI",
    }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=args.port)
