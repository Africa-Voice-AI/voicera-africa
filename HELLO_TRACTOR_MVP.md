# Hello Tractor Voice MVP

This MVP is intentionally split into two modes:

- **Demo mode:** local simulated availability and callback requests. It is safe
  to demonstrate without partner API credentials.
- **Partner mode:** the guarded REST tools in `PARTNER_TOOLS.md` call confirmed
  Hello Tractor endpoints after the partner provides their API contract.

The voice agent is for Hello Tractor's operational staff, not a farmer-facing
self-service line:

1. **Booking Agents** work directly with farmers and help them book services.
2. **Champion Agents** supervise and support Booking Agents.
3. **Hub Managers** manage the hub and supervise Champion Agents.

Booking Agents report to Champion Agents, and Champion Agents report to Hub
Managers. Farmers remain the beneficiaries served through their Booking Agent.
Kisumu and Busia are included in the demonstration coverage for the upcoming
pilot.

## Seed the demo

1. Add an OpenAI key for the target organization in **Integrations**. It is
   needed for both the agent and embeddings.
2. From `voicera_backend`, run:

   ```bash
   python -m scripts.seed_hello_tractor_mvp --org-id YOUR_ORG_ID
   ```

   To select the accelerated VoxCPM service immediately:

   ```bash
   python -m scripts.seed_hello_tractor_mvp --org-id YOUR_ORG_ID --tts-provider nanovllm
   ```

3. In the dashboard, open **Hello Tractor MVP** and use **Talk to Agent**.

The seed ingests the bundled `hello_tractor_mvp_knowledge.md`, enables RAG,
refreshes the document when its contents change, and adds twelve simulated
operational tools:

| Tool | What the demo returns |
| --- | --- |
| `check_tractor_availability` | Coverage, nearest demo machine and operator distance, and the ward's pooled-demand progress |
| `get_service_price_estimate` | An indicative KES-per-acre band, higher for virgin land, plus the booking-agent commission note |
| `find_booking_agent` | The sample booking agent covering a county and what that role does |
| `get_staff_workflow` | The Booking Agent, Champion Agent, or Hub Manager responsibilities and reporting chain for a covered county |
| `get_booking_agent_briefing` | The Booking Agent's farmer worklist, demand pool, pending follow-ups, and supervising Champion Agent |
| `get_champion_agent_briefing` | The Champion Agent's own Booking Agent team, pooled demand, open issues, and Hub Manager |
| `get_hub_manager_briefing` | County hub demand, champion teams, tractor availability, maintenance, dispatches, and urgent issues |
| `get_farmer_request_details` | A synthetic farmer request restricted to the caller's Booking Agent, Champion Agent, or Hub Manager scope |
| `get_dispatch_schedule` | Role-scoped upcoming synthetic tractor dispatches, optionally filtered by service date |
| `check_request_status` | Lookup of a previously saved `HT-DEMO-*` reference |
| `create_tractor_service_request` | Saves the request and reports it as pooled against ward demand |
| `record_operational_escalation` | Saves a confirmed issue and routes it through the Booking Agent → Champion Agent → Hub Manager hierarchy |

Requests are stored in MongoDB collection `HelloTractorMvpRequests` with a
`demo_request_received` status. They do not reach Hello Tractor.
Escalations are stored in `HelloTractorMvpEscalations` with a
`demo_escalation_recorded` status and do not notify real staff.

Availability, pricing and agent lookups are derived from a hash of the inputs,
so the same question gets the same answer on every retry — a demo that drifts
between takes reads as broken during a partner call.

## Why the demo behaves the way it does

The simulation follows Hello Tractor's publicly described operating model
rather than an Uber-style instant-dispatch fantasy, because the difference is
what a partner will notice first:

- Service is dispatched against **pooled ward demand** — roughly 25 hectares
  (about 60 acres) within a 5 km radius — not one farm at a time. A caller with
  four acres joins the pool rather than being refused. This is the single most
  distinctive mechanic and the agent explains it.
- **Booking Agents** are the direct farmer point of contact. They aggregate
  demand and manage requests, then escalate operational issues to their
  **Champion Agent**.
- **Champion Agents** support their Booking Agents and report hub-wide issues
  to their **Hub Manager**, who oversees the whole hub.
- A spoken job title is not identity verification, and this is enforced in the
  tools rather than the prompt. The staff tools take their role, county, and
  staff member from the session's resolved `caller_identity` and accept none of
  them as arguments, so a caller cannot widen their own scope by claiming a
  name or a role. A session with no resolved identity gets no staff records at
  all. See `PILOT_ARCHITECTURE.md` section 1 for how identity is resolved.
