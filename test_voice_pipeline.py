#!/usr/bin/env python3
"""
Swahili Voice Pipeline: ASR -> LLM -> TTS
==========================================

Runs a fully local voice AI pipeline (no APIs, no GPU required):
  audio_in.wav -> Whisper Swahili ASR -> Swahili Gemma 1B LLM -> TTS -> audio_out.wav

Components:
  - ASR: PaschalK/whisper-swahili-small (fine-tuned Whisper for Swahili, CPU)
  - LLM: CraneAILabs/swahili-gemma-1b (Gemma 3 1B fine-tuned for Swahili, CPU)
  - TTS: ResembleAI/chatterbox (multilingual, supports Swahili) [DEFAULT]
         Fallback: facebook/mms-tts-swh (lightweight MMS TTS for Swahili)

Usage:
  python test_voice_pipeline.py                          # full pipeline with generated test audio
  python test_voice_pipeline.py --input my_audio.wav     # custom input
  python test_voice_pipeline.py --text "Habari yako?"    # skip ASR, go straight to LLM+TTS
  python test_voice_pipeline.py --skip-tts               # ASR+LLM only (no TTS)
  python test_voice_pipeline.py --tts-engine mms         # use lightweight MMS TTS
"""

import argparse
import json
import os
import sys
import time
import warnings
from pathlib import Path
import requests

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning)

# ─── Configuration ───────────────────────────────────────────────────────────

ASR_MODEL_ID = "PaschalK/whisper-swahili-small"
LLM_MODEL_ID = "CraneAILabs/swahili-gemma-1b"
TTS_CHATTERBOX_ID = "ResembleAI/chatterbox"
TTS_MMS_ID = "facebook/mms-tts-swh"

OUTPUT_DIR = Path(__file__).parent / "output"
TEST_AUDIO = OUTPUT_DIR / "test_input.wav"

SYSTEM_PROMPT = (
    "Wewe ni msaidizi wa sauti anayezungumza Kiswahili. "
    "Husaidia watumiaji na maswali ya kila siku kwa njia ya mazungumzo ya asili. "
    "Weka majibu mafupi (sentensi 1-3) kwa sababu hii ni mazungumzo ya sauti."
)

TEST_PROMPTS = [
    "Habari yako? Unahitaji msaada gani leo?",
    "Niambie kuhusu mji wa Nairobi.",
]

# ─── Globals (lazy-loaded) ──────────────────────────────────────────────────
_asr_pipeline = None
_llm_tokenizer = None
_llm_model = None
_chatterbox_model = None
_mms_model = None
_mms_tokenizer = None


# ─── ASR Component ─────────────────────────────────────────────────────────

def load_asr():
    """Load the Swahili Whisper ASR pipeline (cached after first call)."""
    global _asr_pipeline
    if _asr_pipeline is not None:
        return _asr_pipeline

    from transformers import pipeline as hf_pipeline

    print(f"[ASR] Loading model: {ASR_MODEL_ID}")
    t0 = time.time()
    _asr_pipeline = hf_pipeline(
        "automatic-speech-recognition",
        model=ASR_MODEL_ID,
        device="cpu",
    )
    print(f"[ASR] Model loaded in {time.time() - t0:.1f}s")
    return _asr_pipeline


def transcribe_audio(audio_path: str) -> dict:
    """Transcribe audio using the Swahili Whisper model.

    Args:
        audio_path: Path to audio file (WAV, MP3, etc.)

    Returns:
        dict with 'text', 'duration_s' keys
    """
    pipe = load_asr()

    print(f"[ASR] Transcribing: {audio_path}")
    t0 = time.time()

    result = pipe(
        audio_path,
        generate_kwargs={"language": "sw", "task": "transcribe"},
    )
    elapsed = time.time() - t0

    text = result["text"].strip()
    print(f"[ASR] Transcription ({elapsed:.1f}s): {text}")

    return {"text": text, "duration_s": elapsed}


# ─── LLM Component ────────────────────────────────────────────────────────

def load_llm():
    """Load the Swahili Gemma 1B model and tokenizer (cached)."""
    global _llm_tokenizer, _llm_model
    if _llm_model is not None:
        return _llm_tokenizer, _llm_model

    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM

    print(f"[LLM] Loading model: {LLM_MODEL_ID}")
    t0 = time.time()

    _llm_tokenizer = AutoTokenizer.from_pretrained(LLM_MODEL_ID)
    _llm_model = AutoModelForCausalLM.from_pretrained(
        LLM_MODEL_ID,
        dtype=torch.float32,
        device_map="cpu",
    )
    _llm_model.eval()

    print(f"[LLM] Model loaded in {time.time() - t0:.1f}s")
    return _llm_tokenizer, _llm_model


