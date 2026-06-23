"""
Swahili STT Server using PaschalK/whisper-swahili-small
Matches the Msingi /transcribe REST API interface.
"""

import asyncio
import base64
import argparse

import numpy as np
import torch
from fastapi import FastAPI
from pydantic import BaseModel
import uvicorn
from transformers import WhisperProcessor, WhisperForConditionalGeneration

parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=8001)
args = parser.parse_args()

TARGET_SAMPLE_RATE = 16000
MIN_SAMPLES = 1600

app = FastAPI(title="Swahili STT Server")
model = None
processor = None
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

        # Whisper expects float32 audio normalized to [-1, 1]
        input_features = processor(
            audio_np,
            sampling_rate=TARGET_SAMPLE_RATE,
            return_tensors="pt",
        ).input_features.to(device)

        with torch.no_grad():
            predicted_ids = model.generate(
                input_features,
                language="sw",
                task="transcribe",
                max_new_tokens=256,
            )

        text = processor.batch_decode(predicted_ids, skip_special_tokens=True)
        if text and text[0]:
            return text[0].strip()
        return ""

    except Exception as e:
        print(f"Transcription error: {e}")
        return ""


@app.on_event("startup")
async def load_model():
    global model, processor, device
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    print(f"Loading Swahili Whisper model on {device}...")

    model_name = "PaschalK/whisper-swahili-small"
    processor = WhisperProcessor.from_pretrained(model_name)
    model = WhisperForConditionalGeneration.from_pretrained(model_name).to(device).eval()

    # Warm up
    dummy = np.zeros(TARGET_SAMPLE_RATE, dtype=np.float32)
    transcribe_sync(dummy, "sw")
    print("Swahili STT model ready")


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
        "status": "healthy" if model is not None else "loading",
        "device": str(device),
        "model": "PaschalK/whisper-swahili-small",
    }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=args.port)