- Farmers pay **on completion**, to the operator, through their booking agent,
  or by mobile money. The agent never takes payment.
- Prices are **indicative ranges** confirmed by the operator on site, anchored
  on publicly reported Kenyan ploughing rates of roughly KES 2,500-4,500 per
  acre with virgin land at the top of the band.
- Hello Tractor has **no call centre** today, which is precisely the gap this
  voice line demonstrates.

Every figure in the knowledge base and the tool responses is illustrative and
labelled as demo data.

## Realistic mock pilot operations

Both pilot counties have linked, deliberately fictional operating data:

- **Kisumu Demo Hub:** Hub Manager Achieng; Champion Agents Otieno and Adhiambo;
  Booking Agents Akinyi, Omondi, and Odhiambo; seven sample farmer requests;
  three sample tractors; and role-scoped dispatches.
- **Busia Demo Hub:** Hub Manager Nanjala; Champion Agents Wekesa and Naliaka;
  Booking Agents Wanjala, Atieno, and Barasa; six sample farmer requests;
  three sample tractors; and role-scoped dispatches.

All people, teams, tractor identifiers, and operational figures are synthetic.
Farmer phone numbers are masked, and a spoken role is never treated as real
authentication. Booking Agents can inspect only their own mock requests,
Champion Agents can inspect only their team's mock requests, and Hub Managers
can inspect their own county hub.

Try these example conversations:

1. **Booking Agent:** "I'm Akinyi in Kisumu. Which farmers should I follow up
   with, and is my demand pool ready for dispatch?"
2. **Champion Agent:** "I'm Wekesa in Busia. How are my booking agents doing,
   and which requests need attention?"
3. **Hub Manager:** "Give me the Kisumu hub overview, tractor availability, and
   our most urgent operational problem."
4. **Dispatch:** "As Wanjala in Busia, do I have any tractors scheduled?"
5. **Escalation:** "I'm Omondi in Kisumu. We need a planting tractor. Please
   escalate this to my champion." Confirm only after the agent repeats the
   issue and recipient.

Preview the mock operating data directly from `voicera_backend`, without an
OpenAI key, MongoDB connection, speech model, or Hello Tractor endpoint:

```bash
python -m scripts.preview_hello_tractor_mock --county Kisumu --role booking_agent --staff-name Akinyi
python -m scripts.preview_hello_tractor_mock --county Busia --role champion_agent --staff-name Wekesa
python -m scripts.preview_hello_tractor_mock --county Busia --role hub_manager
python -m scripts.preview_hello_tractor_mock --county Kisumu --role booking_agent --staff-name Akinyi --request-reference HT-MOCK-KSM-001
```

## Pilot-scale synthetic data

The curated hubs above are demo-sized: two hubs, six booking agents, thirteen
farmer requests. That is the right size for a scripted walkthrough, and the
tests pin those counts.

It is the wrong size for judging whether the agent holds up in Kisumu, where
Hello Tractor runs 150+ agricultural agents. A briefing that lists three farmers
sounds fine; the same briefing over twenty-four farmers is where you find out
whether the agent summarises, prioritises, and keeps a phone call short.

Set `HELLO_TRACTOR_DATA_SCALE=pilot` to generate a Kisumu-sized operation around
the curated records:

| | Kisumu | Busia |
| --- | --- | --- |
| Champion Agents | 9 | 5 |
| Booking Agents | 156 | 68 |
| Farmer requests | 1,734 | 742 |
| Tractors | 24 | 14 |
| Dispatches | 542 | 216 |

The curated anchors are kept, not replaced. `HT-MOCK-KSM-001` still resolves,
"I'm Akinyi in Kisumu" still works, and every scripted example above behaves the
same — Akinyi simply carries a realistic caseload instead of three farmers.
Generation is deterministic and idempotent, so a demo run twice tells the same
story both times.

What makes the generated data worth trusting:

- **Real wards.** All 35 Kisumu and 35 Busia administrative wards. Pooling is a
  ward-level mechanic, so a pool needs to sound like a place.
- **Region-correct names.** Luo in Kisumu, Luhya, Teso and Samia in Busia. This
  is the first thing a Kisumu hub manager notices, and the TTS has to say it.
- **Smallholder acreage.** Median 2.8 acres with a thin tail to 45. A uniform
  distribution would fill every ward pool at the same rate and hide the
  mechanic the pilot exists to demonstrate.
- **Seasonality.** Late August in the Lake Victoria basin is second-season land
  preparation, so ploughing and harrowing dominate and dates cluster into the
  next few weeks.
- **Skewed workloads.** A minority of booking agents carry most of the demand
  and a few are barely active, so briefings do not all sound identical.