def chat_llm(user_message: str, max_new_tokens: int = 200, deepseek_api_key: str = None) -> dict:
    """Generate a Swahili response using Swahili Gemma 1B or DeepSeek API.

    Args:
        user_message: The transcribed user speech (in Swahili)
        max_new_tokens: Maximum tokens to generate
        deepseek_api_key: Optional API key to use DeepSeek API instead of local LLM

    Returns:
        dict with 'text', 'duration_s' keys
    """
    if deepseek_api_key:
        return _chat_deepseek(user_message, deepseek_api_key, max_new_tokens)

    import torch

    tokenizer, model = load_llm()

    # Build prompt — try chat template first, fall back to simple format
    try:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ]
        prompt = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
    except Exception:
        # Fallback: simple prompt format
        prompt = f"<start_of_turn>user\n{SYSTEM_PROMPT}\n\n{user_message}<end_of_turn>\n<start_of_turn>model\n"

    print(f"[LLM] Generating response for: '{user_message[:80]}'")
    t0 = time.time()

    inputs = tokenizer(prompt, return_tensors="pt")
    input_len = inputs["input_ids"].shape[1]

    with torch.no_grad():
        outputs = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=True,
            temperature=0.7,
            top_p=0.9,
            repetition_penalty=1.2,
        )

    # Decode only the new tokens
    new_tokens = outputs[0][input_len:]
    reply = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
    elapsed = time.time() - t0

    print(f"[LLM] Response ({elapsed:.1f}s): {reply[:200]}")

    return {"text": reply, "duration_s": elapsed}

def _chat_deepseek(user_message: str, api_key: str, max_new_tokens: int) -> dict:
    """Helper to call DeepSeek API."""
    print(f"[LLM] Generating response using DeepSeek API for: '{user_message[:80]}'")
    t0 = time.time()
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message}
        ],
        "max_tokens": max_new_tokens,
        "temperature": 0.7
    }
    
    try:
        response = requests.post(
            "https://api.deepseek.com/chat/completions",
            headers=headers,
            json=payload,
            timeout=30
        )
        response.raise_for_status()
        reply = response.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        print(f"[LLM] DeepSeek API Error: {e}")
        reply = "Samahani, nina tatizo la mtandao. Tafadhali jaribu tena."
        
    elapsed = time.time() - t0
    print(f"[LLM] DeepSeek Response ({elapsed:.1f}s): {reply[:200]}")
    return {"text": reply, "duration_s": elapsed}

# ─── TTS Component ────────────────────────────────────────────────────────

def load_chatterbox():
    """Load and cache the Chatterbox TTS model."""
    global _chatterbox_model
    if _chatterbox_model is not None:
        return _chatterbox_model
    from chatterbox.tts import ChatterboxTTS
    print(f"[TTS] Loading Chatterbox model...")
    t0 = time.time()
    _chatterbox_model = ChatterboxTTS.from_pretrained(device="cpu")
    print(f"[TTS] Chatterbox loaded in {time.time() - t0:.1f}s")
    return _chatterbox_model


def synthesize_chatterbox(text: str, output_path: str) -> dict:
    """Synthesize speech using ResembleAI Chatterbox (multilingual, supports Swahili).

    Args:
        text: Text to synthesize (Swahili)
        output_path: Where to save the output WAV file

    Returns:
        dict with 'output_path', 'duration_s', 'audio_duration_s' keys
    """
    import torch
    import torchaudio

    tts_model = load_chatterbox()

    print(f"[TTS] Synthesizing: '{text[:80]}'")
    t0 = time.time()

    wav = tts_model.generate(text)
    elapsed = time.time() - t0

    # Save audio
    torchaudio.save(output_path, wav, tts_model.sr)
    audio_duration = wav.shape[-1] / tts_model.sr

    print(f"[TTS] Synthesis completed in {elapsed:.1f}s")
    print(f"[TTS] Output audio: {audio_duration:.1f}s @ {tts_model.sr}Hz")
    print(f"[TTS] Audio saved to: {output_path}")

    return {
        "output_path": output_path,
        "duration_s": elapsed,
        "audio_duration_s": audio_duration,
        "engine": "chatterbox",
    }


def load_mms():
    """Load and cache the MMS-TTS model."""
    global _mms_model, _mms_tokenizer
    if _mms_model is not None:
        return _mms_tokenizer, _mms_model
    import torch
    from transformers import VitsModel, AutoTokenizer as AT
    print(f"[TTS] Loading MMS-TTS Swahili model: {TTS_MMS_ID}")
    t0 = time.time()
    _mms_tokenizer = AT.from_pretrained(TTS_MMS_ID)
    _mms_model = VitsModel.from_pretrained(TTS_MMS_ID)
    _mms_model.eval()
    print(f"[TTS] MMS loaded in {time.time() - t0:.1f}s")
    return _mms_tokenizer, _mms_model


