# Deliverable 1 Technical Report

**Swahili Automatic Speech Recognition Integration into the African Voice AI SDK**

**Author:** Gilbert Kiplangat Korir  
**Organization:** United Nations Development Programme (UNDP)  
**Programme:** Voice AI Pathways in Africa  
**Deliverable:** Deliverable 1 - Swahili ASR plugin integrated into the Voice AI SDK, with evaluation results and documentation  
**Date:** June 2026 (revised July 2026 — production deployment update)

---

## Executive Summary

Deliverable 1 required the integration of a Swahili Automatic Speech Recognition (ASR) plugin into the African Voice AI SDK, including standardized SDK interfaces, benchmark evaluation, and technical documentation for future model development. This work has been completed.

The resulting Swahili ASR plugin is implemented as a FastAPI REST service in `swahili_stt_server`. It uses the `msingiai/sauti-asr` model, exposes the SDK-compatible `/transcribe` interface, supports health checks, accepts 16 kHz PCM audio through base64 payloads, and returns Swahili text transcriptions in JSON format. The plugin is integrated into the Voice AI SDK through the existing Msingi STT service path, allowing SDK users to configure `Msingi` + `Swahili` + `sauti-asr` without changing downstream application code.

The system was validated using a reproducible Modal GPU benchmark against held-out Swahili ASR data. The benchmark covered 2,478 labelled clips from FLEURS-derived and OpenSLR/ALFFA-derived test data, representing 3.771 hours of speech. The full benchmark produced a Word Error Rate (WER) of 15.65%, Character Error Rate (CER) of 4.88%, mean per-clip latency of 0.232 seconds, and mean real-time factor (RTF) of 0.054 on an A10G GPU.

This deliverable satisfies the required scope: a Swahili ASR plugin has been implemented, integrated into the SDK, evaluated against established benchmark datasets, and documented with reproducible data preparation, fine-tuning, deployment, and evaluation workflows.

---

## Deliverable Mapping

The following table maps the Deliverable 1 requirements to the implementation and evidence provided in this report.

| Deliverable requirement | Evidence |
|---|---|
| Swahili ASR plugin integrated into the SDK | Section 5 |
| SDK-compatible REST interface | Section 5.2 |
| Benchmark evaluation against established benchmarks | Sections 7 and 8 |
| Technical documentation for data preparation and fine-tuning | Section 6 and Appendix A |
| Deployment workflow | Sections 5.5 and 7.3 |
| Support for future model updates | Sections 6 and 12 |

## Work Completed

| Activity | Status |
|---|---|
| Plugin development | Completed |
| SDK integration | Completed |
| REST API implementation | Completed |
| Docker deployment path | Completed |
| Modal GPU benchmark workflow | Completed |
| Benchmark evaluation | Completed |
| Data preparation and fine-tuning documentation | Completed |
| Deliverable technical report | Completed |

---

## 1. Introduction

Speech interfaces are important for expanding access to digital services in African contexts where users may prefer spoken interaction, have limited literacy, use mobile-first devices, or operate in low-connectivity settings. For Swahili-speaking communities, reliable ASR is a core building block for voice-based health, agriculture, public-service, and education applications.

The objective of Deliverable 1 was to provide a production-ready Swahili ASR component for the African Voice AI SDK. The work focused on practical engineering integration rather than a standalone research prototype. The resulting plugin can be run locally, containerized with Docker, or benchmarked and deployed through GPU-backed infrastructure such as Modal.

This report ties together the engineering work completed for Deliverable 1. Detailed evidence is provided in the accompanying ASR evaluation report and the data preparation and fine-tuning guide.

---

## 2. Scope

This report covers the engineering implementation, SDK integration, benchmarking, deployment workflow, and technical documentation completed under Deliverable 1.

The following are outside the completed Deliverable 1 scope and are identified as future work where relevant:

- Large-scale retraining beyond the current `msingiai/sauti-asr` baseline.
- Partner-domain evaluation on health and agriculture advisory data not yet labelled.
- Production streaming ASR.
- Additional African-language ASR plugins.
- Final CINECA Leonardo benchmark execution once GPU access is available.

---

## 3. Deliverable Objectives

The Deliverable 1 objectives were:

