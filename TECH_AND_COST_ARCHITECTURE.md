# Voicera Africa — Technical and Cost Architecture

**Status:** Draft — internal review, not for distribution. 7 August 2026
**Scope:** System architecture, model stack, extensibility model, deployment
topology, and cost structure for the Voicera Africa voice-agent platform.
**Audience:** Partner and funder technical review.

This document describes the platform as built. Where something is in progress or
not yet started, it says so explicitly — the status table in section 10 is the
authoritative summary.

---

## 1. What the platform does

Voicera Africa runs conversational voice agents in African languages, currently
Kiswahili with Kenyan English code-switching. An agent is a configuration
record, not a codebase: language, greeting, system prompt, ASR/LLM/TTS model
selection, knowledge base, and tool definitions are all data. Adding a new
deployment means writing a configuration and a knowledge base, not writing
software.

The reference deployment is a Hello Tractor booking line: a Kiswahili-speaking
agent that helps smallholder farmers check tractor availability, get an
indicative price, and record a service request.

---

## 2. System overview

```mermaid
flowchart TB
    subgraph Callers
        B[Browser<br/>hold-to-talk]
        P[Phone<br/>PSTN]
    end

    subgraph Channels
        WA[Web voice channel<br/>streaming PCM]
        WS[Streaming telephony<br/>websocket + Pipecat]
        TB[Turn-based telephony<br/>record/play]
    end

    subgraph Core["Core services"]
        API[Backend API<br/>FastAPI]
        CFG[(Agent configs<br/>MongoDB Atlas)]
        RAG[(Knowledge base<br/>Chroma vectors)]
        TOOL[Tool runner<br/>sandboxed HTTP]
    end

    subgraph GPU["Speech models — Modal GPU"]
        ASR[Sauti ASR<br/>Kiswahili]
        TTS[VoxCPM TTS<br/>voice-cloned]
    end

    LLM[LLM provider<br/>per-organisation key]

    B --> WA
    P --> WS
    P --> TB
    WA & WS & TB --> API
    API --> CFG
    API --> RAG
    API --> TOOL
    API --> LLM
    API --> ASR
    API --> TTS
    TOOL -.->|allowlisted HTTPS| EXT[Partner APIs]
```

---

## 3. One conversation turn

1. **Capture.** Caller audio arrives as 16 kHz mono PCM (browser and streaming
   telephony) or as a recording URL to fetch and decode (turn-based telephony).
2. **Transcription.** Audio posts to the Kiswahili ASR service on a Modal GPU.
   The ASR transcribes code-switched speech natively — Kenyan callers mix
   Kiswahili and English within a single sentence and the transcript preserves
   that mix.
3. **Retrieval.** The transcript is embedded and matched against the agent's
   knowledge base, scoped to that agent's documents. Top-k chunks (default 3)
   are injected into the turn.
4. **Generation.** System prompt, retrieved context, conversation history and
   the transcript go to the LLM with the agent's tool schemas attached.
5. **Tool execution, if requested.** The tool runner executes the call and
   returns a size-limited result; a second completion turns that result into
   speech-shaped language. A tool-calling turn therefore costs two completions.
6. **Synthesis.** The reply streams to the TTS service sentence by sentence, so
   audio starts playing before the full reply is synthesised.
7. **Playback.** PCM chunks play through a single audio timeline to avoid a gap
   between chunks. Barge-in cancels both the stream and playback on the
   streaming channels.

---

## 4. Model stack

| Stage | Model | Notes |
|---|---|---|
| ASR | Fine-tuned Kiswahili ASR (Sauti) | Self-hosted on Modal GPU. Handles code-switched input. |
| Embeddings | OpenAI `text-embedding-3-small` | 1536 dimensions. |
| LLM | `gpt-4o-mini` (configurable per agent) | Per-organisation API key, held in an integrations store. |
| TTS | VoxCPM2, via Nano-vLLM | Self-hosted on Modal GPU. Multilingual; renders code-switched text as written. |

**Why self-hosted speech.** Commercial ASR and TTS for Kiswahili is weak,
expensive, or both, and voice cloning for a consistent brand voice is not
generally available. Self-hosting on rented GPU keeps the speech layer under our
control and makes the marginal cost of a call a compute cost rather than a
per-character licence fee.

**Voice consistency.** TTS timbre is cloned from a short reference clip encoded
once at service startup. The generation seed is pinned before every call —
without that, each utterance re-rolls timbre and consecutive sentences sound
like different speakers.

**Code-switching.** The agent mirrors the caller's language mix turn by turn
rather than being pinned to one language. This is handled in the system prompt;
no per-turn language switch is needed in the audio path, because the TTS model
receives text with no language code and renders whatever it is given. The
accent comes from the reference clip, so English words carry Kenyan phonology —
which is what a bilingual Kenyan speaker actually produces.

Numbers are spelled as words by the model, in whichever language it is speaking
in that sentence, rather than by a text normaliser. A normaliser has to assume
one output language, which breaks the moment a reply mixes two.