def synthesize_mms(text: str, output_path: str) -> dict:
    """Synthesize speech using Facebook MMS-TTS for Swahili (lightweight fallback).

    Args:
        text: Text to synthesize (Swahili)
        output_path: Where to save the output WAV file

    Returns:
        dict with 'output_path', 'duration_s', 'audio_duration_s' keys
    """
    import torch
    import numpy as np
    import soundfile as sf

    tokenizer, model = load_mms()

    print(f"[TTS] Synthesizing: '{text[:80]}'")
    t0 = time.time()

    inputs = tokenizer(text, return_tensors="pt")
    with torch.no_grad():
        output = model(**inputs)

    waveform = output.waveform[0].cpu().numpy()
    sr = model.config.sampling_rate
    elapsed = time.time() - t0

    sf.write(output_path, waveform, sr)
    audio_duration = len(waveform) / sr

    print(f"[TTS] Synthesis completed in {elapsed:.1f}s")
    print(f"[TTS] Output audio: {audio_duration:.1f}s @ {sr}Hz")
    print(f"[TTS] Audio saved to: {output_path}")

    return {
        "output_path": output_path,
        "duration_s": elapsed,
        "audio_duration_s": audio_duration,
        "engine": "mms-tts-swh",
    }


def synthesize_speech(text: str, output_path: str, engine: str = "chatterbox") -> dict:
    """Synthesize speech with the chosen TTS engine.

    Args:
        text: Text to synthesize
        output_path: Where to save WAV
        engine: 'chatterbox' or 'mms'

    Returns:
        dict with result info
    """
    if engine == "chatterbox":
        try:
            return synthesize_chatterbox(text, output_path)
        except Exception as e:
            print(f"[TTS] Chatterbox failed ({e}), falling back to MMS...")
            return synthesize_mms(text, output_path)
    else:
        return synthesize_mms(text, output_path)


# ─── Test Audio Generation ────────────────────────────────────────────────

def create_test_audio(text: str = None, output_path: str = None) -> str:
    """Create a test Swahili audio file using MMS-TTS.

    Args:
        text: Swahili text to synthesize (default: greeting)
        output_path: Where to save (default: OUTPUT_DIR/test_input.wav)

    Returns:
        Path to the generated audio file
    """
    if text is None:
        text = TEST_PROMPTS[0]
    if output_path is None:
        output_path = str(TEST_AUDIO)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    print(f"\n[TEST] Generating test input audio...")
    print(f"[TEST] Text: '{text}'")

    result = synthesize_mms(text, output_path)
    print(f"[TEST] Test audio created: {output_path}")
    return output_path


# ─── Full Pipeline ────────────────────────────────────────────────────────

def run_pipeline(
    input_audio: str = None,
    input_text: str = None,
    skip_tts: bool = False,
    tts_engine: str = "chatterbox",
    output_dir: str = None,
    deepseek_api_key: str = None,
) -> dict:
    """Run the full voice pipeline.

    Either input_audio or input_text must be provided.

    Args:
        input_audio: Path to input audio file
        input_text: Direct text input (skips ASR)
        skip_tts: If True, skip TTS synthesis
        tts_engine: 'chatterbox' or 'mms'
        output_dir: Directory for output files
        deepseek_api_key: Optional API key for DeepSeek

    Returns:
        dict with results from each pipeline stage
    """
    if output_dir is None:
        output_dir = str(OUTPUT_DIR)
    os.makedirs(output_dir, exist_ok=True)

    results = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "config": {
            "asr_model": ASR_MODEL_ID,
            "llm_model": LLM_MODEL_ID,
            "tts_engine": tts_engine,
        },
        "stages": {},
    }
    pipeline_start = time.time()

    # ── Stage 1: ASR ──
    if input_text:
        print(f"\n{'='*60}")
        print(f"STAGE 1: ASR (SKIPPED - using provided text)")
        print(f"{'='*60}")
        user_text = input_text
        results["stages"]["asr"] = {"skipped": True, "text": input_text}
    else:
        print(f"\n{'='*60}")
        print(f"STAGE 1: ASR ({ASR_MODEL_ID})")
        print(f"{'='*60}")
        if not input_audio or not os.path.exists(input_audio):
            print(f"[ERROR] Audio file not found: {input_audio}")
            return results

        asr_result = transcribe_audio(input_audio)
        user_text = asr_result["text"]
        results["stages"]["asr"] = asr_result

    if not user_text:
        print("[ERROR] No text from ASR - empty transcription")
        return results

    # ── Stage 2: LLM ──
    print(f"\n{'='*60}")
    llm_name = "DeepSeek API" if deepseek_api_key else LLM_MODEL_ID
    print(f"STAGE 2: LLM ({llm_name})")
    print(f"{'='*60}")

    llm_result = chat_llm(user_text, deepseek_api_key=deepseek_api_key)
    assistant_text = llm_result["text"]
    results["stages"]["llm"] = llm_result

    # ── Stage 3: TTS ──
    if skip_tts:
        print(f"\n{'='*60}")
        print(f"STAGE 3: TTS (SKIPPED)")
        print(f"{'='*60}")
        results["stages"]["tts"] = {"skipped": True}
    else:
        print(f"\n{'='*60}")
        print(f"STAGE 3: TTS ({tts_engine})")
        print(f"{'='*60}")

        output_path = os.path.join(output_dir, "audio_out.wav")
        tts_result = synthesize_speech(assistant_text, output_path, engine=tts_engine)
        results["stages"]["tts"] = tts_result

    # ── Summary ──
    total_time = time.time() - pipeline_start
    results["total_duration_s"] = total_time

    print(f"\n{'='*60}")
    print(f"PIPELINE SUMMARY")
    print(f"{'='*60}")
    print(f"  User input:     {user_text[:100]}")
    print(f"  LLM response:   {assistant_text[:100]}")
    if not skip_tts and results["stages"].get("tts", {}).get("output_path"):
        print(f"  Output audio:   {results['stages']['tts']['output_path']}")
    print(f"  Total time:     {total_time:.1f}s")

    print(f"\n  Timing breakdown:")
    for stage_name in ["asr", "llm", "tts"]:
        stage = results["stages"].get(stage_name, {})
        if stage.get("skipped"):
            continue
        if "duration_s" in stage:
            print(f"    {stage_name.upper():5s}: {stage['duration_s']:.1f}s")

    # Save results JSON
    results_path = os.path.join(output_dir, "pipeline_results.json")
    with open(results_path, "w") as f:
        json.dump(results, f, indent=2, default=str)
    print(f"\n  Results saved to: {results_path}")

    return results


