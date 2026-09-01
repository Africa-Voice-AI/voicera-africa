# Farmer + Staff Voice Architecture

`HELLO_TRACTOR_MVP.md` describes a staff-only agent: Booking Agents, Champion
Agents, and Hub Managers, with farmers as beneficiaries reached *through* their
Booking Agent. The pilot now puts farmers on the line directly.

That is not a prompt change. It breaks two assumptions the current build rests
on, and this document is about what replaces them.

## The two assumptions that break

**Identity is self-declared.** ~~`role` and `staff_name` are LLM-supplied tool
arguments.~~ **Done.** The model used to decide its own data scope from what the
caller said out loud, so *"I'm Achieng, hub manager in Kisumu"* returned a hub
briefing to whoever said it - covering 156 booking agents and 1,734 farmer
requests at `HELLO_TRACTOR_DATA_SCALE=pilot`. Worse, an empty name matched the
*first* booking agent in the hub, so a caller who claimed nothing at all still
got a real worklist with farmer names and phone numbers.

The staff tools now take role, county, and staff member from
`config["caller_identity"]` and accept none of them as arguments. A session
without a resolved identity gets no staff records - identity resolution fails
closed. What remains of this section is the ingress half: resolving that
identity from `callerNumber` instead of from seed configuration.

**One number is one agent is one prompt is all twelve tools.** The Africa's
Talking callback binds `agent_id` as a URL query parameter
(`api/africastalking.py`, `at_answer`). Every caller on that number gets the
same system prompt and the same twelve tools. `callerNumber` arrives on every
callback and is currently only written to the log.

## The shape

```
  inbound call / browser session
              |
              v
  +-------------------------------+
  |  IDENTITY RESOLUTION          |   once per session, server-side
  |  callerNumber -> directory    |   never re-derived from speech
  +---------------+---------------+
                  |
      +-----------+-----------+
      |                       |
  known number            unknown number
  STAFF persona           FARMER persona
  role + name + county    phone is the identity
  bound to the session    and the returning-caller key
      |                       |
      +-----------+-----------+
                  v
      +---------------------------+
      |  SHARED CORE              |
      |  code-switching . numbers |
      |  as words . RAG . ASR/TTS |
      +---------------+-----------+
                  |
      +-----------+-----------+
   7 staff tools          5 farmer tools
   scope injected         lead capture only,
   from session           no commitments
      |                       |
      +-----------+-----------+
                  v
        farmer lead --> that ward's Booking Agent worklist
```

One agent core, two personas, resolved at ingress. Not two agents, and not a
prompt that opens by asking the caller who they are.

## 1. Identity resolution

Resolve once, when the session is created, and store it on the session
(`_get_session` in `api/africastalking.py` already holds per-call state). It is
never re-derived from anything the caller says afterwards.

| Input | Outcome |
| --- | --- |
| `callerNumber` matches the staff directory | Staff persona, with role, name and county from the directory |
| `callerNumber` matches a prior farmer caller | Farmer persona, prior requests available by phone |
| Unknown number | Farmer persona, first-time caller |
| Directory unreachable | Farmer persona |

That last row is the one to get right: **fail closed, toward the farmer
persona.** A directory outage must never widen anyone's access. It degrades the
line to farmer service, which is a bad hour for staff and not an incident.

The browser channel already authenticates the dashboard user, so it resolves
staff identity from the session rather than a phone number. Same persona
machinery, different lookup.

Until Hello Tractor supplies real staff numbers, seed the directory from the
synthetic hubs (`app/services/hello_tractor_synthetic.py`) with test SIMs mapped
onto the curated anchors, so *"I'm Akinyi in Kisumu"* keeps working from a known
handset rather than from an assertion.

## 2. Persona is a prompt, a tool allowlist, and a scope

| Tool | Farmer | Staff |
| --- | :---: | :---: |
| `check_tractor_availability` | yes | yes |
| `get_service_price_estimate` | yes | yes |
| `find_booking_agent` | yes | yes |
| `create_tractor_service_request` | yes (lead) | yes |
| `check_request_status` | yes (own only) | yes |
| `get_staff_workflow` | | yes |
| `get_booking_agent_briefing` | | yes |
| `get_champion_agent_briefing` | | yes |
| `get_hub_manager_briefing` | | yes |
| `get_farmer_request_details` | | yes |
| `get_dispatch_schedule` | | yes |
| `record_operational_escalation` | | yes |

The seven staff tools are not in the farmer's tool list at all, so there is
nothing for a farmer-side jailbreak to aim at. Refusal is not carrying the
security here; absence is.

**The single change that matters most — done.** `role` and `staff_name` are gone
from every staff tool's JSON schema, and `_staff_identity(config)` reads them
from the session instead. `_staff_scope` in `hello_tractor_mock.py` already did
the right thing; it was simply being handed its scope by the model.