---

## 5. Channels

Three channels exist at different maturity levels. This matters for planning, so
it is stated plainly.

| | Web voice | Streaming telephony | Turn-based telephony |
|---|---|---|---|
| Transport | HTTP streaming, PCM | Websocket media | Record / play webhooks |
| Tool calls | yes | yes | not yet |
| Knowledge base | yes | yes | not yet |
| Barge-in | yes | yes | no |
| Latency instrumentation | per-stage | partial | none |
| Maturity | **Production path** | Built, deployed against websocket-capable providers | Functional, feature-limited |

**Why two telephony paths.** Streaming telephony requires a provider that
exposes websocket media. Where the provider does not — which includes the
current Kenyan voice provider — the only available integration is a
record-then-play webhook loop. That loop works and holds a conversation, but it
cannot support barge-in, and tool calling and retrieval are not yet wired into
it.

Bringing the turn-based channel to parity with the streaming channels is the
main open engineering item and is described in section 10.

---

## 6. Extensibility and partner integration

Agents call external systems through declarative tool definitions stored on the
agent configuration. The model sees only the function name, description, and
input schema — never credentials, endpoints, or headers.

The tool runner enforces, in code:

- HTTPS only, to hostnames on a deployment-level allowlist
- `GET` and `POST` only
- Header templates may reference only environment variables under a reserved
  prefix, so a prompt or a dashboard edit cannot exfiltrate arbitrary secrets
- 15-second timeout ceiling, no redirect following
- Responses truncated to 16 KB before reaching the model

This means partner API access is a deployment configuration decision, not
something that can be changed by editing an agent in the dashboard.

**Integration states.** A partner deployment runs in one of two modes.
*Simulation mode* answers from a knowledge base with locally simulated tool
results, clearly labelled as such, and is safe to demonstrate without partner
credentials. *Live mode* points the same tool definitions at confirmed partner
endpoints. Moving between them is configuration, not a rewrite.

---

## 7. Deployment topology

| Tier | Platform | Notes |
|---|---|---|
| Backend API | Container platform, always-on | Agent configs, RAG, tool runner |
| Frontend dashboard | Container platform, always-on | Agent management, integrations |
| Voice server | Container platform, always-on | Telephony channels |
| Database | MongoDB Atlas | Agent configs, requests, integrations |
| Vectors | Chroma | Knowledge base embeddings |
| Speech models | Modal, GPU | ASR and TTS, autoscaling |
| LLM | External API | Per-organisation key |
| Telephony | External provider | Per-minute |

Service-to-service calls are authenticated with a shared internal key. LLM keys
are held per organisation rather than globally, so each deployment's usage is
attributable and separable.

---

## 8. Cost architecture

Cost has three distinct shapes, and conflating them is the usual source of bad
projections.

### 8.1 Fixed monthly

Always-on web tier and managed database. Independent of call volume. This is the
floor, and at current scale it dominates.

### 8.2 Per-call

Telephony minutes, billed by the provider. Scales linearly with conversation
length, not with what the agent does.

### 8.3 Per-turn

**LLM tokens.** Measured against the current reference agent:

| Component | Input tokens |
|---|---|
| System prompt | 694 |
| Tool schemas (5 tools) | 640 |
| Retrieved knowledge (3 chunks) | ~640 |
| **Fixed floor per turn** | **~1,970** |
| With ~12 turns of history | ~2,900 |

Output is capped at 220 tokens. **A turn that calls a tool issues two
completions**, so it costs roughly 4,000–5,800 input tokens and up to ~440
output.

At published `gpt-4o-mini` rates, apply those token counts directly. A typical
booking conversation of 8–12 turns, of which 2–3 call tools, gives the per-
conversation LLM cost. We have deliberately not embedded a rate card here
because provider pricing changes; the token counts are the durable figure.

**GPU seconds.** ASR and TTS are billed by GPU time on Modal. TTS dominates:
synthesis runs at a real-time factor of roughly 0.75–1.0, so a ten-second reply
costs roughly ten seconds of GPU. ASR is a fraction of that.

**Embeddings.** Negligible per turn. Knowledge base ingestion is a one-off cost
per document.

### 8.4 The cold-start tradeoff

The TTS model is ~9.5 GB and takes around 170 seconds to load into a cold
container. This creates a direct, tunable tradeoff:

- **Scale-to-zero** — near-zero idle GPU cost, but the first call after an idle
  period waits for a cold start. Current default.
- **Warm pool** — sub-second first response, paid for continuously whether or not
  anyone calls.

For pilots and demonstrations, scale-to-zero plus a pre-warm before known
traffic is the right setting. For a production line with unpredictable inbound
calls, a warm pool becomes necessary and materially changes the cost profile.
This is the single most important cost decision at production scale.

### 8.5 Cost levers

Available without architectural change, roughly in order of impact:

1. **Warm-pool sizing** — the dominant lever at scale, per above
2. **Reply length cap** — TTS cost is proportional to audio duration, so shorter
   replies are directly cheaper as well as better conversationally
