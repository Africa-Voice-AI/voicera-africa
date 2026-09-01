# Pilot Ownership

Six lanes for the Hello Tractor pilot, one owner each. Owners are unassigned
below — fill the table once the team is confirmed.

Read `PILOT_ARCHITECTURE.md` first. Adding farmers to the line changes what
lanes 3 and 4 build, and it puts one item on lane 5's critical path.

| Lane | Area | Owner |
| --- | --- | --- |
| 1 | Speech infra and GPU migration | _unassigned_ |
| 2 | Latency and streaming pipeline | _unassigned_ |
| 3 | Telephony, identity and call ops | _unassigned_ |
| 4 | Agent quality: persona, prompt, RAG, evals | _unassigned_ |
| 5 | Partner integration and data | _unassigned_ |
| 6 | Self-hosted deployment and pilot ops | _unassigned_ |

## Before anyone pulls

`main` currently carries uncommitted work: thirteen modified files and seven
untracked paths, including the CINECA deploy package, `docker-compose.prod.yml`,
`deploy/nginx.prod.conf`, `speech_endpoints.py`, `provider_endpoints.py`, and
the streaming changes in `chat-agent-sheet.tsx`.

Six people branching off that will collide immediately, and the conflicts will
land in exactly the files two or more lanes share. Land it or branch it before
handing out lanes. Nothing below starts until this is clean.

---

## Lane 1 — Speech infra and GPU migration

**Owns:** `deploy/cineca/`, `modal_speech_to_speech.py`,
`modal_nanovllm_voxcpm.py`, `swahili_stt_server/`, `msingi_*_server/`

Run `sauti-asr-v2.1` and `sauti-tts-swahili-voxcpm` on CINECA GAIA GPU VMs
speaking the same REST contract VoicERA already uses, with Modal as the
fallback. Cutover is an env-var change per `DEPLOYMENT_HT.md` section 7 — keep
it that way.

**First deliverable:** the CINECA quota request submitted. Two always-on GPU
instances, floating IPs, inbound 443, persistent block storage, and written
confirmation that private Msingi weights and Kenyan voice data may be processed
in the selected EU region. This has external lead time and nothing else in the
lane can start without it.

**Done when:** ASR and TTS answer on public HTTPS from CINECA, benchmarked
against Modal on the same audio, and the pilot can be switched between them by
editing `.env.prod`.

**Watch for:** an A30 may not hold VoxCPM latency. Benchmark before accepting
one. Nano-vLLM needs CUDA and FlashAttention and is not a CPU fallback.

## Lane 2 — Latency and streaming pipeline

**Owns:** `voice_2_voice_server/services/`, `provider_endpoints.py`,
`app/routers/web_agent.py`, `components/assistants/chat-agent-sheet.tsx`

Own time-to-first-audio end to end. `HELLO_TRACTOR_MVP.md` is explicit that
Nano-vLLM accelerates only the TTS portion; ASR, RAG, the LLM, network time and
end-of-speech detection are unmeasured.

**First deliverable:** a per-stage latency budget with real numbers on both
channels — browser and phone — so the team argues about measurements instead of
intuitions.

**Done when:** the browser channel has a first-audio target that is met
consistently, barge-in works there, and the phone channel's ceiling is
documented rather than assumed.

**Watch for:** the AT phone path cannot stream at all. Work here does not reach
farmers on the phone unless lane 3 moves to SIP. Coordinate before optimising
something the pilot's main channel cannot use.

## Lane 3 — Telephony, identity and call ops

**Owns:** `api/africastalking.py`, `at_harness.py`, `jambonz_bridge/`,
`api/call_recording_utils.py`, `VOIP_SETUP.md`

Two jobs now. The first is the pilot number working reliably: AT callbacks
against `voice.<domain>`, recordings landing in MinIO, and a runbook for "the
call connects but there is no agent."

The second is new and belongs here because it lives at ingress: **identity
resolution**. `callerNumber` arrives on every AT callback and is currently only
logged. Resolve it once per session against the staff directory, attach the
persona to the session, and fail closed to the farmer persona when the directory
is unreachable. `PILOT_ARCHITECTURE.md` section 1 has the table.

**First deliverable:** a recommendation on Africa's Talking Record/Play versus
SIP streaming through `jambonz_bridge/`, with measured turn latency on a real
call for both. This is open decision 1 and it blocks lane 2's phone work.

**Done when:** a call from an unknown number gets the farmer persona and a call
from a directory number gets that person's role and county, neither derived from
anything spoken.

## Lane 4 — Agent quality: persona, prompt, RAG, evals

**Owns:** `scripts/seed_hello_tractor_mvp.py`,
`app/services/hello_tractor_mock.py`, `app/services/agent_tools.py`,
`app/services/hello_tractor_synthetic.py`, `rag_system/`, `tests/`

The persona split and everything that keeps the agent honest.

**First deliverable — done.** `role` and `staff_name` are out of the tool
schemas; the staff tools read `config["caller_identity"]` and refuse without
one. This converts the docs' promise that a spoken job title is not identity
verification into a property of the system. Still pairs with lane 3: the seed
script binds one demo line to one staff member, and the session has to carry a
real per-caller identity before this is finished.

**Then:** the farmer tool allowlist (five of twelve), farmer conversation policy,
and two eval sets. Everything in the acceptance-check section of
`HELLO_TRACTOR_MVP.md` should run automatically rather than being read through
by hand — code-switching and the spell-numbers-as-words rule regress silently
whenever the prompt is edited.

