# Web Agent API — talk to VoicERA agents over HTTP

The backend exposes a public voice/chat channel for every agent created in the
dashboard, at `/api/v1/web-agent/*`. It powers the in-dashboard **Talk to
Agent** sheet and can be called from any client (mobile app, kiosk, WhatsApp
bridge…). No authentication is required; the agent's persona, LLM model, and
voice come from its dashboard configuration, and the OpenAI key is resolved
per-organization from Integrations.

Base URL (production): `https://<your-backend>.onrender.com/api/v1/web-agent`

| Endpoint | What it does |
|---|---|
| `GET  /{agent_id}` | Agent metadata for initializing a client |
| `POST /{agent_id}/stream` | **Recommended.** One conversation turn, streamed (NDJSON) |
| `POST /{agent_id}/chat` | Text turn, single JSON response |
| `POST /{agent_id}/converse` | Voice turn, single JSON response |
| `POST /{agent_id}/speak` | Synthesize arbitrary text in the agent's voice |
| `POST /warmup` | Pre-warm the GPU speech containers (call on UI open) |

---

## GET `/{agent_id}`

```bash
curl https://<backend>/api/v1/web-agent/mkulima_msaidizi
```

```json
{
  "agent_id": "mkulima_msaidizi",
  "agent_type": "Mkulima Msaidizi",
  "language": "Swahili",
  "greeting_message": "Habari mkulima! ...",
  "voice": "female",
  "llm_configured": true
}
```

`llm_configured: false` means the org has no OpenAI key in Integrations — turns
still work but replies echo the transcript.

---

## POST `/{agent_id}/stream` — streaming turn (the good one)

Send **either** `message` (text) **or** `audio_b64` (voice). Response is
newline-delimited JSON (`application/x-ndjson`); events arrive as they are
produced, the way modern voice modes work: transcript first, LLM token deltas
while generating, and per-sentence TTS audio pipelined so the first phrase is
speaking while the rest is still being generated.

Request:

```json
{
  "message": "Mahindi yangu yana wadudu, nifanye nini?",   // text turn, OR:
  "audio_b64": "<base64 audio>",                            // voice turn
  "mime_type": "audio/wav",   // "audio/pcm" = raw 16 kHz mono PCM16 (no decode);
                              // anything else (wav/webm/ogg/mp4) is ffmpeg-decoded
  "history": [ {"role": "user", "content": "..."},          // last turns, optional
               {"role": "assistant", "content": "..."} ],
  "speak": true               // false = text only, skip TTS
}
```

Events, in order:

```jsonl
{"type": "transcript", "text": "mahindi yangu yana wadudu...", "asr_s": 0.9}
{"type": "delta", "text": "Pole "}
{"type": "delta", "text": "sana! "}
{"type": "sentence_audio", "index": 0, "audio_b64": "<WAV base64>"}
{"type": "delta", "text": "..."}
{"type": "sentence_audio", "index": 1, "audio_b64": "<WAV base64>"}
{"type": "done", "reply": "Pole sana! ...", "llm_used": true, "error": null,
 "timings": {"asr_s": 0.9, "llm_s": 1.4, "ttfa_s": 2.7, "total_s": 6.1}}
```

- `transcript` — only for voice turns. If nothing was recognized you get
  `{"type": "error", "error": "Sikukusikia / no speech recognized"}` instead.
- `delta` — LLM tokens; append them to render live typing.
- `sentence_audio` — WAV (24 kHz mono PCM16) per sentence, in speaking order.
  Queue and play back-to-back.
- `done` — full reply plus timings. `ttfa_s` is time-to-first-audio.
- `error` — terminal problem for the turn.

JavaScript consumption:

```js
const res = await fetch(`${BASE}/${agentId}/stream`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ message: "Habari!", history: [], speak: true }),
});
const reader = res.body.getReader();
const dec = new TextDecoder();
let buf = "";
for (;;) {
  const { done, value } = await reader.read();
  if (done) break;
  buf += dec.decode(value, { stream: true });
  let nl;
  while ((nl = buf.indexOf("\n")) >= 0) {
    const evt = JSON.parse(buf.slice(0, nl)); buf = buf.slice(nl + 1);
    if (evt.type === "delta") appendText(evt.text);
    if (evt.type === "sentence_audio") queueAudio(evt.audio_b64); // data:audio/wav;base64,
  }
}
```

Curl (watch events arrive live):

```bash
curl -N https://<backend>/api/v1/web-agent/mkulima_msaidizi/stream \
  -H "Content-Type: application/json" \
  -d '{"message":"Habari!","history":[],"speak":true}'
```

---

## POST `/{agent_id}/chat` — simple text turn

```bash
curl https://<backend>/api/v1/web-agent/mkulima_msaidizi/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Habari!","history":[],"speak":false}'
```

Returns `{reply, llm_used, audio_b64, timings, error}`. With `speak: true` the
response blocks until TTS finishes — prefer `speak: false` plus `/speak` in the
background, or use `/stream`.

## POST `/{agent_id}/converse` — simple voice turn

Body: `{audio_b64, mime_type, history, speak}` (same semantics as `/stream`).
Returns `{transcript, reply, llm_used, audio_b64, timings, error}` in one shot.

## POST `/{agent_id}/speak`

```bash
curl .../speak -H "Content-Type: application/json" -d '{"text":"Karibu sana!"}'
# -> {"audio_b64": "<WAV base64>", "tts_s": 2.1}
```

## POST `/warmup`

Fire-and-forget; returns `{"status":"warming"}` immediately and pings the GPU
speech services in the background. Call it when your UI opens: the ~3-minute
TTS cold start is then paid before the user's first utterance, not during it.

---

## Audio formats

- **Input**: anything ffmpeg can read (`audio/wav`, `audio/webm`, `audio/ogg`,
  `audio/mp4`) — or raw 16 kHz mono PCM16 with `mime_type: "audio/pcm"` to
  skip decoding.
- **Output**: WAV, 24 kHz mono PCM16, spoken by `msingiai/sauti-tts-swahili-voxcpm`
  in the voice configured on the agent (`female` / `male` / `default`).
  Numbers, currency (KSh/TSh), and percentages are expanded to Swahili words
  before synthesis.

## Latency expectations

Warm: transcript in ~1s, first text deltas right after, first audio ~2–3s.
Cold (after ~20 min idle): the first turn pays a GPU cold start — up to ~3
minutes for TTS (9.5 GB model load). Call `/warmup` on UI open to hide it.
