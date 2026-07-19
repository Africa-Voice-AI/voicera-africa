import os
import time
import base64
import json
import urllib.request
import urllib.error
import numpy as np
import soundfile as sf
import librosa
from datasets import load_dataset
import jiwer

STT_ENDPOINT = os.getenv("INDIC_STT_SERVER_URL", "http://localhost:8001/transcribe")

def transcribe_audio_api(audio_data: np.ndarray, sample_rate: int) -> str:
    # Ensure audio is 16kHz before encoding
    if sample_rate != 16000:
        audio_data = librosa.resample(audio_data, orig_sr=sample_rate, target_sr=16000)
    
    # Convert float32 to int16
    audio_int16 = (audio_data * 32768.0).astype(np.int16)
    audio_bytes = audio_int16.tobytes()
    audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")
    
    payload = json.dumps({
        "audio_b64": audio_b64,
        "language_id": "sw"
    }).encode("utf-8")
    
    req = urllib.request.Request(
        STT_ENDPOINT, 
        data=payload, 
        headers={"Content-Type": "application/json"}
    )
    
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            res_data = json.loads(response.read().decode())
            return res_data.get("text", "")
    except urllib.error.URLError as e:
        print(f"Error calling STT API: {e}")
        return ""

def main():
    print("Loading test_audio.mp3...")
    audio_path = os.path.join(os.path.dirname(__file__), "test_audio.mp3")
    
    if not os.path.exists(audio_path):
        print(f"Error: Could not find {audio_path}")
        return

    # Load audio using librosa
    try:
        audio_array, sr = librosa.load(audio_path, sr=None)
    except Exception as e:
        print(f"Error loading audio file: {e}")
        return

    reference_text = "Habari za asubuhi, karibu katika matangazo yetu ya leo."
    duration_sec = len(audio_array) / sr

    print(f"\nEvaluating against STT Endpoint: {STT_ENDPOINT}")
    print("-" * 50)
    
    # Run inference
    start_time = time.time()
    pred_text = transcribe_audio_api(audio_array, sr)
    latency = time.time() - start_time
    
    print(f"Sample: test_audio.mp3 (Duration: {duration_sec:.2f}s)")
    print(f"Ref: {reference_text}")
    print(f"Pred: {pred_text}")
    print(f"Latency: {latency:.2f}s")
    print("-" * 50)
        
    # Calculate Metrics
    wer = jiwer.wer(reference_text, pred_text)
    cer = jiwer.cer(reference_text, pred_text)
    
    print("\n--- Evaluation Results ---")
    print(f"Word Error Rate (WER): {wer * 100:.2f}%")
    print(f"Character Error Rate (CER): {cer * 100:.2f}%")
    print(f"Latency: {latency:.2f}s")

if __name__ == "__main__":
    main()
