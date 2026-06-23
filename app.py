#!/usr/bin/env python3
"""
VoicERA Swahili - Gradio Web Interface
=======================================

Web interface for the Swahili voice AI pipeline:
  Audio -> Whisper ASR -> Swahili Gemma 1B -> Chatterbox TTS -> Audio

Launch: python app.py
Access: http://0.0.0.0:7860 or via the public *.gradio.live URL
"""

import os
import sys
import time
import tempfile
import traceback
import warnings

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning)

import gradio as gr

# Add project root to path so we can import the pipeline
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_voice_pipeline import (
    load_asr,
    load_llm,
    load_chatterbox,
    transcribe_audio,
    chat_llm,
    synthesize_speech,
    ASR_MODEL_ID,
    LLM_MODEL_ID,
    OUTPUT_DIR,
)

# ─── Preload models at startup ───────────────────────────────────────────────

def preload_models():
    """Load all models once at startup so requests are fast."""
    print("\n" + "=" * 60)
    print("PRELOADING MODELS (this takes a few minutes on CPU)...")
    print("=" * 60)

    t0 = time.time()

    print("\n[1/3] Loading ASR model...")
    try:
        load_asr()
        print("[1/3] ASR ready.")
    except Exception as e:
        print(f"[1/3] ASR failed to load: {e}")

    print("\n[2/3] Loading LLM model...")
    try:
        load_llm()
        print("[2/3] LLM ready.")
    except Exception as e:
        print(f"[2/3] LLM failed to load: {e}")

    print("\n[3/3] Loading Chatterbox TTS model...")
    try:
        load_chatterbox()
        print("[3/3] Chatterbox TTS ready.")
    except Exception as e:
        print(f"[3/3] Chatterbox TTS failed (will use MMS fallback): {e}")

    total = time.time() - t0
    print(f"\nAll models loaded in {total:.0f}s")
    print("=" * 60 + "\n")


# ─── Pipeline function for Gradio ────────────────────────────────────────────

def process_audio(audio_input, tts_engine="chatterbox"):
    """Run the full voice pipeline on uploaded/recorded audio.

    Args:
        audio_input: Audio file path from Gradio (mic or upload)
        tts_engine: TTS engine choice

    Returns:
        Tuple of (transcription, llm_response, output_audio_path, latency_text)
    """
    if audio_input is None:
        return (
            "No audio provided. Please record or upload audio.",
            "",
            None,
            "",
        )

    latency_parts = []
    pipeline_start = time.time()

    # ── Stage 1: ASR ──
    try:
        t0 = time.time()
        asr_result = transcribe_audio(audio_input)
        asr_time = time.time() - t0
        transcription = asr_result["text"]
        latency_parts.append(f"ASR: {asr_time:.1f}s")

        if not transcription.strip():
            return (
                "(empty transcription - no speech detected)",
                "",
                None,
                f"ASR: {asr_time:.1f}s",
            )
    except Exception as e:
        return (
            f"ASR Error: {str(e)}",
            "",
            None,
            f"ASR: FAILED",
        )

    # ── Stage 2: LLM ──
    try:
        t0 = time.time()
        llm_result = chat_llm(transcription)
        llm_time = time.time() - t0
        response_text = llm_result["text"]
        latency_parts.append(f"LLM: {llm_time:.1f}s")
    except Exception as e:
        return (
            transcription,
            f"LLM Error: {str(e)}",
            None,
            " | ".join(latency_parts) + f" | LLM: FAILED",
        )

    # ── Stage 3: TTS ──
    try:
        t0 = time.time()
        # Use a temp file for each request to avoid conflicts
        output_path = os.path.join(
            tempfile.gettempdir(),
            f"voicera_output_{int(time.time())}.wav",
        )
        tts_result = synthesize_speech(response_text, output_path, engine=tts_engine)
        tts_time = time.time() - t0
        engine_used = tts_result.get("engine", tts_engine)
        latency_parts.append(f"TTS ({engine_used}): {tts_time:.1f}s")
        audio_out = tts_result["output_path"]
    except Exception as e:
        traceback.print_exc()
        return (
            transcription,
            response_text,
            None,
            " | ".join(latency_parts) + f" | TTS: FAILED ({str(e)[:80]})",
        )

    total_time = time.time() - pipeline_start
    latency_parts.append(f"TOTAL: {total_time:.1f}s")
    latency_text = " | ".join(latency_parts)

    return transcription, response_text, audio_out, latency_text