3. **Tool schema size** — schemas are re-sent on every turn including small
   talk; trimming or conditionally attaching them reduces the per-turn floor
4. **Retrieval depth** — `top_k` is configurable per agent
5. **Model tier** — the LLM is per-agent configuration, so a cheaper or dearer
   model is a config change

---

## 9. Measured performance

Measured 7 August 2026 against the deployed web voice channel. Medians of nine
samples per figure, warm containers. Test audio was synthesised by the
platform's own TTS and fed back as ASR input, so these are latency figures;
recognition accuracy on real phone audio is not measured here.

### 9.1 Time to first audio

The figure that determines whether a conversation feels natural — how long the
caller waits before hearing anything. Audio is streamed sentence by sentence, so
this is well below the time to render a whole reply.

| Turn type | Time to first audio |
|---|---|
| Normal reply | 1.6 – 2.8s |
| Reply requiring a tool call | ~4.5s |
| **Median, all turns** | **1.84s** |
| First call after idle (cold container) | 10.9s |

The tool-call penalty is the second LLM completion: the model calls the tool,
the result comes back, and only then does it compose the sentence to speak. This
is the largest remaining conversational-quality issue and is why filler audio
during tool execution is a priority.

### 9.2 Stage breakdown

Full turn, from end of caller speech to complete synthesised reply:

| Stage | Median |
|---|---|
| Speech to text | 0.49s |
| Language model | 1.25s |
| Text to speech | 3.92s |
| **Complete turn** | **6.28s** |

Speech synthesis is roughly two thirds of the turn. It is the correct target for
any latency work; ASR and the language model are already fast. Note that the
6.28s figure is when the *entire* reply has finished rendering — the caller
began hearing it at around 1.8s.

### 9.3 Cold start

166 seconds for the TTS model to load into a cold GPU container, consistent with
a 9.5 GB model. This is the figure behind the scale-to-zero tradeoff in section
8.4 and is a one-off per container, not per call.

---

## 10. Current status

| Component | Status |
|---|---|
| Agent configuration and management | Built |
| Kiswahili ASR, self-hosted | Built, deployed |
| Voice-cloned Kiswahili TTS | Built, deployed |
| Knowledge base / RAG | Built |
| Tool calling and sandboxed runner | Built |
| Code-switching and spoken-number handling | Built |
| Web voice channel | Built, instrumented |
| Streaming telephony channel | Built |
| Turn-based telephony channel | Functional; tool calling and retrieval not yet wired in |
| Partner live-mode integration | Blocked on partner API contract |
| Latency benchmark, dated | Measured 7 August 2026, section 9 |
| Code-switch accuracy evaluation | First measurement taken, section 10.1 |
| Load and concurrency testing | Not started |

### 10.1 Language mirroring, measured

Sixteen scripted turns against the deployed agent, 7 August 2026:

| Caller speaks | Agent matches |
|---|---|
| Kiswahili | 4/4 |
| Kiswahili–English mix | 4/4 |
| English | 6/8 |

Kiswahili and mixed input are handled reliably. Pure English is not yet: one
reply returned in Kiswahili, and one turn failed outright. Both are prompt and
robustness issues rather than design problems, and this is a first measurement
on a capability that is days old. It is recorded here rather than rounded up.

**Nearest engineering priorities**

1. Bring the turn-based telephony channel to parity — tool calling, retrieval,
   and a common TTS path across all channels
2. Fill the silence during tool calls, measured at ~4.5s to first audio against
   ~1.8s for a normal turn
3. Close the English-mirroring gap and add a repeatable evaluation
4. Load and concurrency testing

---

## 11. Data handling

Voice agents capture what callers say, which for a booking line includes names
and phone numbers. Current posture:

- Per-organisation LLM keys; no cross-tenant key sharing
- Knowledge base retrieval scoped per agent, so one deployment cannot read
  another's documents
- Partner credentials held as deployment environment configuration, never in
  agent records and never in model context
- Simulation-mode requests stored with an explicit demo status and never
  transmitted to a partner
- Agents are instructed never to solicit mobile-money PINs, national ID
  numbers, or bank details

Formal retention periods, deletion workflows, and a data processing agreement
are open items to be settled per deployment.

---

## 12. Open questions for partners

For any partner integration to move from simulation to live:

1. Sandbox and production hostnames, for the allowlist
2. Authentication scheme — a static bearer header is supported today; OAuth
   client-credentials or mTLS would require development
3. Endpoint contracts for the operations the agent must perform, including
   request and response schemas and error shapes
4. Identifier mapping — how locations, users, and services are keyed on the
   partner side, so spoken input can be resolved to real records
5. Whether a voice channel may write to partner systems at all, or may only
   record a lead for human confirmation
6. Rate limits and latency SLA — anything slower than a few seconds needs an
   asynchronous design, since a caller is waiting on the line
7. Data processing terms for personal data captured by voice
