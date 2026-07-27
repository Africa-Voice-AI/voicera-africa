# Deliverable 2 Technical Report

**Swahili Text-to-Speech: Model Development, Evaluation, and Production Integration into the African Voice AI SDK**

**Author:** Gilbert Kiplangat Korir

**Organization:** United Nations Development Programme (UNDP)

**Deliverable:** Deliverable 2 (revised)

**Date:** July 2026

---

## Executive Summary

Deliverable 2 delivers Swahili text-to-speech for the African Voice AI SDK, from
model training through production serving. The deliverable has progressed through
two model generations:

1. **Sauti TTS V2** (`msingiai/sauti_tts_v2`) — a Chatterbox LoRA adapter, the
   first integration, retained as the SDK-compatible local plugin
   (`swahili_tts_server/`).
2. **Sauti TTS — VoxCPM2 Swahili** (`msingiai/sauti-tts-swahili-voxcpm`) — a
   **full supervised fine-tune of VoxCPM2 trained on the CINECA Leonardo
   supercomputer** (4× A100-64GB), now the production model. It is the
   best-scoring Swahili TTS in our internal bake-off with a plain-Swahili
   character error rate (CER) of **0.007** — a 3× improvement over the
   Chatterbox LoRA (0.022) — with zero-shot voice cloning from ~5 s of
   reference audio and faster-than-real-time generation (RTF ≈ 0.75 warm).

The production system serves the model on Modal A10G GPUs behind the
SDK-compatible Msingi REST interface, adds Swahili text normalization
(numbers, currency, percentages), deterministic voice identity, cloned
female/male reference voices, and powers three conversation channels: the
in-dashboard **Talk to Agent** streaming voice mode, the public
**web-agent HTTP API**, and **Africa's Talking** telephony.

## 1. Deliverable Objectives

- Train and select the strongest available Swahili TTS model.
- Integrate it into the Voice AI SDK behind the Msingi-compatible interface.
- Provide reproducible evaluation with ASR-judge metrics and a model bake-off.
- Serve the model in production with measured latency and streaming behavior.
- Document dialect coverage, limitations, and licensing considerations.

## 2. Model Development

### 2.1 Model selection — internal bake-off

Four Swahili TTS candidates were trained and evaluated on the same 48-sentence
held-out set (plain-Swahili CER under the Swahili-tuned ASR judge; lower is
better):

| Model | Plain-SW CER |
|---|---:|
| **VoxCPM2 full SFT (production)** | **0.007** |
| VoxCPM2 LoRA (300 steps) | 0.012 |
| Chatterbox LoRA e30 (Sauti TTS V2) | 0.022 |
| CosyVoice3 e1 | 0.029 |

The full supervised fine-tune of VoxCPM2 won decisively and was promoted to
production.

### 2.2 Training on CINECA Leonardo

Training was performed on the **CINECA Leonardo supercomputer** (see
[`CINECA_FINETUNING_GUIDE.md`](../CINECA_FINETUNING_GUIDE.md) for the cluster
workflow):

| | |
|---|---|
| Base model | VoxCPM2 |
| Method | Full supervised fine-tune (all parameters) |
| Hardware | 4 × NVIDIA A100-64GB (CINECA Leonardo) |
| Wall time | 12 h 05 m |
| Steps | 20,000 (~6.56 epochs), cosine LR decayed to 0 |
| Optimizer | lr 1e-5, weight decay 0.01, 500 warmup steps, grad-clip 1.0 |
| Batching | batch size 1 × grad-accum 8, max 8,192 batch tokens |
| Audio | 16 kHz input, 48 kHz output |
| Final validation loss | total 0.920 (diffusion 0.860, stop 0.060) |

Training was stable throughout (grad norm ≈ 0.2, no loss spikes, no restarts).

### 2.3 Training data

The pooled corpus `sw_voxcpm_corpus_v1` (~500 hours of Swahili speech) was
assembled from public sources and filtered by an ASR-agreement check against
reference transcripts:

- **WAXAL `swa_tts`** — studio-quality Swahili TTS recordings (Google WaxalNLP);
- **OpenSLR-25 Swahili** — broadcast speech;
- **AfriVoice Swahili** — health and education subsets.

## 3. Evaluation

### 3.1 Methodology

A 48-sentence held-out set, stratified across general text, named entities,
numbers/dates, and code-switching, is synthesized and transcribed by two ASR
judges: zero-shot `openai/whisper-large-v3` and the Swahili-tuned
`Jacaranda-Health/ASR-STT`. **CER under the Swahili judge is the headline
metric** — Swahili's agglutinative morphology inflates WER, and the zero-shot
judge is weak on Swahili. UTMOS was deliberately not used: it is
English-trained and unreliable for Swahili; quality was instead confirmed by a
native Swahili listener.

### 3.2 Results (production model)

