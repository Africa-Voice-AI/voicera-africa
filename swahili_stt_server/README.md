# Swahili ASR (STT) Plugin

This directory contains the Swahili Automatic Speech Recognition (ASR) plugin for the VoicERA African Voice AI SDK. It implements a local FastAPI REST server that matches the standardized Msingi `/transcribe` API interface used by the voice pipeline.

The supervisor-facing engineering summary and the ASR evaluation report live in the separate documents repository (`voicera-docs`).

## Architecture

- **Framework**: FastAPI / PyTorch
- **Model**: [`msingiai/sauti-asr`](https://huggingface.co/msingiai/sauti-asr) - Msingi AI Sauti ASR model fine-tuned for Swahili speech recognition.
- **Interface**: REST API (Stateless, Base64 audio payloads)
- **Hardware**: Dynamically loads onto GPU (`cuda:0`) if available, falling back to CPU.

## Installation

### Prerequisites
- Python 3.10+
- PyTorch (with CUDA support if running on GPU)

### Setup
```bash
cd swahili_stt_server
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## Running the Server

Start the server on the default port (8001):
```bash
python server.py
```

To specify a custom port:
```bash
python server.py --port 8080
```

To specify the model explicitly:
```bash
python server.py --model msingiai/sauti-asr --port 8001
```

Run with Docker:
```bash
docker build -t voicera-swahili-asr ./swahili_stt_server
docker run --rm -p 8001:8001 voicera-swahili-asr
```

Run through the voice compose stack:
```bash
docker compose -f docker-compose.voice.yml up stt
```

## API Endpoints

### 1. Health Check
Checks if the model is loaded and identifies the active compute device.

**Request:**
`GET /health`

**Response:**
```json
{
  "status": "healthy",
  "device": "cuda:0",
  "model": "msingiai/sauti-asr",
  "provider": "Msingi AI"
}
```

### 2. Transcribe
Transcribes a 16kHz audio payload into Swahili text.

**Request:**
`POST /transcribe`
```json
{
  "audio_b64": "<base64_encoded_16kHz_int16_pcm_audio>",
  "language_id": "sw"
}
```

**Response:**
```json
{
  "text": "Habari yako, karibu kwenye mfumo wetu."
}
```

## Integration with VoicERA SDK

This server runs independently and is consumed by the VoicERA Pipecat pipeline via REST.

1. Start this plugin on port `8001`.
2. Set the voice server environment variable:
   ```bash
   MSINGI_STT_URL=http://localhost:8001
   ```
3. Configure an agent with:
   ```json
   {
     "name": "Msingi",
     "language": "Swahili",
     "model": "sauti-asr"
   }
   ```

The voice server still accepts the legacy `INDIC_STT_SERVER_URL` variable for backward compatibility, but new Swahili ASR deployments should use `MSINGI_STT_URL`.

## Evaluation

See [DATA_PREP_AND_FINETUNING.md](DATA_PREP_AND_FINETUNING.md) for the dataset layout, data preparation rules, and model fine-tuning workflow used for this plugin.

Create a CSV or JSONL manifest with labelled Swahili audio:

```csv
audio,text,dialect,use_case
data/sw_ke_001.wav,Habari yako leo,Kenyan,health_advisory
data/sw_tz_001.wav,Mkulima anaweza kutumia trekta,Tanzanian,agricultural_advisory
```

Run the evaluator against a local plugin server:

```bash
python evaluate_asr.py data/swahili_eval.csv \
  --endpoint http://localhost:8001 \
  --json-output output/swahili_asr_eval.json \
  --md-output output/swahili_asr_eval.md
```

The evaluator reports per-sample and aggregate WER, CER, latency, and real-time factor (RTF).

For GPU-backed benchmarking, point the same evaluator at a Modal endpoint instead of starting Docker locally:

```bash
python evaluate_asr.py data/swahili_eval.csv \
  --endpoint https://your-modal-endpoint.modal.run \
  --json-output output/swahili_asr_eval_modal.json \
  --md-output output/swahili_asr_eval_modal.md
```

To benchmark directly against clips stored in the Modal volumes without running a REST endpoint:

```bash
python -m modal run modal_sauti_asr_benchmark.py \
  --sample-limit 0 \
  --output-dir output/modal_sauti_asr_full
```
