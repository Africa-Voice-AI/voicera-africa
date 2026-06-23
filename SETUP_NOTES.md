# VoicERA Local Pipeline Setup — Luganda/Swahili (No GPU, No Telephony)

## Status: WORKING

The core voice pipeline runs end-to-end: `audio_in.wav -> ASR -> LLM -> TTS -> audio_out.wav`

## Architecture

```
Original VoicERA (India):
  Vobiz Telephony -> Pipecat WebSocket -> Msingi STT -> OpenAI/Kenpath LLM -> Msingi TTS -> Telephony

Our Simplified Pipeline (Africa):
  audio_in.wav -> Whisper ASR (CPU) -> DeepSeek-V3-1 (Azure Foundry) -> Chatterbox TTS (HF Space) -> audio_out.wav
```

## Components

### ASR: OpenAI Whisper `small` (local CPU)
- **Latency**: ~2s for a 2.4s clip on 8-core CPU
- **Quality for Luganda**: Poor — Whisper doesn't officially support Luganda (lg). It auto-detects as Swahili and produces rough transliterations
- **Quality for Swahili**: Good — Swahili is officially supported
- **Model size**: 461MB
- **Upgrade path**: facebook/mms-1b-all supports Luganda natively but needs GPU or would be very slow on CPU. The Sauti ASR from MsingiAI Kenya would be ideal if we get access.

### LLM: DeepSeek-V3-1 via Azure AI Foundry
- **Latency**: ~1s
- **Quality**: Excellent Luganda generation — correctly responds in Luganda, handles code-switching
- **Cost**: Azure Foundry credits
- **Available models**: DeepSeek-V3-1, DeepSeek-R1-0528, GPT-4.1, gpt-4o-mini, Kimi-K2.5, Llama-3-3-70B-Instruct, Mistral-Large-3, Cohere-Command-A
- **Upgrade path**: Replace with our E2B model via vLLM when ready

### TTS: Chatterbox Luganda (HF Spaces)
- **Latency**: 8-75s (depends on Space warm/cold state)
- **Quality**: Good Luganda speech synthesis
- **Constraint**: Free tier HF Space, cold starts are slow
- **Upgrade path**: Self-host Chatterbox on a GPU VM, or use Sauti TTS from MsingiAI Kenya

## What We Skipped from VoicERA

1. **Frontend (Next.js)** — Not needed for pipeline testing
2. **Backend (FastAPI + MongoDB + MinIO)** — Agent management, call recordings — not needed yet
3. **Telephony (Vobiz/Africa's Talking)** — Will add later with Africa's Talking SIP
4. **Pipecat real-time pipeline** — The WebSocket-based streaming pipeline needs telephony; our test script runs batch mode
5. **Docker Compose** — Not needed; everything runs directly

## What Needs to Change for Production Luganda/Swahili

### In the VoicERA codebase:

1. **`config/stt_mappings.py`** — Add Luganda and Swahili language mappings
2. **`config/tts_mappings.py`** — Add Luganda and Swahili language mappings  
3. **`config/llm_mappings.py`** — Add Azure Foundry as an LLM provider
4. **`api/services.py`** — Add Azure Foundry LLM service factory, Chatterbox TTS service, Whisper/MMS STT service
5. **Telephony serializer** — Replace Vobiz serializer with Africa's Talking SIP serializer
6. **Environment config** — Add AZURE_FOUNDRY_KEY, CHATTERBOX_TTS_URL, etc.

### New services to implement:
- `services/azure_foundry/llm.py` — OpenAI-compatible but with api-key header
- `services/chatterbox/tts.py` — REST client for Chatterbox TTS (similar to IndicParlerRESTTTSService)
- `services/whisper/stt.py` — Local Whisper STT service (or MMS for Luganda)

## Running the Test Pipeline

```bash
# Full pipeline (ASR + LLM + TTS)
python test_voice_pipeline.py --input audio.wav

# Skip TTS (fast, for testing ASR+LLM)
python test_voice_pipeline.py --skip-tts

# Direct text input (skip ASR)
python test_voice_pipeline.py --text "Oli otya?"

# Different LLM model
python test_voice_pipeline.py --model GPT-4.1

# Swahili mode
python test_voice_pipeline.py --input swahili_audio.wav --language sw
```

## Key Blockers

1. **ASR quality for Luganda** — Whisper doesn't support Luganda. Options:
   - MMS-1B-ALL (supports Luganda but needs GPU or is very slow on CPU)
   - Sauti ASR from MsingiAI Kenya (need API access)
   - Fine-tune Whisper on Luganda data (SALT corpus, 85h)

2. **TTS latency** — Chatterbox on free HF Space is 8-75s. Options:
   - Self-host on GPU VM
   - Get dedicated HF Space with GPU

3. **Real-time streaming** — Current pipeline is batch mode. For real-time voice:
   - Need Pipecat services integrated
   - Need Africa's Talking SIP transport
   - Need WebSocket-based ASR (streaming Whisper or MMS)

## Files

- `test_voice_pipeline.py` — Working end-to-end test script
- `output/audio_out.wav` — Last generated TTS output
- `output/pipeline_results.json` — Last pipeline run results
