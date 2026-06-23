#!/bin/bash
set -e

# VoicERA Voice Pipeline - Local Installer
# Installs core dependencies for STT, TTS, and LLM serving.

echo "=== VoicERA Voice Pipeline Installer ==="
echo ""

# Core dependencies (required)
echo "[1/2] Installing core dependencies ..."
pip install torch --index-url https://download.pytorch.org/whl/cpu 2>/dev/null || pip install torch
pip install transformers fastapi uvicorn soundfile librosa numpy

echo ""
echo "[2/2] Core dependencies installed."
echo ""

# Optional dependencies
echo "Optional packages (install manually if needed):"
echo "  pip install chatterbox-tts torchaudio   # Chatterbox TTS (high quality)"
echo "  pip install vllm                        # vLLM for GPU LLM serving"
echo "  pip install TTS                         # Coqui TTS / XTTS"
echo ""

echo "=== Setup complete ==="
echo ""
echo "Quick start:"
echo "  # Start STT server (Swahili Whisper)"
echo "  python deploy/stt_server.py --model PaschalK/whisper-swahili-small --port 8001"
echo ""
echo "  # Start TTS server (MMS Swahili)"
echo "  python deploy/tts_server.py --model facebook/mms-tts-swh --port 8002"
echo ""
echo "  # Start LLM server (via Ollama)"
echo "  python deploy/llm_server.py --backend ollama --model swahili-gemma-1b --port 8080"
echo ""
echo "  # Or run the full stack with Docker Compose:"
echo "  docker compose -f docker-compose.voice.yml up"