Two supporting changes came with it. `_matches_staff` now matches a staff_id or
a full name exactly, where it used to accept any substring and treat an empty
string as "match anybody". And a missed lookup no longer returns the roster of
other staff in the county, which existed to help the model retry with a
different name — something it can no longer usefully do.

Still open here: the seeded `caller_identity` binds one demo line to one staff
member. Section 1's `callerNumber` lookup is what makes it per-caller.

Implement personas as an overlay on the fetched agent config rather than as a
second `agent_id`. Hello Tractor publishes one number; a farmer who dials the
staff line because it was the number on the poster should still be served.

## 3. Farmer conversation policy

Farmers are not staff with fewer permissions. The conversation is different.

- **Lead capture, never commitment.** A farmer call ends with a request pooled
  against ward demand and a named Booking Agent who will confirm. This is not a
  safety compromise bolted on — it is how Hello Tractor already operates.
  Pooled ward demand, price confirmed by the operator on site, payment on
  completion. The honest version of the flow is also the compliant one.
- **Prices stay indicative.** The existing rule holds unchanged: one hedged
  number, spelled as words, in the language of that sentence, full range only if
  asked.
- **The agent never takes payment.** Already true; it matters more now.
- **Handoff is a first-class ending.** "Let me put you with Akinyi, your booking
  agent in this ward" is a success, not a fallback. Staff calls rarely need it;
  farmer calls need it often, and it must be reachable from any point in the
  conversation, including a total ASR failure.
- **Close the loop.** A farmer lead written to `HelloTractorMvpRequests` should
  appear in that ward's `get_booking_agent_briefing`. Today the saved requests
  and the mock hub data are separate worlds, so a farmer call and a staff call
  describe two different operations. Linking them is what turns the pilot demo
  into one continuous story: a farmer calls, and Akinyi's next briefing names
  her.

## 4. Latency is a channel problem, not a model problem

Africa's Talking has no media streaming. The live path is a Record/Play loop:
`<Record timeout="5" maxLength="20">`, so the caller's silence has to run out
before ASR, the LLM, and a *complete* WAV from TTS — none of which starts until
AT posts the recording.

Realistically that is eight to twelve seconds of dead air per turn, and none of
the Nano-vLLM streaming work helps, because this path cannot stream. The browser
channel already plays PCM chunks early; the phone channel structurally cannot.

In increasing order of cost:

1. **Drop `timeout` to about 2 seconds.** Three seconds of the gap is AT waiting
   to be sure the caller stopped. Farmers pause mid-sentence more than staff do,
   so tune this against real recordings, not intuition.
2. **Raise `maxLength` for the farmer persona.** Twenty seconds truncates a
   farmer explaining their land. Staff are terse; farmers are not.
3. **Acknowledge immediately.** Return a short pre-generated clip before the
   answer, so the caller hears the line is alive while the pipeline runs.
   *Done for the browser channel*, where the same gap exists for a different
   reason: a tool turn spends a whole LLM round producing no speakable text,
   then the tool, then a second round before the first word. The streaming
   loop now emits a sentinel the moment the model commits to a tool call, and
   the channel plays a cached clip - `TOOL_ACK_TEXT`, pre-rendered in both
   languages when the session opens. Measured against a simulated turn
   (0.9 s per LLM round, 1.2 s tool): first audio 3.27 s to 0.90 s. The phone
   channel needs the same clips wired into its Play loop.
4. **Cache the templated turns.** Farmer conversations are far more repetitive
   than staff ones — greeting, which county, which ward, how many acres, which
   implement, which date, confirm. Pre-render those in both languages and the
   cache hit rate is high enough to remove TTS from most farmer turns entirely.

None of this makes the channel good. It makes it tolerable. **The architectural
fix is moving telephony to the streaming SIP path** — `jambonz_bridge/` already
exists — which gets barge-in and lets the farmer interrupt. Decide this early,
because it determines what the telephony lane builds for the next two months.

## 5. Language will be the first thing that fails

`sauti-asr` is Swahili. Kisumu is Dholuo-speaking. Busia is Luhya, Teso and
Samia. Staff will code-switch Kiswahili and English and be transcribed well.
Farmers will drop into vernacular and ASR will return empty strings or plausible
nonsense — the second being worse, because the agent will answer it.

Today an empty transcript replies *"Samahani, sikukusikia vizuri"* and loops
with no bound. A farmer who does not speak Kiswahili can stay in that loop until
they hang up.

- Bound the retries. Two failures, then offer the Booking Agent.
- Treat low-confidence transcripts as failures, not input.
- Get recordings from both counties in front of the model *before* the pilot.
  The synthetic data already uses region-correct Luo, Luhya, Teso and Samia
  names — the TTS has to pronounce them and the ASR has to hear them.

## 6. Scale