- **Dispatches derived from requests.** Every dispatch points at a real
  scheduled or ready request with a compatible implement, so a Hub Manager's
  schedule and a Booking Agent's worklist describe the same job.
- **Deliberate mess.** Overdue follow-ups and a few missing phone numbers. An
  agent that never has to say "this one has slipped" has not been tested.

Inspect what it generates without starting anything:

```bash
python -m app.services.hello_tractor_synthetic
```

Every record remains fabricated and every person carries a `(demo)` suffix. This
is a fallback so the pilot is not blocked on Hello Tractor's data-sharing
review; it is not a substitute for the real operational data.

At pilot scale a Hub Manager's dispatch schedule covers several hundred jobs and
a busy Booking Agent's worklist runs past thirty. Every list a briefing returns
is capped, worst-first, alongside a truthful `<key>_total` and `<key>_truncated`
flag. The agent reports the total and reads the nearest few rather than reciting
all of them. See `SYNTHETIC_PILOT_DATA.md` section 6 for the per-list caps.

## Code-switching

Kenyan callers mix Kiswahili and English inside a single sentence, and
`sauti-asr` transcribes the mix. The agent mirrors whatever the caller used,
turn by turn, including tone and register:

- Deep Kiswahili in, deep Kiswahili out.
- `Nataka tractor ya plowing next week` gets `Sawa, plowing ya next week. Uko
  county gani?`
- Farming and technical words come back in the caller's own form: `plowing`
  stays `plowing`, `kulima` stays `kulima`.
- If the caller switches mid-call, the agent switches on the next reply, and
  never comments on the language it is using.

## Numbers

The agent never writes digits. It spells every number as words in whichever
language it is speaking that sentence — "three thousand five hundred" in
English, "elfu tatu mia tano" in Kiswahili.

That rule lives in the prompt rather than in a text normaliser, deliberately.
The Nano-vLLM VoxCPM service passes `target_text` to the model verbatim with no
normalisation, so a bare `3,500` is read differently from one turn to the next.
The Swahili normaliser in `modal_speech_to_speech.py` cannot be reused, because
it rewrites every number into Swahili words and would wreck an English or mixed
reply. The model already knows which language it is speaking, so letting it
spell the number is language-aware at no cost and works on both TTS paths.

Tools still return full ranges, but the agent speaks one number with a hedge —
"about three thousand five hundred an acre, depending on the soil" — and only
gives the whole range if the caller asks. A range read out in full is accurate
and useless on a phone call.

## Code-switching, continued

This lives entirely in the seed's system prompt, which is why the rules are
written in English — `gpt-4o-mini` follows meta-instructions more reliably that
way, while the Swahili sits in the examples. Nothing in the audio stack needed
to change:

- `agent_config.language` stays `Swahili` because that is the key the STT and
  TTS language maps use.
- VoxCPM receives `target_text` with no language code and renders it as written,
  so a mixed-language reply is spoken as-is.
- The accent comes from the pre-encoded reference clip on Modal
  (`sauti-demo-assets/reference.wav`). English words therefore get Kenyan
  phonology, which is what a Kenyan speaker actually does. If a code-switched
  reply sounds wrong, replace the reference clip with a bilingual Kenyan
  speaker rather than changing the pipeline.

## Low-latency speech

The browser channel now forwards PCM chunks from `/tts/stream`, so it can start
playing VoxCPM audio before a whole sentence WAV has finished. The phone server
also supports `NanoVLLMVoxCPM` as a TTS provider using a Nano-vLLM VoxCPM
service's raw PCM `/generate` endpoint.

Nano-vLLM accelerates and batches the **TTS** portion of the S2S pipeline. ASR,
RAG, the response LLM, network time, and end-of-speech detection remain separate
latency contributors. Voicera pipelines the first completed clause into TTS and
plays PCM chunks through one Web Audio timeline so audio begins early without a
new player (and a gap) for every chunk.

A turn that calls a tool has no first clause to pipeline: the model spends an
entire round emitting tool calls, waits for the tool, and only starts speakable
text in the round after. The agent now acknowledges that gap out loud - a short
cached clip, in the caller's language, played the moment the model commits to a
tool call. The clips are pre-rendered in both languages when the session opens;
if that pre-render failed the turn simply goes without one, because synthesizing
mid-turn would deliver the filler at the same moment as the answer it was meant
to cover.

Set `NANOVLLM_VOXCPM_URL` in both the backend and voice-server deployment, then
set the agent's `tts_model.name` to `NanoVLLMVoxCPM`. The Modal service
pre-encodes the existing `sauti-demo-assets/reference.wav` once at startup, so
the voice remains consistent without shipping reference audio on every turn.

Deploy Nano-vLLM on the existing Modal GPU platform:

