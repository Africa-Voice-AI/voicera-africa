# Swahili ASR Evaluation Report

## Overview
This report defines the reproducible evaluation procedure for the integrated Swahili Automatic Speech Recognition (ASR) plugin (`swahili_stt_server`) used within the African Voice AI SDK. The plugin uses the `msingiai/sauti-asr` model behind the SDK-compatible `/transcribe` REST interface.

## Model Details
- **Architecture**: Whisper (Transformer-based Encoder-Decoder)
- **Size**: Small (~244 million parameters, ~461 MB footprint)
- **Language Scope**: Swahili (sw)
- **Plugin Interface**: Base64-encoded 16 kHz 16-bit PCM input, JSON text output
- **SDK Provider**: `Msingi`
- **SDK Model ID**: `sauti-asr`

## Evaluation Command

Start the plugin:

```bash
python swahili_stt_server/server.py --model msingiai/sauti-asr --port 8001
```

Run the benchmark:

```bash
python swahili_stt_server/evaluate_asr.py data/swahili_eval.csv \
  --endpoint http://localhost:8001 \
  --json-output output/swahili_asr_eval.json \
  --md-output output/swahili_asr_eval.md
```

For the preferred GPU benchmark flow, run the same evaluator against a Modal-hosted endpoint:

```bash
python swahili_stt_server/evaluate_asr.py data/swahili_eval.csv \
  --endpoint https://your-modal-endpoint.modal.run \
  --json-output output/swahili_asr_eval_modal.json \
  --md-output output/swahili_asr_eval_modal.md
```

For direct Modal volume benchmarking without starting a REST server or Docker:

```bash
python -m modal run modal_sauti_asr_benchmark.py \
  --sample-limit 0 \
  --output-dir output/modal_sauti_asr_full
```

## Required Benchmark Dataset

Data preparation and fine-tuning procedures are documented in [DATA_PREP_AND_FINETUNING.md](DATA_PREP_AND_FINETUNING.md).

Recommended established Swahili ASR benchmark coverage:

| Benchmark | Why it matters | Current status |
|---|---|---|
| FLEURS `sw_ke` | Standard multilingual ASR benchmark used for cross-model comparison across 100+ languages | Covered in the Modal benchmark via FLEURS-derived held-out clips |
| OpenSLR SLR25 / ALFFA Swahili | Established African-language ASR resource with Swahili speech and transcripts | Covered in the Modal benchmark via OpenSLR-derived held-out clips |
| Mozilla Common Voice Swahili | Widely used crowd-sourced public ASR dataset for community comparability | Recommended next benchmark once an official Swahili test split is staged in Modal |
| Domain-specific Swahili advisory clips | Measures programme relevance for health and agriculture use cases | Recommended next benchmark when labelled partner clips are available |

Use a labelled manifest with the following fields:

| Field | Required | Notes |
|---|---:|---|
| `audio` | Yes | Relative or absolute path to WAV, MP3, FLAC, or another format supported by librosa/ffmpeg |
| `text` | Yes | Human reference transcript |
| `dialect` | No | Recommended values: `Kenyan`, `Tanzanian`, `Coastal` |
| `use_case` | No | Recommended values: `health_advisory`, `agricultural_advisory`, `general` |

Minimum acceptance split for Deliverable 1:

| Split | Minimum samples | Purpose |
|---|---:|---|
| Kenyan Swahili | 30 | Core deployment dialect coverage |
| Tanzanian Swahili | 30 | Cross-border standard Swahili coverage |
| Coastal Swahili | 20 | Coastal pronunciation and lexical variation |
| Health advisory | 20 | Domain vocabulary for advisory flows |
| Agricultural advisory | 20 | Domain vocabulary for cohort integrations |

## Metrics

| Metric | Source | Acceptance use |
|---|---|---|
| WER | `jiwer.wer` over normalized reference/prediction text | Primary accuracy measure |
| CER | `jiwer.cer` over normalized reference/prediction text | Robustness for spelling and morphology |
| Latency | Wall-clock `/transcribe` request duration | User experience in conversational flows |
| RTF | `latency_s / audio_duration_s` | Deployment readiness; values below 1.0 are faster than real time |

## Current Modal Benchmark Results

The current Deliverable 1 benchmark was run on Modal under the `msingi-ai` profile using an A10G GPU. The run loaded the staged model from `sauti-inference-models:/asr/msingiai-sauti-asr` and evaluated labelled clips directly from `sauti-asr-data:/swahili_asr/test_metadata.csv`.

- Modal run: `https://modal.com/apps/msingi-ai/main/ap-JtWSXVpkvjrShNcGmZZGvG`
- Model: `msingiai/sauti-asr`
- Samples: 2,478
- Audio duration: 3.771 hours
- WER: 15.65%
- CER: 4.88%
- Mean latency: 0.232 seconds per clip
- Mean RTF: 0.054
- Output artifacts: `output/modal_sauti_asr_full/sauti_asr_modal_benchmark.{md,json}` and `output/modal_sauti_asr_full/sauti_asr_modal_benchmark_details.csv`

| Source | Samples | Audio hours | WER | CER | Mean latency | Mean RTF |
|---|---:|---:|---:|---:|---:|---:|
| FLEURS | 487 | 1.928 | 13.39% | 3.77% | 0.370s | 0.026 |
| OpenSLR | 1,991 | 1.843 | 16.96% | 5.52% | 0.198s | 0.061 |

The upstream model card reports 13.72% WER and 3.88% CER on 500 held-out Kenyan Swahili samples. The Modal full-split benchmark above is broader than that upstream snapshot because it evaluates all 2,478 available held-out clips in the Modal volume.

## Integration Evaluation
- **API Standard**: The server wraps the model in a FastAPI REST endpoint compatible with the SDK's expected `/transcribe` payload.
- **SDK Wiring**: `voice_2_voice_server` can create the `Msingi` STT service for `Swahili` with model `sauti-asr`.
- **Endpoint Configuration**: `MSINGI_STT_URL` points the voice server to this plugin. `INDIC_STT_SERVER_URL` remains a legacy fallback.
- **Concurrency Handling**: Model inference runs in an executor so synchronous PyTorch generation does not block the FastAPI event loop.

## Deliverable 1 Acceptance Checklist

- Swahili ASR REST plugin runs locally, in Docker, or as a Modal GPU endpoint.
- Voice SDK can select `Msingi` + `Swahili` + `sauti-asr`.
- `/health` identifies model, device, and load status.
- `/transcribe` accepts base64 16 kHz PCM and returns transcribed text.
- Reproducible evaluator reports WER, CER, latency, and RTF.
- Final benchmark artifacts are produced from a labelled Swahili manifest.
- Data preparation and fine-tuning workflow is documented for future Swahili and additional African-language model contributions.