# ─── CLI ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Swahili Voice Pipeline: ASR -> LLM -> TTS (fully local, CPU)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Full pipeline (generates test audio, then runs ASR -> LLM -> TTS)
  python test_voice_pipeline.py

  # Custom audio input
  python test_voice_pipeline.py --input my_audio.wav

  # Skip ASR, provide text directly
  python test_voice_pipeline.py --text "Habari yako? Unahitaji msaada gani leo?"

  # ASR + LLM only (no TTS)
  python test_voice_pipeline.py --skip-tts

  # Use Chatterbox TTS instead of MMS
  python test_voice_pipeline.py --tts-engine chatterbox

Models:
  ASR: PaschalK/whisper-swahili-small
  LLM: CraneAILabs/swahili-gemma-1b
  TTS: facebook/mms-tts-swh (default) | ResembleAI/chatterbox
        """,
    )
    parser.add_argument("--input", "-i", type=str, help="Input audio file path")
    parser.add_argument("--text", "-t", type=str, help="Direct text input (skips ASR)")
    parser.add_argument("--skip-tts", action="store_true", help="Skip TTS synthesis")
    parser.add_argument(
        "--tts-engine",
        choices=["mms", "chatterbox"],
        default="chatterbox",
        help="TTS engine to use (default: chatterbox)",
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        type=str,
        default=str(OUTPUT_DIR),
        help=f"Output directory (default: {OUTPUT_DIR})",
    )
    parser.add_argument(
        "--generate-test-audio",
        action="store_true",
        help="Generate a test audio file and exit",
    )
    parser.add_argument(
        "--deepseek-api-key",
        type=str,
        default=os.environ.get("DEEPSEEK_API_KEY"),
        help="DeepSeek API Key (can also set DEEPSEEK_API_KEY env var)"
    )

    args = parser.parse_args()

    # Generate test audio mode
    if args.generate_test_audio:
        create_test_audio()
        return

    # Determine input
    input_audio = args.input
    if not input_audio and not args.text:
        # Generate test audio on-the-fly
        print("[SETUP] No input provided. Generating Swahili test audio...")
        input_audio = create_test_audio()

    print(f"\n{'#'*60}")
    print(f"# Swahili Voice Pipeline (fully local, CPU)")
    print(f"# ASR: {ASR_MODEL_ID}")
    llm_label = "DeepSeek API" if args.deepseek_api_key else LLM_MODEL_ID
    print(f"# LLM: {llm_label}")
    tts_label = "MMS-TTS-Swahili" if args.tts_engine == "mms" else "Chatterbox"
    print(f"# TTS: {tts_label if not args.skip_tts else 'DISABLED'}")
    print(f"{'#'*60}")

    results = run_pipeline(
        input_audio=input_audio,
        input_text=args.text,
        skip_tts=args.skip_tts,
        tts_engine=args.tts_engine,
        output_dir=args.output_dir,
        deepseek_api_key=args.deepseek_api_key,
    )

    return results


if __name__ == "__main__":
    main()
