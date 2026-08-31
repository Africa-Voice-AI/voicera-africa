# Monarch speech backend (hosted Sauti)

Primary speech backend for VoicERA: Msingi's Sauti ASR/TTS model hosted on
**Monarch** (Africa Compute Fund). The Modal GPU deployment
([MODAL_DEPLOYMENT.md](MODAL_DEPLOYMENT.md)) is kept as a contingency.

## How it works

Every speech consumer in the repo — the web-agent browser channel and the
telephony voice server — talks to one internal contract behind `MSINGI_STT_URL`
/ `MSINGI_TTS_URL` (`POST /transcribe`, `POST /tts`, `POST /tts/stream`,
`GET /health`).

The backend now ships a shim router at **`/msingi/*`**
([voicera_backend/app/routers/monarch_shim.py](voicera_backend/app/routers/monarch_shim.py))
that serves that exact contract and translates each call to Monarch's API
(`model=sauti`), adding the `Authorization: Bearer` header server-side.

```
web-agent / voice-server  ──►  https://<backend>/msingi/*  ──►  app.africacomputefund.com/v1/voice/*
     (unchanged)                (shim, holds MONARCH_API_KEY)        (Bearer auth, multipart)
```

Nothing in `web_agent.py` or `voice_2_voice_server/` changes. Rollback is
pointing the two URLs back at Modal.

## Configure

On **voicera-backend**:

| Env var | Value |
|---|---|
| `MONARCH_API_KEY` | your Monarch API key (prepaid balance) |
| `MSINGI_STT_URL` | `https://<voicera-backend-host>/msingi` |
| `MSINGI_TTS_URL` | `https://<voicera-backend-host>/msingi` |

On **voicera-voice-server** (telephony), set the same two URLs:

| Env var | Value |
|---|---|
| `MSINGI_STT_URL` | `https://<voicera-backend-host>/msingi` |
| `MSINGI_TTS_URL` | `https://<voicera-backend-host>/msingi` |

Optional backend overrides (defaults shown):

| Env var | Default |
|---|---|
| `MONARCH_BASE_URL` | `https://app.africacomputefund.com` |
| `MONARCH_MODEL` | `sauti` |
| `MONARCH_DEFAULT_VOICE` | `voc_sauti_female` |
| `MONARCH_TTS_LANGUAGE` | `sw` (empty = let Monarch decide) |
| `MONARCH_TIMEOUT_S` | `600` (Monarch cold start is 2–9 min) |

Voice mapping: agent `tts_model.speaker` of `female`/`default`/unknown →
`voc_sauti_female`, `male` → `voc_sauti_male`, `female2` → `voc_sauti_female2`;
an explicit `voc_sauti_*` passes through.

## Verify

```bash
# health (also warms Monarch in the background)
curl -s https://<backend>/msingi/health
# -> {"status":"healthy","provider":"monarch","model":"sauti",...}

# TTS
curl -s https://<backend>/msingi/tts \
  -H 'Content-Type: application/json' \
  -d '{"text":"Habari, karibu.","speaker":"female"}' --output reply.wav

# catalogue passthrough
curl -s https://<backend>/msingi/voices
```

Then open **Talk to Agent** in the dashboard — the first turn after idle pays
Monarch's cold start (minutes), subsequent turns are ~1–2 s while it stays warm
(~10 min).

## Notes

- **Streaming.** Monarch has no streaming endpoint, so `/msingi/tts/stream`
  synthesizes the whole clip then emits it as the NDJSON PCM frames the callers
  expect. The backend still pipelines per sentence, so time-to-first-audio is
  roughly one sentence of synthesis.
- **Cold start & retries.** Monarch's edge cuts connections at ~60 s while a
  cold Sauti worker can take minutes, so the first calls after a scale-down come
  back as `502`/timeout. The shim retries transient failures (`429/502/503/504`,
  network errors) — `MONARCH_RETRIES` (default 3) on a live request,
  `MONARCH_WARM_RETRIES` (default 10) on the `/health` warm ping. Keep the UI's
  existing warmup call so the first turn isn't cold.
- **Billing.** Usage is prepaid against the Monarch balance and deducted per
  request. `402` (insufficient balance) and `429` (rate limit) pass straight
  through with their real status code; other upstream errors surface as `502`
  with the reason in the detail.
- **Tested.** ASR, TTS, `/tts/stream`, and a full `/api/v1/web-agent/*/stream`
  turn were verified end-to-end against the live Monarch API (2026-08-31); ASR
  roundtrip and streaming both work, warm latency ~7 s per hop.
- **`GET /ping` on the Sauti container** (204 loading / 200 ready) is a separate
  ask from Monarch about the container image, not this shim.
- Tests: `cd voicera_backend && python -m unittest discover -s tests -v`
  (`test_monarch_shim.py`).
