# Deliverable 2 Technical Report

**Swahili Text-to-Speech Integration into the African Voice AI SDK**

**Author:** Gilbert Kiplangat Korir

**Organization:** United Nations Development Programme (UNDP)

**Deliverable:** Deliverable 2

**Date:** June 2026

---

## Executive Summary

Deliverable 2 focuses on integrating a Swahili text-to-speech (TTS) plugin into the African Voice AI SDK. The implemented plugin uses MsingiAI `msingiai/sauti_tts_v2`, a Swahili Chatterbox LoRA adapter trained on Google WaxalNLP `swa_tts`, and exposes it through the SDK-compatible Msingi `/tts/stream` interface using the model identifier `sauti_tts_v2`.

The implementation provides a deployable FastAPI TTS server, SDK service wiring, frontend model configuration, Docker support, Modal benchmark tooling, benchmark prompts, an automated latency/audio artifact evaluator, and dialect coverage notes. The system is designed for Swahili synthesis in voice assistant, health advisory, agricultural advisory, and public service use cases.

## 1. Deliverable Objectives

- Build and integrate a Swahili TTS plugin into the Voice AI SDK.
- Use the MsingiAI `msingiai/sauti_tts_v2` model.
- Provide an SDK-compatible streaming REST interface.
- Support local, Docker, and Modal GPU benchmarking.
- Document dialect coverage across Kenyan, Tanzanian, Coastal, and Standard Swahili variants.
- Provide an evaluation workflow for latency, real-time factor, generated samples, and human listening review.

## 2. System Architecture

```mermaid
flowchart TD
    A["Assistant Text Response"] --> B["Voice AI SDK"]
    B --> C["Msingi TTS Service Adapter"]
    C --> D["Swahili TTS Plugin /tts/stream"]
    D --> E["Chatterbox Base Model"]
    E --> F["msingiai/sauti_tts_v2 LoRA Adapter"]
    F --> G["24 kHz PCM Audio Chunks"]
    G --> H["Voice Pipeline Audio Output"]
```

The plugin follows the same integration pattern used by other SDK TTS providers. The SDK sends assistant text to the Msingi provider adapter, the adapter calls the local or Modal-hosted Swahili TTS REST service, and the service streams PCM audio chunks back into the voice pipeline.

## 3. Implementation

The Swahili TTS plugin is implemented in `swahili_tts_server/server.py` using FastAPI, PyTorch, Hugging Face Hub, PEFT, and the Chatterbox fine-tuning toolkit. The plugin:

- loads the Chatterbox base model;
- downloads or reads the `msingiai/sauti_tts_v2/new_lang_adapter` LoRA adapter;
- injects the adapter into the Chatterbox T3 model;
- requires a short reference audio prompt for speaker conditioning;
- generates 24 kHz waveform audio;
- converts the waveform to 16-bit PCM;
- streams base64-encoded audio chunks as newline-delimited JSON.

The plugin exposes:

| Endpoint | Purpose |
|---|---|
| `GET /health` | Reports model load status, device, base model, adapter model, and sample rate |
| `POST /tts/stream` | Accepts Swahili text and streams base64-encoded PCM audio chunks |

## 4. SDK Integration

The SDK accepts the Swahili TTS model identifier `sauti_tts_v2` under the `Msingi` provider:

```json
{
  "provider": "Msingi",
  "model": "sauti_tts_v2",
  "language": "Swahili",
  "speaker": "default"
}
```

The Msingi TTS adapter reads `MSINGI_TTS_URL`, falls back to the legacy `INDIC_TTS_SERVER_URL`, sends compatible request payloads, and yields `TTSAudioRawFrame` objects to the Pipecat pipeline. Legacy model identifiers remain accepted for backward compatibility.

## 5. Dialect Coverage

Sauti TTS V2 is a Swahili language adapter, not a dialect-conditioned multi-speaker model. Dialect coverage is therefore validated through benchmark prompt coverage and human listening review rather than automatic dialect controls.

| Variant | Status |
|---|---|
| Standard Swahili | Primary supported register |
| Kenyan Swahili | Covered through formal and advisory prompts |
| Tanzanian Swahili | Covered through formal and advisory prompts |
| Coastal Swahili | Covered through lexical prompt examples |
| Health and agricultural advisory | Covered through domain prompts |
| Code-switching | Supported but requires listening review |

## 6. Evaluation Methodology

The evaluation workflow uses:

- `swahili_tts_server/evaluate_tts.py` for endpoint benchmarking;
- `modal_sauti_tts_benchmark.py` for Modal GPU benchmarking;
- `swahili_tts_server/benchmark_prompts.csv` for dialect and domain prompt coverage.