def process_text_input(text_input, tts_engine="chatterbox"):
    """Run LLM + TTS on direct text input (skip ASR).

    Args:
        text_input: Swahili text to process
        tts_engine: TTS engine choice

    Returns:
        Tuple of (llm_response, output_audio_path, latency_text)
    """
    if not text_input or not text_input.strip():
        return "", None, "No text provided."

    latency_parts = []
    pipeline_start = time.time()

    # ── LLM ──
    try:
        t0 = time.time()
        llm_result = chat_llm(text_input.strip())
        llm_time = time.time() - t0
        response_text = llm_result["text"]
        latency_parts.append(f"LLM: {llm_time:.1f}s")
    except Exception as e:
        return f"LLM Error: {str(e)}", None, "LLM: FAILED"

    # ── TTS ──
    try:
        t0 = time.time()
        output_path = os.path.join(
            tempfile.gettempdir(),
            f"voicera_output_{int(time.time())}.wav",
        )
        tts_result = synthesize_speech(response_text, output_path, engine=tts_engine)
        tts_time = time.time() - t0
        engine_used = tts_result.get("engine", tts_engine)
        latency_parts.append(f"TTS ({engine_used}): {tts_time:.1f}s")
        audio_out = tts_result["output_path"]
    except Exception as e:
        traceback.print_exc()
        return (
            response_text,
            None,
            " | ".join(latency_parts) + f" | TTS: FAILED ({str(e)[:80]})",
        )

    total_time = time.time() - pipeline_start
    latency_parts.append(f"TOTAL: {total_time:.1f}s")
    latency_text = " | ".join(latency_parts)

    return response_text, audio_out, latency_text


# ─── Build Gradio Interface ──────────────────────────────────────────────────

def build_app():
    """Build and return the Gradio app."""

    with gr.Blocks(
        title="VoicERA Swahili",
        theme=gr.themes.Soft(),
    ) as app:
        gr.Markdown(
            """
            # VoicERA Swahili
            **End-to-end Swahili voice AI pipeline running fully on-device (CPU)**

            Speak or upload Swahili audio, and get a spoken response back.

            **Pipeline:** Whisper ASR  ->  Swahili Gemma 1B  ->  Chatterbox TTS
            """
        )

        with gr.Tabs():
            # ── Tab 1: Voice Input ──
            with gr.Tab("Voice Input"):
                with gr.Row():
                    with gr.Column(scale=1):
                        audio_input = gr.Audio(
                            label="Record or upload Swahili audio",
                            type="filepath",
                            sources=["microphone", "upload"],
                        )
                        tts_choice_voice = gr.Radio(
                            choices=["chatterbox", "mms"],
                            value="chatterbox",
                            label="TTS Engine",
                            info="Chatterbox = higher quality (slower on CPU), MMS = faster",
                        )
                        process_btn = gr.Button(
                            "Process",
                            variant="primary",
                            size="lg",
                        )

                    with gr.Column(scale=1):
                        transcription_out = gr.Textbox(
                            label="Transcription (ASR output)",
                            lines=3,
                            interactive=False,
                        )
                        response_out = gr.Textbox(
                            label="LLM Response",
                            lines=5,
                            interactive=False,
                        )
                        audio_output = gr.Audio(
                            label="Spoken Response",
                            type="filepath",
                            interactive=False,
                        )
                        latency_out = gr.Textbox(
                            label="Latency",
                            lines=1,
                            interactive=False,
                        )

                process_btn.click(
                    fn=process_audio,
                    inputs=[audio_input, tts_choice_voice],
                    outputs=[transcription_out, response_out, audio_output, latency_out],
                )

            # ── Tab 2: Text Input ──
            with gr.Tab("Text Input"):
                with gr.Row():
                    with gr.Column(scale=1):
                        text_input = gr.Textbox(
                            label="Type Swahili text",
                            placeholder="Habari yako? Unahitaji msaada gani leo?",
                            lines=3,
                        )
                        tts_choice_text = gr.Radio(
                            choices=["chatterbox", "mms"],
                            value="chatterbox",
                            label="TTS Engine",
                        )
                        process_text_btn = gr.Button(
                            "Process",
                            variant="primary",
                            size="lg",
                        )

                    with gr.Column(scale=1):
                        text_response_out = gr.Textbox(
                            label="LLM Response",
                            lines=5,
                            interactive=False,
                        )
                        text_audio_output = gr.Audio(
                            label="Spoken Response",
                            type="filepath",
                            interactive=False,
                        )
                        text_latency_out = gr.Textbox(
                            label="Latency",
                            lines=1,
                            interactive=False,
                        )

                process_text_btn.click(
                    fn=process_text_input,
                    inputs=[text_input, tts_choice_text],
                    outputs=[text_response_out, text_audio_output, text_latency_out],
                )

        gr.Markdown(
            """
            ---
            **Models:**
            ASR: `PaschalK/whisper-swahili-small` |
            LLM: `CraneAILabs/swahili-gemma-1b` |
            TTS: `ResembleAI/chatterbox` (default) / `facebook/mms-tts-swh` (fallback)

            *Running on CPU -- expect ~30-120s per request depending on response length.*
            """
        )

    return app


# ─── Main ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Preload all models before starting the server
    preload_models()

    # Build and launch
    app = build_app()
    app.launch(
        server_name="0.0.0.0",
        server_port=7860,
        share=True,
        show_error=True,
    )