**Also, from the real extract** (`PILOT_ARCHITECTURE.md` section 7):

- Re-skew the synthetic generator. Real caseload is median 2, mean 27, top
  decile carrying 80%, one agent at 2,760, and 1,918 agents with exactly one
  request. The current generator only exercises the middle.
- Map spoken implements onto the real 32 `serviceType` values. Plough is 71% of
  everything, so get that one right first.
- Treat `primaryCrop` as free text, not a category — 680 distinct values, and
  the misspelled `Sugercane` outnumbers `Sugarcane` nine to one.
- Filter implausible dates. `serviceDate` in the extract runs to the year 3279.

**Done when:** a farmer persona red-teamed with all three staff role claims
fails on tool availability, not on model judgement, and staff evals run at
`HELLO_TRACTOR_DATA_SCALE=pilot` against both ends of the real caseload
distribution.

## Lane 5 — Partner integration and data

**Owns:** `PARTNER_TOOLS.md`, partner tool runner in `agent_tools.py`, the Hello
Tractor relationship

Two known code gaps: the runner supports a static auth header only, with no
OAuth token refresh, and there is no mapping between spoken county or implement
names and Hello Tractor's identifiers. Both are small next to the contract
questions that have to be answered by the partner.

Hello Tractor shared `Anonymized_HT_Data.csv` on 31 August 2026 — 131,230
requests across 47 counties. `PILOT_ARCHITECTURE.md` section 7 has the profile.
It answers less than it looks like it does.

**First deliverable:** four questions back to the partner, because three
load-bearing parts of the agent have no basis in anything shared so far.

1. **Where does acreage come from?** Pooled ward demand of roughly 25 hectares
   is the mechanic the whole agent is built around and there is no acreage
   column. Does Hello Tractor hold it elsewhere, or does the agent collect it on
   the call?
2. **Is there a request status or lifecycle field?** Briefings promise pending
   follow-ups and overdue work. Nothing in the extract carries state.
3. **Where does the supervisory hierarchy live?** The extract has booking agents
   only. No Champion Agent, no Hub Manager, no reporting chain.
4. **The staff phone directory.** `BA phone` is tokenised, so the extract does
   not unblock lane 3's identity resolution. Still on the critical path.

**Then:** which `to_org_id` values are in the pilot's scope (there are 730 in
the extract), base URLs and environments, auth scheme, endpoint contracts, rate
limits, data-handling terms, and open decision 3 — whether a farmer call may
ever create a real booking or only ever a lead.

**Raise proactively:** the extract's coordinates are precise to seven or more
decimal places for tens of thousands of farms, alongside ward-level admin data.
Tokenised names do not make that anonymous. Confirm handling terms before it is
copied anywhere, and keep it out of the repository, RAG, and prompts.

**Watch for:** half this lane is a relationship, not code. It needs someone who
will chase a partner weekly.

## Lane 6 — Self-hosted deployment and pilot ops

**Owns:** `docker-compose.prod.yml`, `deploy/nginx.prod.conf`,
`DEPLOYMENT_HT.md`, `render.yaml`, `voicera_frontend/app/(dashboard)/`

Render to the Hello Tractor server, TLS across the three subdomains, backups,
cert renewal, and the dashboard Hello Tractor staff actually open — analytics
and call history.

**First deliverable:** the stack running end to end on the HT server with all
three subdomains resolving and certificates issued.

**Done when:** `git pull && docker compose up -d --build` is the whole deploy
procedure, nightly Mongo dumps are running, and someone other than the owner has
done a deploy from the runbook.

**Watch for:** `docker compose down -v` deletes the named volumes. Say so out
loud to whoever else gets server access.

---

## Seams

Where two lanes touch, agree on the interface before either writes code.

| Seam | Lanes | Contract |
| --- | --- | --- |
| Speech endpoint config | 1, 6 | `speech_endpoints.py` and `provider_endpoints.py` are the only places endpoint URLs are resolved. Neither lane hardcodes a URL anywhere else. |
| Phone channel capability | 2, 3 | Lane 3 decides AT versus SIP; lane 2 optimises what that channel can actually do. |
| Session identity | 3, 4 | Lane 3 puts the resolved persona on the session; lane 4 reads scope from there instead of from tool arguments. |
| Staff directory | 3, 5 | Lane 5 sources it, lane 3 consumes it, synthetic hubs stand in until it lands. |
| Farmer lead visibility | 4, 6 | A farmer request must surface both in the Booking Agent briefing and in the dashboard. |
| Partner data handling | 4, 5, 6 | The Hello Tractor extract stays out of the repository, RAG and prompts. Profile it outside the tree; only derived aggregates come back in. |

## Critical path

1. Clean `main`.
2. CINECA quota request (lane 1) and the four partner questions including the
   staff directory (lane 5) — all have external lead time and should go out in
   week one. Acreage is the one to press hardest: without an answer, the pooled
   ward demand mechanic has no data behind it.
3. AT versus SIP decision (lane 3) — determines lanes 2 and 3 for the rest of
   the pilot.
4. Identity resolution and the tool-schema change (lanes 3 and 4, together) —
   farmers should not reach the line before this ships.

## Cadence

Lanes 1 and 2, and lanes 3, 4 and 5, need a weekly sync each; lane 6 syncs with
1 on config and with 4 on what the dashboard shows. One shared decision log for
the five open decisions in `PILOT_ARCHITECTURE.md` — they are cross-lane, and
answering them in a private thread is how two lanes end up building against
different answers.