The automated evaluator measures first chunk latency, total latency, audio duration, real-time factor, and chunk count. It also writes generated WAV samples for listening review.

## 7. Established Benchmark Baseline

The upstream MsingiAI model card reports evaluation on 48 held-out Swahili sentences covering general text, code-switching, named entities, and numbers/dates.

| Scope | Whisper large-v3 WER | Whisper large-v3 CER | Jacaranda ASR WER | Jacaranda ASR CER | UTMOS |
|---|---:|---:|---:|---:|---:|
| Overall | 38.8% | 8.8% | 13.9% | 3.8% | 3.887 |
| Plain Swahili | 38.4% | 8.6% | 9.2% | 2.2% | 3.871 |
| Code Switch | 40.0% | 9.4% | 27.9% | 8.4% | 3.934 |
| General | 32.0% | 6.9% | 14.8% | 3.6% | 3.872 |
| Named Entities | 42.1% | 9.4% | 2.7% | 0.5% | 3.897 |
| Numbers and Dates | 41.1% | 9.5% | 10.0% | 2.6% | 3.844 |

The local and Modal benchmarks complement this baseline by measuring SDK deployment behavior: latency, streaming behavior, RTF, and generated audio artifacts.

## 8. Deliverable Outcomes

- Swahili TTS REST plugin using `msingiai/sauti_tts_v2`.
- SDK-compatible `/tts/stream` interface.
- Msingi TTS adapter support for `sauti_tts_v2`.
- Frontend model selection for `Msingi` + `Swahili` + `sauti_tts_v2`.
- Docker deployment using the Chatterbox fine-tuning toolkit.
- Modal benchmark runner.
- Benchmark prompt set.
- Automated TTS latency and sample generation evaluator.
- Evaluation report.
- Dialect coverage notes.

## 9. Current Modal Validation

The Deliverable 2 Modal benchmark was run on June 29, 2026 under the `msingi-ai` Modal profile:

- Modal run: `https://modal.com/apps/msingi-ai/main/ap-ETwZKbBN1XRdhRocWy6kMc`
- GPU: A10G
- Samples: 12
- Mean latency: 7.401 seconds
- Mean RTF: 1.905
- Post-warm mean latency: 5.557 seconds
- Post-warm mean RTF: 1.517
- Generated artifacts: `output/modal_sauti_tts_benchmark/`

The first sample includes model warm-up and one-time VAD cache setup. Post-warm values better represent steady-state behavior.

## 10. Limitations

- The model requires a reference audio prompt for speaker conditioning.
- The model is not explicitly dialect-conditioned.
- Human listening review is required to judge naturalness and dialect fit.
- Text normalization should be added upstream for numbers, acronyms, abbreviations, and mixed English phrases.
- The Modal benchmark measures deployment performance and sample generation; it does not replace MOS-style human evaluation.

## 11. Future Work

- Add a text normalization layer for Swahili numbers, dates, acronyms, and abbreviations.
- Add MOS-style human evaluation forms and reviewer aggregation scripts.
- Add dialect-conditioned or multi-speaker Swahili TTS models when suitable data is available.
- Explore quantized inference for edge and Android deployment.
- Add a merged adapter artifact to simplify production deployment without PEFT.

## 12. Conclusion

Deliverable 2 now has a Sauti TTS V2-based Swahili TTS plugin integrated into the Voice AI SDK through the Msingi provider path. The implementation uses the correct MsingiAI Chatterbox LoRA adapter, provides deployment and benchmark tooling, and documents both the upstream established benchmark baseline and the SDK-level evaluation workflow.

## References

- MsingiAI Sauti TTS V2: [https://huggingface.co/msingiai/sauti_tts_v2](https://huggingface.co/msingiai/sauti_tts_v2)
- Chatterbox fine-tuning toolkit: [https://github.com/gokhaneraslan/chatterbox-finetuning](https://github.com/gokhaneraslan/chatterbox-finetuning)
- Google WaxalNLP dataset: [https://huggingface.co/datasets/google/WaxalNLP](https://huggingface.co/datasets/google/WaxalNLP)
- Voice AI SDK repository

## Appendices

- Appendix A: `README.md`
- Appendix B: `DIALECT_COVERAGE_NOTES.md`
- Appendix C: `EVALUATION_REPORT.md`
- Appendix D: `benchmark_prompts.csv`
- Appendix E: `evaluate_tts.py`
- Appendix F: `modal_sauti_tts_benchmark.py`