- Integrate a Swahili ASR plugin into the African Voice AI SDK.
- Preserve a standardized SDK-compatible plugin interface.
- Use the `msingiai/sauti-asr` Swahili ASR model as the default backend model.
- Support deployment through local Python, Docker, and Modal GPU workflows.
- Evaluate transcription quality against established Swahili ASR benchmarks.
- Measure inference performance using latency and real-time factor.
- Produce reproducible technical documentation for future data preparation, fine-tuning, evaluation, and model replacement.

---

## 4. System Architecture

The ASR plugin fits into the Voice AI SDK as the Swahili implementation of the Msingi-compatible STT interface.

```mermaid
flowchart TD
    A["User audio input"] --> B["Voice AI SDK / Pipecat voice pipeline"]
    B --> C["Msingi STT service adapter"]
    C --> D["Swahili ASR plugin<br/>FastAPI /transcribe"]
    D --> E["msingiai/sauti-asr<br/>Swahili ASR model"]
    E --> F["Swahili transcription"]
    F --> B
```

The SDK continues to interact with an STT provider through the existing service factory and standardized JSON payloads. The Swahili ASR plugin is responsible for model loading, audio decoding, inference, and returning the transcription result.

The same plugin contract supports:

- Local REST inference on port `8001`.
- Docker-based service deployment.
- Modal GPU evaluation or deployment.
- Future model replacement without changing the `/transcribe` API.

---

## 5. Implementation

### 5.1 Plugin Implementation

The Swahili ASR plugin is implemented in:

- `swahili_stt_server/server.py`
- `swahili_stt_server/requirements.txt`
- `swahili_stt_server/Dockerfile`

The server uses FastAPI and exposes:

| Endpoint | Purpose |
|---|---|
| `GET /health` | Reports plugin status, model ID, provider, and active device |
| `POST /transcribe` | Accepts base64-encoded 16 kHz PCM audio and returns text |

The default model is:

```bash
msingiai/sauti-asr
```

The model is loaded using the Hugging Face speech sequence-to-sequence stack. GPU is used when available, with CPU fallback for development environments.

**Model description** (per the current model card, last updated May 2026): `msingiai/sauti-asr` is a fine-tune of **`microsoft/paza-whisper-large-v3-turbo`** (`WhisperForConditionalGeneration`) produced by the Sauti ASR *Track A* pipeline in the `Msingi-AI/sauti-asr` repository, released under the `current-preview` profile. The tracked training mix:

| Dataset | License |
|---|---|
| Mozilla Common Voice (Swahili) | CC0 |
| Google FLEURS | CC-BY-4.0 |
| ALFFA Swahili news (OpenSLR-25) | MIT |
| KeyStats Swahili ASR data | Apache-2.0 |

Known model limitations from the card: weaker on code-switched Swahili/English, difficulty with named entities/abbreviations/numbers, and long-form audio should be chunked (the plugin uses `chunk_length_s=25`).

### 5.2 Standardized SDK Interface

The plugin preserves the SDK-compatible `/transcribe` request and response shape:

```json
{
  "audio_b64": "<base64_encoded_16kHz_int16_pcm_audio>",
  "language_id": "sw"
}
```

Response:

```json
{
  "text": "Habari yako, karibu kwenye mfumo wetu."
}
```

This interface allows the SDK voice pipeline to treat Swahili ASR like any other speech-to-text provider.

### 5.3 SDK Integration

The SDK integration was completed through:

- `voice_2_voice_server/services/msingi/stt.py`
- `voice_2_voice_server/api/services.py`
- `voice_2_voice_server/config/stt_mappings.py`
- `voicera_frontend/stt.json`

The SDK can now select:

```json
{
  "name": "Msingi",
  "language": "Swahili",
  "model": "sauti-asr"
}
```

The voice server reads the STT endpoint from:

```bash
MSINGI_STT_URL=http://localhost:8001
```

The legacy `INDIC_STT_SERVER_URL` remains supported as a fallback to avoid breaking older deployments.

### 5.4 Concurrency Handling

The model inference path is synchronous because PyTorch model generation is compute-bound. The FastAPI route runs inference through an executor so that the HTTP event loop is not blocked by model execution. This keeps the service compatible with concurrent request handling in the SDK voice pipeline.

### 5.5 Deployment Options

The plugin supports three deployment modes:

| Mode | Use case |
|---|---|
| Local Python | Development and debugging |
| Docker / Compose | Reproducible service deployment |
| Modal GPU | Benchmarking and GPU-backed inference without local Docker overhead |

