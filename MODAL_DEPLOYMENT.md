# Modal Deployment — Swahili Speech-to-Speech Demo

> **Contingency path.** The primary speech backend is now Monarch's hosted Sauti
> model via the `/msingi` shim — see [MONARCH_SETUP.md](MONARCH_SETUP.md). This
> Modal deployment stays as the fallback, switched to manually if Monarch has
> issues. It's a **split** fallback, not one URL swap — see
> ["ASR now on jackline-mboya/sauti-v2"](#asr-now-on-jackline-mboyasauti-v2-authenticated)
> below for exactly which URL covers which of ASR/TTS and why.

Runs the VoicERA Swahili voice stack on [Modal](https://modal.com) GPUs so a complete
speech-to-speech demo (ASR → LLM → TTS) works from any browser, with the LLM supplied
by an OpenAI-compatible API key. No local GPU or telephony account is required.

## What gets deployed

One Modal app, `voicera-s2s` (defined in [`modal_speech_to_speech.py`](modal_speech_to_speech.py)):

| Component | Hardware | Model | Interface |
|---|---|---|---|
| `SautiASR` | A10G GPU | `msingiai/sauti-asr` | `POST /transcribe` (Msingi-compatible), `GET /health` |
| `SautiTTS` | A10G GPU | `msingiai/sauti-tts-swahili-voxcpm` (VoxCPM2 full SFT, trained on CINECA Leonardo — 4× A100-64GB, ~500h Swahili corpus) | `POST /tts/stream` (NDJSON, Msingi-compatible), `POST /tts` (WAV), `GET /health` |
| `demo` | CPU | — | Browser demo page at `/`, `POST /api/converse`, `GET /api/health` |

The accelerated production TTS path is a second Modal app,
`voicera-nanovllm-voxcpm`, defined in
[`modal_nanovllm_voxcpm.py`](modal_nanovllm_voxcpm.py). It runs Nano-vLLM on an
A10G GPU and exposes `POST /generate` as a raw signed PCM stream. It reuses the
same Hugging Face cache and reference-audio Modal volumes as `SautiTTS`.

The ASR and TTS endpoints use the **same REST contracts** as the local
`swahili_stt_server` / `swahili_tts_server`, so `voice_2_voice_server` (Pipecat +
telephony) can consume them directly — see [Telephony wire-up](#using-the-modal-gpus-from-voice_2_voice_server) below.

GPU containers scale to zero when idle (`scaledown_window=600`), so you only pay for
GPU time while the demo is being used. The first request after idling has a cold-start
delay (model loading) of a few minutes; subsequent turns take a few seconds.

## Prerequisites

```bash
pip install modal
modal setup                    # authenticate once
```

Secrets in the Modal workspace:

- `huggingface-secret` — HF token used to download the models.
- `openai-api-key` — created with a placeholder value. Set your real key with:

  ```bash
  modal secret create --force openai-api-key OPENAI_API_KEY=sk-... LLM_MODEL=gpt-4o-mini
  ```

  Any OpenAI-compatible provider works — e.g. DeepSeek:

  ```bash
  modal secret create --force openai-api-key \
    OPENAI_API_KEY=sk-... OPENAI_BASE_URL=https://api.deepseek.com LLM_MODEL=deepseek-chat
  ```

  Until a real key is set, the demo runs in **echo mode**: it still does full
  speech-to-speech (ASR → TTS) but the "reply" simply repeats what you said.

## Deploy

```bash
modal deploy modal_speech_to_speech.py
```

Deploy the accelerated Nano-vLLM endpoint independently:

```bash
modal deploy modal_nanovllm_voxcpm.py
```

Its URL follows this shape:

```text
https://YOUR_WORKSPACE--voicera-nanovllm-voxcpm-web.modal.run
```

Set that URL as `NANOVLLM_VOXCPM_URL` on both Render services:
`voicera-backend` (browser streaming) and `voicera-voice-server` (phone calls).
The Hello Tractor seed script selects it with `--tts-provider nanovllm`.

The service defaults to `openbmb/VoxCPM2`, a public safetensors checkpoint with
Swahili support. To use the existing Msingi fine-tune after confirming it has
safetensors weights, deploy with:

```bash
NANOVLLM_MODEL_ID=msingiai/sauti-tts-swahili-voxcpm modal deploy modal_nanovllm_voxcpm.py
```

The first deploy builds the images and can take 10–20 minutes; subsequent deploys reuse
the cache. The TTS weights (~9.5 GB) download once into the `hf-hub-cache` volume, then
each cold container loads them in ~170 s — the TTS service therefore stays warm for 20
minutes after the last request.

Deployed URLs (workspace `korir`, currently live, no credentials required):

- Demo page: `https://korir--voicera-s2s-demo.modal.run`
- ASR: `https://korir--voicera-s2s-sautiasr-web.modal.run`
- TTS: `https://korir--voicera-s2s-sautitts-web.modal.run`

### ASR now on `jackline-mboya`/`sauti-v2` (authenticated)

A second deployment, workspace `jackline-mboya`, app `sauti-v2` (see
`MODAL_SAUTI_V2.md` on the `modal` branch for the full spec) — `msingiai/sauti-asr-v2.2`,
bearer-authenticated, confirmed live and healthy 2026-08-31:

```
GET https://jackline-mboya--sauti-v2-sautiasr-web.modal.run/health
-> {"status":"healthy","model":"msingiai/sauti-asr-v2.2","device":"cuda:0","provider":"Msingi AI (Modal)"}
```

`render.yaml`'s `MSINGI_STT_URL` now points here for both `voicera-backend`
and `voicera-voice-server`, with `MSINGI_SPEECH_API_KEY` sending the required
`Authorization: Bearer` header (both services already implement this; the old
`korir` endpoints below need no credentials at all, so it's a no-op there).

**TTS deliberately stays on `korir`/`voicera-s2s`, not `jackline-mboya`/`sauti-v2`.**
The new deployment's TTS is non-streaming by design — no `/tts/stream` route
exists. That route is exactly what `_iter_tts_pcm()` in `web_agent.py` calls
for the main `/stream` chat endpoint's spoken replies (the highest-traffic
voice path), and it's the *only* method `voice_2_voice_server`'s
`MsingiRESTTTSService` (`services/msingi/tts.py`) knows at all. Swapping TTS
over would 404 every spoken reply on both services. Move it only once either
a `/tts/stream` route is added on the `jackline-mboya` side, or the pipelined-TTS
code paths are changed to work against a non-streaming backend (buffering the
full WAV instead of streaming sentence-by-sentence — a real latency
trade-off, not just a URL change).

## Smoke test

TTS → ASR roundtrip inside Modal (synthesizes Swahili, then transcribes it back):

```bash
modal run modal_speech_to_speech.py::run_smoke
```

## Voice cloning reference (optional)

VoxCPM is zero-shot voice cloning and **requires** a reference clip — timbre comes
entirely from it, so it is the main quality lever. Use ~5 s of clean, single-speaker
Swahili speech, and vet it for artefacts (a truncated tail can inject artefacts into
every output). Upload a
short (5–15 s) clean reference recording:

```bash
modal volume put sauti-demo-assets reference.wav reference.wav
```

The TTS containers pick it up at `/assets/reference.wav` on next cold start
(`modal app stop voicera-s2s` forces one, next request restarts).

## Sauti Live page in the Next.js frontend

The dashboard frontend ships an in-app version of the demo at **`/demo`** ("Sauti
Live") — animated mic orb with a live audio visualizer, bilingual UI, conversation
transcript, and per-stage GPU latency chips (ASR / LLM / TTS). It is public (no
login) and linked from the sign-in page.

The browser talks to `app/api/sauti/route.ts`, a Next.js proxy to the Modal demo
service — no CORS setup and no backend required. Point it elsewhere with
`SAUTI_DEMO_URL` in `voicera_frontend/.env.local` (defaults to the deployed
`https://korir--voicera-s2s-demo.modal.run`).

```bash
cd voicera_frontend && npm run dev   # then open http://localhost:3000/demo
```

## Using the Modal GPUs from voice_2_voice_server

For phone calls (Vobiz/Jambonz), keep running `voice_2_voice_server` wherever your
telephony terminates and point it at the Modal endpoints in its `.env`:

```bash
MSINGI_STT_URL=https://korir--voicera-s2s-sautiasr-web.modal.run
MSINGI_TTS_URL=https://korir--voicera-s2s-sautitts-web.modal.run
```

No other changes are needed — the interfaces match the local Msingi servers.

## Costs

- A10G GPU: ~$1.10/hr **only while containers are running**; they stop after 10
  minutes idle.
- Two GPU containers may run concurrently (one ASR, one TTS) during active use.
- For a scheduled demo, pre-warm by opening the demo page and sending one turn a few
  minutes beforehand.