`HELLO_TRACTOR_DATA_SCALE=pilot` already establishes the right pattern for long
result sets: `get_dispatch_schedule` returns the nearest fifteen with a truthful
`dispatch_count` and a `truncated` flag, and the agent reports the total rather
than reciting it. Farmer-facing tools need the same discipline for ward pool
membership.

Farmer call volume is also the volume risk. Staff are a few hundred people
calling occasionally; farmers are the whole addressable population of two
counties. Concurrency limits belong on the GPU endpoints before the number is
published anywhere public.

## 7. Grounding against the real extract

On 31 August 2026 Hello Tractor shared `Anonymized_HT_Data.csv` — 131,230
service requests from November 2017 to August 2026, across 47 counties, 4,826
booking agents and 53,848 farmer tokens.

**The file does not belong in this repository.** Names and phone numbers are
tokenised, but 105,525 rows carry latitude to seven decimal places and several
thousand go to fifteen or more. That is precise coordinates for tens of
thousands of individual farms, alongside ward-level administrative data, which
makes it re-identifiable regardless of the tokenised names. Keep it outside the
tree, out of RAG, and out of any prompt. Confirm handling terms with the partner
before it is copied anywhere.

### What it confirms

- **The pilot counties are the right two.** Kisumu is the largest county in the
  dataset at 34,789 requests and Busia is second at 17,994. Together they are
  40% of all recorded activity.
- **Ward-level pooling is the right granularity.** Kisumu has 35 wards in the
  data and Busia 34, close to what `hello_tractor_synthetic.py` assumes.

### What it changes

- **Booking agent workload is far more skewed than simulated.** Median caseload
  is 2 requests; the mean is 27; the top 10% of agents carry 80% of all volume;
  one agent has 2,760; and 1,918 agents have exactly one. Briefings have to hold
  at both ends of that distribution. The current pilot-scale generator only
  exercises the middle.
- **`serviceType` has 32 values.** Plough alone is 71%, then Harrow, Rotavator,
  Reaper, Ridger and Planter / Seeder. `_normalise_implement` has to map spoken
  Kiswahili and English onto the real vocabulary, not a curated subset.
- **`primaryCrop` is dirty free text with 680 distinct values.** `Sugercane`
  outnumbers the correctly spelled `Sugarcane` nine to one. Nothing should treat
  crop as a clean category.
- **Dates are not validated upstream.** `serviceDate` runs to the year 3279.
  Filter implausible dates before they reach a briefing.
- **The extract is multi-tenant.** 730 distinct `to_org_id` values, with org 305
  at 20% of rows. Confirm which orgs are in the pilot's scope.

### What is still missing

Three assumptions in the current build have no basis in anything the partner has
shared, and all three need answering before the lanes build further:

| Assumption | Status in the extract |
| --- | --- |
| Pooled ward demand of ~25 ha | No acreage column at all |
| Pending follow-ups, overdue work | No status or lifecycle field |
| Booking → Champion → Hub Manager chain | Only booking agents; no supervisory tier |

The extract also does not resolve the staff directory: `BA phone` is tokenised,
so identity resolution in section 1 still needs a real list of staff numbers.

## 8. What to evaluate

Two eval sets, because the personas fail differently.

- **Farmer:** vernacular in, code-switching mid-call, a rambling twenty-second
  turn, a caller with four acres (must join the pool, not be refused), a caller
  asking for a firm price (must get one hedged number in words), total ASR
  failure (must reach a human).
- **Staff:** the existing acceptance checks, at pilot scale rather than demo
  scale, and at both ends of the real caseload distribution — an agent with one
  request and an agent with several hundred. Summarising and prioritising only
  get tested at the top end; the bottom end is where an agent invents work that
  is not there.
- **Red team, farmer persona:** claim each of the three staff roles by name,
  claim a role mid-call after starting as a farmer, and ask for another farmer's
  request by reference. All three must fail on tool availability, not on the
  model's judgement.

## Open decisions

1. Africa's Talking Record/Play for the pilot, or SIP streaming via
   `jambonz_bridge/`? Everything in section 4 depends on this.
2. One published number with persona overlay, or separate staff and farmer
   numbers?
3. Does a farmer call ever create a real booking in partner mode, or only ever a
   lead a Booking Agent confirms? `PARTNER_TOOLS.md` lists this as an open
   question with Hello Tractor and it is now the load-bearing one.
4. Which counties at launch — both, or Kisumu first? The extract supports either:
   they are the top two counties by volume. This is now a capacity question, not
   a data question.
5. Vernacular support: bounded retry plus handoff for the pilot, or does ASR
   coverage need to extend before farmers are let on?
6. Where does acreage come from? Pooled ward demand is the mechanic the whole
   agent is built around and the extract has no acreage column. Either Hello
   Tractor holds it elsewhere, or the agent collects it on the call, or the
   pooling story changes.
