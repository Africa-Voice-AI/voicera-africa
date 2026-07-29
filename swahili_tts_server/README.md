# Swahili TTS Plugin Server

> **Production status (July 2026):** the platform's production TTS is now
> **`msingiai/sauti-tts-swahili-voxcpm`** (VoxCPM2 full SFT, trained on CINECA
> Leonardo — plain-Swahili CER 0.007), served on Modal GPUs behind the same
> Msingi interface. See
> [`DELIVERABLE_2_TECHNICAL_REPORT.md`](DELIVERABLE_2_TECHNICAL_REPORT.md) and
> [`../MODAL_DEPLOYMENT.md`](../MODAL_DEPLOYMENT.md). This directory remains
> the self-hosted Sauti TTS V2 (Chatterbox LoRA) plugin.

This directory contains the Swahili Text-to-Speech (TTS) plugin for the Voice AI SDK. It wraps the MsingiAI [`msingiai/sauti_tts_v2`](https://huggingface.co/msingiai/sauti_tts_v2) model behind the SDK-compatible Msingi `/tts/stream` REST interface.

## Architecture

- **Model:** `msingiai/sauti_tts_v2`
- **Base model:** Chatterbox standard TTS backbone
- **Adapter:** LoRA adapter in `new_lang_adapter`
- **Framework:** FastAPI / Uvicorn
- **Transport:** HTTP POST with `application/x-ndjson` streaming response
- **Audio Output:** 24 kHz, 16-bit PCM, base64-encoded in NDJSON chunks
- **Speaker Conditioning:** Requires a short reference audio prompt

## Runtime Requirement

`msingiai/sauti_tts_v2` is not a standalone Transformers TTS checkpoint. The Hugging Face repository publishes a Chatterbox LoRA adapter that must be loaded on top of the Chatterbox backbone through the Chatterbox fine-tuning toolkit.

For local development:

```bash
git clone https://github.com/gokhaneraslan/chatterbox-finetuning.git /opt/chatterbox-finetuning
cd /opt/chatterbox-finetuning
python setup.py
```

Set:

```bash
CHATTERBOX_FINETUNING_DIR=/opt/chatterbox-finetuning
CHATTERBOX_BASE_MODEL_DIR=/opt/chatterbox-finetuning/pretrained_models
SAUTI_TTS_MODEL_ID=msingiai/sauti_tts_v2
SAUTI_TTS_REF_AUDIO=/absolute/path/to/reference.wav
```

The Docker image performs the toolkit clone and `setup.py` step during build.

## API Endpoints

### `POST /tts/stream`

Accepts Swahili text and streams back audio chunks as NDJSON.

```json
{
  "text": "Habari yako? Unahitaji msaada gani leo?",
  "description": "A clear, natural Swahili voice.",
  "speaker": "default",
  "play_steps_in_s": 0.5,
  "audio_prompt_path": "/data/tts_reference/reference.wav"
}
```

`audio_prompt_path` is optional if `SAUTI_TTS_REF_AUDIO` is configured.

### `GET /health`

Returns the health status and model readiness of the TTS server.

## Running the Server

```bash
python swahili_tts_server/server.py
```

The server binds to `0.0.0.0:8002` by default.

## Integration with Voice AI SDK

Set the voice server environment variable:

```bash
MSINGI_TTS_URL=http://localhost:8002
```

Agent configuration example:

```json
{
  "tts_model": {
    "name": "Msingi",
    "model": "sauti_tts_v2",
    "speaker": "default",
    "language": "Swahili"
  }
}
```

The SDK routes assistant text into this plugin and receives streamed PCM audio chunks for playback.

## Evaluation

Run the latency and audio artifact evaluator against a running plugin:

```bash
python swahili_tts_server/evaluate_tts.py \
  --endpoint http://localhost:8002 \
  --audio-prompt-path /absolute/path/to/reference.wav \
  --output-dir output/swahili_tts_eval
```

Run the Modal GPU benchmark:

```bash
python -m modal run modal_sauti_tts_benchmark.py \
  --output-dir output/modal_sauti_tts_benchmark
```

The evaluator writes:

- `swahili_tts_eval.json`: machine-readable latency, duration, chunking, and RTF metrics
- `swahili_tts_eval.md`: human-readable benchmark table
- `wav/`: generated WAV samples for listening review

## Deliverable 2 Documents

- `DIALECT_COVERAGE_NOTES.md`: dialect coverage and known limitations
- `EVALUATION_REPORT.md`: benchmark procedure, metrics, and artifacts
- `DELIVERABLE_2_TECHNICAL_REPORT.md`: implementation, validation, outcomes, and acceptance checklist