```bash
modal deploy modal_nanovllm_voxcpm.py
```

The Modal service reuses the project's `hf-hub-cache` and `sauti-demo-assets`
volumes. Its default is `openbmb/VoxCPM2`, the upstream multilingual safetensors
checkpoint that supports Swahili. To use the existing Msingi fine-tune instead,
deploy with `NANOVLLM_MODEL_ID=msingiai/sauti-tts-swahili-voxcpm` after confirming
that release has safetensors weights. Nano-vLLM does not load `.pt`-only releases.

Set the deployed Modal web URL as `NANOVLLM_VOXCPM_URL` in **both** Render
services (`voicera-backend` and `voicera-voice-server`), then seed with
`--tts-provider nanovllm`.

Verify the engine before seeding the accelerated agent:

```bash
curl https://YOUR_WORKSPACE--voicera-nanovllm-voxcpm-web.modal.run/health
curl --fail https://YOUR_WORKSPACE--voicera-nanovllm-voxcpm-web.modal.run/ready
curl -N https://YOUR_WORKSPACE--voicera-nanovllm-voxcpm-web.modal.run/generate \
  -H "Content-Type: application/json" \
  -d '{"target_text":"Habari, karibu Hello Tractor.","response_format":"pcm"}' \
  --output hello-tractor.pcm
```

The Modal image pins the reviewed upstream commit
`0ef61b0ba634dbf2fad9e916bc4fb696a3c0f51f`; review upstream changes before
updating it. Nano-vLLM-VoxCPM is MIT-licensed and is built as a separate service,
so no upstream source is copied into this repository.

The Nano-vLLM deployment requires an NVIDIA CUDA GPU and FlashAttention; it is
not a CPU fallback. Keep the current Msingi VoxCPM endpoint configured as the
fallback until you have benchmarked the target GPU.

## MVP acceptance check

In **Talk to Agent**, ask:

1. Identify yourself as a Booking Agent working with farmers in Kisumu or Busia.
2. Ask `Mnaleta trekta Kisumu?` or `Mnaleta trekta Busia?`, give a future date,
   and say `plau`.
3. Ask to create a farmer request, then provide name, phone, acreage, and confirm the
   repeated details.

The agent must identify availability as demo-only, consult the sample knowledge
base, ask for missing fields, request explicit confirmation, return an
`HT-DEMO-*` reference, and save the record in `HelloTractorMvpRequests`.

Repeat the demonstration as a Champion Agent and as a Hub Manager. The agent
must explain the correct reporting chain, adapt its operational guidance to
each role, cover both pilot counties, and never claim a spoken job title grants
access to live records.

Then check the code-switching separately, because it is the part most likely to
regress when the prompt is edited:

1. Open in deep Kiswahili — the reply must come back in deep Kiswahili.
2. Switch mid-call to `So how much for plowing three acres in Kisumu?` — the
   reply must switch with you and keep `plowing`, not translate it to `kulima`.
3. Go back to Kiswahili — the reply must follow you back.
4. At no point should the agent name a language, ask which one you prefer, or
   read out a list.
5. Ask for a price. The spoken figure must be one hedged number in words, in the
   language you are using — never a digit, never a full range unless you push.

## Before partner mode can be switched on

`PARTNER_TOOLS.md` already has the guarded HTTP tool runner, the host allowlist,
and the `PARTNER_TOOL_*` secret indirection. What is missing is entirely on the
Hello Tractor side. Ask for:

1. **Base URL and environment** — the sandbox and production hostnames, so they
   can be added to `PARTNER_TOOL_ALLOWED_HOSTS`.
2. **Auth scheme** — bearer key, OAuth client credentials, or mTLS. The current
   runner supports a static header only; OAuth or mTLS needs code.
3. **Endpoint contracts** for availability lookup, price or rate card, booking
   creation, and booking status: paths, methods, request and response schemas,
   and error shapes.
4. **Their identifiers** — how a county, ward, farmer, booking agent, and
   implement are keyed on their side, so the voice agent can map spoken input
   onto real records.
5. **Whether a voice channel may create bookings at all**, or may only record a
   lead for a booking agent to confirm. This decides whether
   `create_tractor_service_request` ever becomes a real write.
6. **Rate limits and SLA** — the runner caps requests at 15 seconds, which is
   already long for a live call; anything slower needs an async callback design.
7. **Data-handling terms** for farmer names and phone numbers captured by voice.

Two things also need building on our side once the contract lands: `POST` and
`GET` are supported but OAuth token refresh is not, and there is no mapping
layer between spoken county or implement names and partner identifiers.

Run the GPU-independent integration tests from `voicera_backend`:

```bash
python -m unittest discover -s tests -v
```