Docker Compose now defaults the STT service to the Swahili ASR plugin and the `msingiai/sauti-asr` model.

### 5.6 Production Deployment Update (July 2026)

Since the original June 2026 submission, the same model has been promoted from a benchmarked plugin to a **live production service**:

- **Serving:** `SautiASR` class in `modal_speech_to_speech.py`, deployed on Modal A10G GPUs behind the identical Msingi `/transcribe` contract, with weights cached on a Modal volume and a 10-minute warm window.
- **Consumers:** three conversation channels use it in production — the dashboard **Talk to Agent** voice mode (browser VAD turn-taking; utterances are decoded server-side with ffmpeg from any browser container format), the public **web-agent HTTP API** (streaming NDJSON turns; see `WEB_AGENT_API.md`), and **Africa's Talking** telephony (call recordings decoded and transcribed per turn).
- **Measured live behavior:** on warm containers, a ~5-second Swahili utterance transcribes in **0.7–0.9 s** end-to-end over HTTPS (consistent with the benchmark RTF of 0.054 plus network overhead). Observed production transcripts have been word-perfect on conversational Swahili, e.g. *"ningependa kuweka miadi kuonana na daktari kesho asubuhi"* and *"ni wakati gani mzuri wa kupanda maharagwe"*, both transcribed exactly.
- **Turn-taking:** end-of-utterance detection runs client-side (voice-activity detection in the browser), so the REST utterance-level design has proven sufficient for natural conversation; token-level streaming ASR remains future work for sub-utterance latency.

---

## 6. Data Preparation and Fine-Tuning

The data preparation and fine-tuning workflow is documented separately in:

```text
swahili_stt_server/DATA_PREP_AND_FINETUNING.md
```

The current benchmark and training workflow uses data stored in the `msingi-ai` Modal workspace:

| Volume | Path | Purpose |
|---|---|---|
| `sauti-asr-data` | `/swahili_asr/train_metadata.csv` | Training manifest |
| `sauti-asr-data` | `/swahili_asr/validation_metadata.csv` | Validation manifest |
| `sauti-asr-data` | `/swahili_asr/test_metadata.csv` | Held-out benchmark manifest |
| `sauti-asr-data` | `/swahili_asr/wavs/` | Audio clips |
| `sauti-inference-models` | `/asr/msingiai-sauti-asr` | Staged inference model |

The guide defines:

- Dataset manifest format.
- Audio conversion requirements.
- Transcript normalization rules.
- Fine-tuning strategy.
- CINECA Leonardo training workflow.
- Modal training workflow.
- Evaluation requirements before model promotion.
- SDK integration steps for replacing or upgrading the model.

The implementation preserves model versioning through the model ID. Candidate fine-tuned models can be tested by passing a different `--model` argument to the plugin while keeping the SDK-facing API unchanged.

---

## 7. Evaluation Methodology

The ASR evaluation methodology is documented in:

```text
swahili_stt_server/EVALUATION_REPORT.md
```

### 7.1 Benchmark Data

The current benchmark uses a held-out test manifest located at:

```text
sauti-asr-data:/swahili_asr/test_metadata.csv
```

It contains 2,478 labelled Swahili clips across two established benchmark sources:

| Benchmark source | Samples | Audio hours |
|---|---:|---:|
| FLEURS-derived Swahili clips | 487 | 1.928 |
| OpenSLR/ALFFA-derived Swahili clips | 1,991 | 1.843 |
| Total | 2,478 | 3.771 |

FLEURS is a multilingual speech benchmark covering 102 languages and supporting ASR evaluation. OpenSLR SLR25 / ALFFA is an established African-language speech resource containing Swahili speech and transcripts.

Mozilla Common Voice Swahili is also identified as a recommended benchmark for future evaluation once an official test split is staged in Modal. It was not included in the current full benchmark because the available Modal volume contained Common Voice validated data rather than a clean official benchmark split.

### 7.2 Metrics

The benchmark reports:

| Metric | Meaning |
|---|---|
| WER | Word Error Rate, the primary ASR accuracy metric |
| CER | Character Error Rate, useful for spelling and morphology robustness |
| Latency | Wall-clock inference time per clip |
| RTF | Real-time factor, calculated as inference time divided by audio duration |