| Scope | whisper-large-v3 WER / CER | Jacaranda ASR WER / CER |
|---|---|---|
| **Overall plain Swahili (headline)** | 0.260 / 0.066 | **0.034 / 0.007** |
| Overall (incl. code-switch) | 0.257 / 0.061 | 0.085 / 0.028 |
| General | 0.169 / 0.026 | 0.027 / 0.006 |
| Named entities | 0.259 / 0.040 | 0.044 / 0.008 |
| Numbers and dates | 0.351 / 0.130 | 0.032 / 0.006 |
| Code-switch | 0.251 / 0.047 | 0.235 / 0.090 |

### 3.3 Key engineering finding: reference-only conditioning

VoxCPM2 accepts both `prompt_wav_path`/`prompt_text` and `reference_wav_path`.
Passing the prompt arguments makes the model generate *prompt speech + target
speech* as one sequence and cut the prompt off; the splice leaves an audible
click after the last word of most clips **and corrupts words near the splice**
(observed: `"lina bidhaa za"` → `"inabitaza"`). Measured over the 48-clip set:

| Conditioning | Clips with tail transient | Plain-SW CER |
|---|---:|---:|
| prompt + reference (wrong) | 35 / 48 | 0.009 |
| **reference only (correct)** | **4 / 48** | **0.007** |

Critically, **ASR metrics barely move** — a click in near-silence does not
change a transcript, so WER/CER alone would not have caught this regression.
The production service passes `reference_wav_path` only, enforced in code with
an explanatory comment. Attempted post-hoc fixes (fades, trimming) do not work
because the artefact is generated into the waveform.

## 4. Production Serving

The production model is served on **Modal A10G GPUs**
(`modal_speech_to_speech.py`, class `SautiTTS`) behind the SDK-compatible
Msingi interface:

| Endpoint | Purpose |
|---|---|
| `POST /tts/stream` | NDJSON PCM chunk stream (Msingi/SDK-compatible) |
| `POST /tts` | Full WAV response |
| `GET /health` | Model, device, sample rate, available voices |

Serving design decisions, each validated empirically:

- **Zero-shot voice cloning with curated references.** Named voices map to
  ~5 s reference clips on a Modal volume (`reference_female.wav`,
  `reference_male.wav`); the `speaker` field selects them. References are cut
  to ~5 s at speech boundaries with 15 ms fades — the model card warns that a
  hard-truncated reference tail injects artefacts into every generation, and
  reference length directly costs latency (it is re-encoded per call).
- **Deterministic voice identity.** VoxCPM cloning is stochastic; unseeded,
  consecutive sentences re-roll timbre and sound like different speakers. The
  seed is pinned per generation — verified: identical text yields
  bit-identical audio.
- **Bounded generation.** `max_len=800` (default 4096 allows ~10 minutes of
  audio from one sentence) so a pathological case cannot stall a conversation;
  `retry_badcase=False` for low-latency serving (the ASR-gated retry ladder is
  reserved for offline/batch use).
- **Diffusion steps kept at 10.** An ablation at 4/6/8/10 steps showed lower
  step counts save almost nothing (RTF 0.72 vs 0.79) while introducing
  hallucinations (an inserted word at 4 steps; an 11 s runaway for a 3 s
  sentence at 6 steps).
- **24 kHz delivery.** The model emits 48 kHz; the service downsamples with a
  polyphase anti-aliasing filter to halve payload size on mobile networks.
- **Swahili text normalization** (implemented upstream of synthesis): numbers,
  currency (KSh/TSh/USh), and percentages are expanded to Swahili words
  (e.g., "KSh 1,500" → *shilingi elfu moja mia tano*), closing a gap flagged
  as future work in the previous revision of this report.

### 4.1 Measured serving performance (Modal A10G, production endpoint)

| Metric | Value |
|---|---|
| Model load (cold container) | ~170 s (9.5 GB weights from cache volume) |
| Warm generation, short sentence | 1.5 – 4 s |
| Real-time factor (warm, steady state) | **0.72 – 0.79** (faster than real time) |
| Container warm window | 20 min after last request |

Because generation is faster than real time, once the first sentence is
speaking, subsequent sentences are synthesized ahead of playback — the agent
speaks continuously without gaps.

## 5. SDK and Platform Integration

The model powers three conversation channels, all driven by the same per-agent
configuration (persona, LLM, voice) from the platform dashboard:

1. **Talk to Agent (dashboard).** A hands-free voice mode with browser VAD
   turn-taking and barge-in. The backend streams NDJSON events — ASR
   transcript, LLM token deltas, and per-sentence TTS audio **pipelined** so
   the first phrase (split at the first clause boundary) is speaking while the
   rest of the reply is still generating. Per-turn latency (ASR / LLM /
   time-to-first-audio) is surfaced in the UI.
2. **Web-agent HTTP API** (`/api/v1/web-agent/*`) — the public programmatic
   surface, documented in [`WEB_AGENT_API.md`](../WEB_AGENT_API.md), including
   a `/warmup` endpoint that pre-pays the GPU cold start when a client opens.
