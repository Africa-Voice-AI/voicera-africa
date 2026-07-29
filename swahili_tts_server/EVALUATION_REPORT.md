# Swahili TTS Evaluation Report

> **Note (July 2026):** this report evaluates the Sauti TTS V2 (Chatterbox
> LoRA) plugin. The production model has since been upgraded to
> `msingiai/sauti-tts-swahili-voxcpm` (VoxCPM2 full SFT); its evaluation —
> including the model bake-off and dual-ASR-judge methodology — is documented
> in [`DELIVERABLE_2_TECHNICAL_REPORT.md`](DELIVERABLE_2_TECHNICAL_REPORT.md).

## Overview

This report defines the reproducible evaluation procedure for the Swahili Text-to-Speech (TTS) plugin integrated into the African Voice AI SDK. The plugin uses MsingiAI [`msingiai/sauti_tts_v2`](https://huggingface.co/msingiai/sauti_tts_v2), a Swahili Chatterbox LoRA adapter, behind the SDK-compatible Msingi `/tts/stream` REST interface.

## Model Details

- **Model**: `msingiai/sauti_tts_v2`
- **Base Model**: Chatterbox standard TTS backbone
- **Training Method**: LoRA fine-tuning
- **Training Dataset**: Google WaxalNLP `swa_tts`
- **Language Scope**: Swahili (`sw`)
- **SDK Provider**: `Msingi`
- **SDK Model ID**: `sauti_tts_v2`
- **Output Sample Rate**: 24 kHz
- **Speaker Conditioning**: Short reference audio prompt required

## Upstream Established Benchmark

The upstream MsingiAI model card reports evaluation on a held-out set of 48 Swahili sentences covering general text, code-switching, named entities, and numbers/dates. Intelligibility was measured using two ASR judges and audio quality was estimated with UTMOS.

| Scope | Whisper large-v3 WER | Whisper large-v3 CER | Jacaranda ASR WER | Jacaranda ASR CER | UTMOS |
|---|---:|---:|---:|---:|---:|
| Overall | 38.8% | 8.8% | 13.9% | 3.8% | 3.887 |
| Plain Swahili | 38.4% | 8.6% | 9.2% | 2.2% | 3.871 |
| Code Switch | 40.0% | 9.4% | 27.9% | 8.4% | 3.934 |
| General | 32.0% | 6.9% | 14.8% | 3.6% | 3.872 |
| Named Entities | 42.1% | 9.4% | 2.7% | 0.5% | 3.897 |
| Numbers and Dates | 41.1% | 9.5% | 10.0% | 2.6% | 3.844 |

The Jacaranda ASR CER is the most useful intelligibility proxy for this Swahili-specific model because Swahili morphology can inflate WER.

## Evaluation Command

Start the plugin:

```bash
python swahili_tts_server/server.py
```

Run the local evaluator:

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

## Benchmark Prompt Set

The bundled `benchmark_prompts.csv` includes prompts for:

- Kenyan Swahili
- Tanzanian Swahili
- Coastal Swahili
- Standard Swahili
- Health advisory
- Agricultural advisory
- Public service
- Finance
- Code-switching

## Metrics

| Metric | Definition | Acceptance Use |
|---|---|---|
| First chunk latency | Time from request start to the first streamed audio chunk | Conversational responsiveness |
| Total latency | End-to-end synthesis request duration | Deployment performance |
| Audio duration | Duration of generated WAV output | Sanity check for speech length |
| Real-Time Factor | `total_latency_s / audio_duration_s` | Values below 1.0 indicate faster-than-real-time generation |
| Chunk count | Number of streamed audio chunks | Streaming behavior validation |

## Listening Review

Automated TTS metrics do not fully measure pronunciation, naturalness, or dialect suitability. The generated WAV files should therefore be reviewed by Swahili speakers using the rubric in `DIALECT_COVERAGE_NOTES.md`.

Recommended review criteria:

- Intelligibility
- Pronunciation
- Naturalness
- Domain fit
- Dialect/register fit

## Current Modal Benchmark Status

The current Deliverable 2 benchmark was run on Modal under the `msingi-ai` profile using an A10G GPU. The run loaded the Chatterbox base model, downloaded the `msingiai/sauti_tts_v2` LoRA adapter, used a held-out Swahili WAV from the existing `sauti-asr-data` volume as the Chatterbox reference prompt, and synthesized the bundled dialect/domain prompt set.

- Modal run: `https://modal.com/apps/msingi-ai/main/ap-ETwZKbBN1XRdhRocWy6kMc`
- Model: `msingiai/sauti_tts_v2`
- Base model: `ResembleAI/chatterbox`
- Reference audio: `sauti-asr-data:/swahili_asr/wavs/fleurs/fleurs_test_1.wav`
- Device: A10G GPU (`cuda`)
- Samples: 12
- Mean latency: 7.401 seconds
- Mean generated audio duration: 3.827 seconds
- Mean RTF: 1.905
- Post-warm mean latency: 5.557 seconds
- Post-warm mean RTF: 1.517
- Output artifacts: `output/modal_sauti_tts_benchmark/sauti_tts_modal_benchmark.{md,json}`, `output/modal_sauti_tts_benchmark/sauti_tts_modal_benchmark_details.csv`, and `output/modal_sauti_tts_benchmark/wav/*.wav`

The first sample includes model warm-up and one-time Silero VAD cache setup, so the post-warm metrics are a better proxy for steady-state inference behavior.

| ID | Dialect | Use case | Latency | Audio duration | RTF |
|---|---|---|---:|---:|---:|
| sw_ke_001 | Kenyan | general | 27.689s | 4.492s | 6.164 |
| sw_ke_002 | Kenyan | health_advisory | 2.117s | 1.360s | 1.557 |
| sw_ke_003 | Kenyan | agricultural_advisory | 7.259s | 5.440s | 1.334 |
| sw_tz_001 | Tanzanian | general | 7.989s | 5.366s | 1.489 |
| sw_tz_002 | Tanzanian | health_advisory | 5.989s | 4.400s | 1.361 |
| sw_tz_003 | Tanzanian | agricultural_advisory | 3.207s | 2.022s | 1.586 |
| sw_coast_001 | Coastal | general | 9.480s | 5.900s | 1.607 |
| sw_coast_002 | Coastal | health_advisory | 5.353s | 3.238s | 1.653 |
| sw_coast_003 | Coastal | agricultural_advisory | 1.452s | 0.840s | 1.729 |
| sw_formal_001 | Standard | public_service | 7.915s | 5.766s | 1.373 |
| sw_formal_002 | Standard | finance | 1.942s | 1.240s | 1.566 |
| sw_codeswitch_001 | Urban | code_switching | 8.419s | 5.862s | 1.436 |

## Deliverable 2 Acceptance Checklist

- Swahili TTS REST plugin runs locally, in Docker, or on Modal.
- Voice SDK can select `Msingi` + `Swahili` + `sauti_tts_v2`.
- `/health` identifies model, base model, sample rate, and load status.
- `/tts/stream` accepts Swahili text and streams base64 PCM audio chunks.
- Reproducible evaluator reports latency, duration, RTF, and generated sample files.
- Dialect coverage notes describe Kenyan, Tanzanian, Coastal, Standard, and domain-use behavior.
- Human listening review can be completed from generated WAV artifacts.