Metrics were computed using `jiwer`.

### 7.3 Execution Environment

The intended longer-term high-performance computing environment is CINECA Leonardo. During this implementation period, CINECA GPU execution was not used for the final benchmark run. Instead, benchmarking was performed using MsingiAI's Modal GPU infrastructure while preserving the same model, data, and evaluation logic.

The benchmark used:

- Modal profile: `msingi-ai`
- GPU: A10G
- Model path: `sauti-inference-models:/asr/msingiai-sauti-asr`
- Data path: `sauti-asr-data:/swahili_asr/test_metadata.csv`
- Benchmark runner: `modal_sauti_asr_benchmark.py`
- Modal run: `https://modal.com/apps/msingi-ai/main/ap-JtWSXVpkvjrShNcGmZZGvG`

---

## 8. Experimental Results

### 8.1 Overall Results

| Metric | Result |
|---|---:|
| Samples | 2,478 |
| Audio duration | 3.771 hours |
| WER | 15.65% |
| CER | 4.88% |
| Mean latency | 0.232 seconds per clip |
| Mean RTF | 0.054 |

The RTF of 0.054 means inference ran substantially faster than real time on the Modal A10G benchmark environment. This is suitable for real-time or near-real-time voice application workflows, subject to networking and end-to-end pipeline overhead.

### 8.2 Source-Level Results

| Source | Samples | Audio hours | WER | CER | Mean latency | Mean RTF |
|---|---:|---:|---:|---:|---:|---:|
| FLEURS | 487 | 1.928 | 13.39% | 3.77% | 0.370s | 0.026 |
| OpenSLR | 1,991 | 1.843 | 16.96% | 5.52% | 0.198s | 0.061 |

The FLEURS subset performed better than the OpenSLR subset, which is expected because the datasets differ in recording conditions, speech style, and transcript characteristics. The OpenSLR result remains useful because it provides an established African-language ASR benchmark source with more varied speech conditions.

### 8.3 Comparison with Upstream Model Card

The `msingiai/sauti-asr` model card reports an upstream snapshot of 13.72% WER and 3.88% CER on 500 held-out Kenyan Swahili samples. The current benchmark is broader, covering 2,478 clips from FLEURS-derived and OpenSLR-derived sources. The full benchmark result of 15.65% WER and 4.88% CER is consistent with the expected effect of evaluating across a broader and more varied held-out split.

---

## 9. Discussion

### Strengths

- The Swahili ASR plugin is integrated through the existing SDK provider architecture.
- The standardized `/transcribe` interface is preserved.
- The model can be changed without changing SDK-facing API contracts.
- Modal benchmarking avoids local Docker/GPU overhead while remaining reproducible.
- The benchmark covers two established public ASR sources: FLEURS and OpenSLR/ALFFA.
- Inference speed is strong on GPU, with mean RTF of 0.054.
- The project includes reproducible evaluation, data preparation, and fine-tuning documentation.

### Limitations

- The current benchmark is limited to the labelled held-out datasets available in the Modal volume.
- Common Voice Swahili was not included in the final benchmark because a clean official test split was not staged for this run.
- Domain-specific health and agriculture advisory clips remain future acceptance benchmarks once labelled partner data is available.
- CINECA Leonardo benchmarking was not executed during this implementation window; Modal was used as the GPU execution environment.
- The current implementation is REST-based and utterance-level; streaming token-level ASR is future work.

---

## 10. Deliverable Outcomes

The following outputs were produced for Deliverable 1:

- Swahili ASR plugin using `msingiai/sauti-asr`.
- FastAPI REST inference server.
- SDK-compatible `/transcribe` interface.
- `/health` endpoint for deployment readiness checks.
- SDK integration through the Msingi STT provider path.
- Frontend model selection entry for `Msingi` + `Swahili` + `sauti-asr`.
- Dockerfile and Docker Compose integration.
- Modal GPU benchmark runner.
- Full held-out benchmark results on 2,478 clips.
- Evaluation report.
- Data preparation and fine-tuning guide.
- Plugin README and deployment documentation.
- Draft PR containing the implementation and documentation.

---

## 11. Project Resources

The following resources support inspection, deployment, and reproducibility of the Deliverable 1 implementation:

| Resource | Location |
|---|---|
| Voice AI SDK repository | `Africa-Voice-AI/voicera-africa` |
| Pull request | `https://github.com/Africa-Voice-AI/voicera-africa/pull/1` |
| Default ASR model | `https://huggingface.co/msingiai/sauti-asr` |
| Plugin implementation | `swahili_stt_server/server.py` |
| Benchmark runner | `modal_sauti_asr_benchmark.py` |
| Evaluation report | `swahili_stt_server/EVALUATION_REPORT.md` |
| Data preparation and fine-tuning guide | `swahili_stt_server/DATA_PREP_AND_FINETUNING.md` |
| Generated benchmark artifacts | `output/modal_sauti_asr_full/` |

---

## 12. Future Work

Recommended next steps:

- Add an official Common Voice Swahili test split to the Modal benchmark workflow.
- Add labelled health advisory and agricultural advisory benchmark clips.
- Re-run benchmarks on CINECA Leonardo when GPU allocation is available.
- Add streaming ASR support for lower-latency turn-taking.
- Evaluate quantized inference for edge or lower-cost deployment.
- Extend the plugin pattern to additional African languages.
- Add CI checks for ASR API contract validation.
- Add automated benchmark artifact publishing for release candidates.

---

## 13. Conclusion

Deliverable 1 has been successfully implemented and validated. The Swahili ASR plugin is integrated into the African Voice AI SDK through a standardized Msingi-compatible interface, uses the `msingiai/sauti-asr` model, supports multiple deployment modes, and has been evaluated using reproducible benchmarks on established Swahili ASR data sources.

The benchmark results demonstrate practical transcription quality and fast GPU inference performance. The accompanying data preparation, fine-tuning, evaluation, and deployment documentation provides the technical foundation for future model improvements and additional African-language ASR contributions.

---

## Acknowledgements

This work was completed as part of the UNDP Voice AI Pathways in Africa initiative. The author acknowledges the project team and the use of MsingiAI's Modal GPU infrastructure for benchmarking when CINECA GPU execution was unavailable during the implementation period.

---

## References

- African Voice AI SDK repository: `Africa-Voice-AI/voicera-africa`
- MsingiAI Sauti ASR model: [https://huggingface.co/msingiai/sauti-asr](https://huggingface.co/msingiai/sauti-asr)
- Whisper paper, "Robust Speech Recognition via Large-Scale Weak Supervision": [https://arxiv.org/abs/2212.04356](https://arxiv.org/abs/2212.04356)
- FLEURS benchmark paper: [https://arxiv.org/abs/2205.12446](https://arxiv.org/abs/2205.12446)
- FLEURS dataset card: [https://huggingface.co/datasets/google/fleurs](https://huggingface.co/datasets/google/fleurs)
- OpenSLR SLR25 / ALFFA: [https://openslr.org/25/](https://openslr.org/25/)
- Common Voice paper: [https://aclanthology.org/2020.lrec-1.520/](https://aclanthology.org/2020.lrec-1.520/)
- JiWER documentation: [https://jitsi.github.io/jiwer/](https://jitsi.github.io/jiwer/)
- Modal documentation: [https://modal.com/docs/guide](https://modal.com/docs/guide)

---

## Appendices

### Appendix A: Data Preparation and Fine-Tuning Guide

See `swahili_stt_server/DATA_PREP_AND_FINETUNING.md`.

### Appendix B: Evaluation Report

See `swahili_stt_server/EVALUATION_REPORT.md`.

### Appendix C: Benchmark Artifacts

Generated locally under:

```text
output/modal_sauti_asr_full/sauti_asr_modal_benchmark.md
output/modal_sauti_asr_full/sauti_asr_modal_benchmark.json
output/modal_sauti_asr_full/sauti_asr_modal_benchmark_details.csv
```

The `output/` directory is intentionally gitignored because it contains generated artifacts.

### Appendix D: Repository Structure

Key files for Deliverable 1:

```text
swahili_stt_server/
  server.py
  requirements.txt
  Dockerfile
  README.md
  EVALUATION_REPORT.md
  DATA_PREP_AND_FINETUNING.md
  DELIVERABLE_1_TECHNICAL_REPORT.md
  evaluate_asr.py

modal_sauti_asr_benchmark.py
voice_2_voice_server/services/msingi/stt.py
voice_2_voice_server/api/services.py
voicera_frontend/stt.json
docker-compose.voice.yml
```