3. **Africa's Talking telephony** — a Record/Play conversation loop for real
   East African phone numbers, synthesizing replies through the same service.

The legacy local plugin (`swahili_tts_server/server.py`, Sauti TTS V2) remains
in the repository as the self-hosted option behind the identical interface.

## 6. Dialect Coverage

The model is a Swahili language model, not a dialect-conditioned multi-speaker
model; dialect coverage is validated through the benchmark prompt set and
listening review (see [`DIALECT_COVERAGE_NOTES.md`](DIALECT_COVERAGE_NOTES.md)).

| Variant | Status |
|---|---|
| Standard Swahili | Primary supported register |
| Kenyan / Tanzanian Swahili | Covered through formal and advisory prompts |
| Coastal Swahili | Covered through lexical prompt examples |
| Health / agricultural advisory | Covered through domain prompts; deployed in the Mkulima and clinic agents |
| Code-switching | Functional but the measured weak spot (CER 0.090 vs 0.007 plain) |

## 7. Limitations

- **Code-switching is the weak spot** (CER 0.090 vs ~0.007 for plain Swahili).
  English embedded in Swahili degrades noticeably.
- **Cold starts.** A container that has been idle >20 min pays ~170 s to
  reload weights. Mitigated by warmup-on-open and the warm window; eliminating
  it entirely requires an always-on GPU.
- **Reference dependence.** Timbre comes entirely from the reference clip; a
  poor or artefact-laden reference degrades every generation.
- **Licensing.** The weights derive from VoxCPM2 and the training corpus has
  mixed licences. The model is currently **internal/private**; licence
  compatibility must be confirmed before any external release of weights.
- ASR-judge metrics do not capture all perceptual defects (see §3.3); human
  listening remains part of the acceptance loop.

## 8. Future Work

- Dialect- or speaker-conditioned synthesis when suitable data is available.
- Code-switch-targeted fine-tuning data to close the 0.090 CER gap.
- True incremental synthesis (the current autoregressive pass completes before
  audio is emitted, so sentence-level pipelining — not chunk streaming — is
  the operative latency mechanism; this was measured, not assumed).
- MOS-style human evaluation with Swahili-speaking reviewers at scale.
- Licence clearance workflow for external model release.

## 9. Conclusion

Deliverable 2 has progressed from integrating an adapter-based Swahili TTS to
training, evaluating, and productionizing the strongest Swahili TTS in our
internal bake-off. The CINECA-trained VoxCPM2 full fine-tune reaches 0.007
plain-Swahili CER, generates faster than real time on a single A10G, speaks
with consistent cloned voices, and is live behind the SDK interface across
browser, API, and telephony channels — with its evaluation methodology,
serving parameters, and limitations documented and reproducible.

## References

- Sauti TTS — VoxCPM2 Swahili: `https://huggingface.co/msingiai/sauti-tts-swahili-voxcpm` (private)
- Sauti TTS V2 (Chatterbox LoRA): [https://huggingface.co/msingiai/sauti_tts_v2](https://huggingface.co/msingiai/sauti_tts_v2)
- VoxCPM: [https://github.com/OpenBMB/VoxCPM](https://github.com/OpenBMB/VoxCPM)
- CINECA Leonardo: [https://www.hpc.cineca.it/systems/hardware/leonardo/](https://www.hpc.cineca.it/systems/hardware/leonardo/)
- Google WaxalNLP: [https://huggingface.co/datasets/google/WaxalNLP](https://huggingface.co/datasets/google/WaxalNLP)
- OpenSLR-25 Swahili: [https://openslr.org/25/](https://openslr.org/25/)
- Chatterbox fine-tuning toolkit: [https://github.com/gokhaneraslan/chatterbox-finetuning](https://github.com/gokhaneraslan/chatterbox-finetuning)

## Appendices

- Appendix A: [`CINECA_FINETUNING_GUIDE.md`](../CINECA_FINETUNING_GUIDE.md) — cluster training workflow
- Appendix B: [`DIALECT_COVERAGE_NOTES.md`](DIALECT_COVERAGE_NOTES.md)
- Appendix C: [`EVALUATION_REPORT.md`](EVALUATION_REPORT.md)
- Appendix D: [`benchmark_prompts.csv`](benchmark_prompts.csv)
- Appendix E: [`evaluate_tts.py`](evaluate_tts.py) — endpoint evaluator
- Appendix F: [`modal_sauti_tts_benchmark.py`](../modal_sauti_tts_benchmark.py) — Modal GPU benchmark
- Appendix G: [`WEB_AGENT_API.md`](../WEB_AGENT_API.md) — production conversation API
- Appendix H: [`MODAL_DEPLOYMENT.md`](../MODAL_DEPLOYMENT.md) — serving deployment
