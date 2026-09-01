# Synthetic Pilot Data — Developer Guide

How to generate and maintain pilot-scale operating data for the Hello Tractor
voice agent, so the pilot is not blocked on Hello Tractor's data-sharing review.

**The one rule:** this data is a stand-in for a partner dataset we do not have
yet. It exists so we can build and rehearse against realistic volume. It is
never presented to anyone as real Hello Tractor data, and every generated person
carries a `(demo)` suffix so a screenshot cannot be mistaken for production.

---

## 1. What exists today

| File | Role |
| --- | --- |
| `voicera_backend/app/services/hello_tractor_mock.py` | Curated hubs (`PILOT_HUBS`) and the accessor functions the twelve agent tools call |
| `voicera_backend/app/services/hello_tractor_synthetic.py` | The generator: `expand()`, `summarise()`, and the tuning tables |
| `voicera_backend/app/services/agent_tools.py` | `DEMO_COUNTIES` — which counties the agent claims to cover at all |
| `voicera_backend/tests/test_hello_tractor_mvp.py` | 50 tests, pinned to the curated counts |

Expansion is opt-in. Unset, the agent sees only the curated hubs.

```bash
export HELLO_TRACTOR_DATA_SCALE=pilot
```

Current output:

| | Kisumu | Busia |
| --- | --- | --- |
| Champion Agents | 9 | 5 |
| Booking Agents | 156 | 68 |
| Farmer requests | 1,734 | 742 |
| Tractors | 24 | 14 |
| Dispatches | 542 | 216 |
| Median acreage | 2.8 | 2.8 |

156 is not arbitrary — Hello Tractor's own figure for the Kisumu pilot hub is
150+ agricultural agents.

---

## 2. Run it

From `voicera_backend/`:

```bash
python -m app.services.hello_tractor_synthetic
```

Prints per-county counts, status and service distributions, median acreage,
overdue requests and missing phone numbers. Run this after every change to the
generator — it is the fastest way to see that you have not skewed a
distribution into nonsense.

Exercise a role end to end:

```bash
HELLO_TRACTOR_DATA_SCALE=pilot python -m scripts.preview_hello_tractor_mock --county Kisumu --role hub_manager
```

---

## 3. Five invariants. Do not break these.

These are not style preferences. Each one has already cost something or will.

**I1 — The curated anchors are load-bearing.** `HT-MOCK-KSM-001`, Akinyi,
Wekesa, Achieng and the rest are referenced by the test suite, by
`HELLO_TRACTOR_MVP.md`, and by the scripted demo conversations we run in front
of partners. The generator appends around them and never renumbers, renames or
reorders them. They stay first in every list so substring staff lookup still
resolves to the intended person.

**I2 — Tests stay green with the flag unset.** The suite hard-asserts
`booking_agent_count == 3`, `tractor_count == 3`, exact pooled acreages. That is
why expansion is opt-in rather than the default. Run
`python -m unittest tests.test_hello_tractor_mvp` with no environment variable
before every commit; all 50 must pass.

**I3 — Deterministic and idempotent.** Every generator draws from
`random.Random(plan["seed"])`, never module-level `random`. A demo run twice
must tell the same story, or a partner watching two takes sees a system that
drifts. `expand()` marks hubs with `GENERATED_MARKER` and skips already-expanded
input — without that guard, a double import silently doubles every count, which
reads as a plausible dataset right up until the totals stop reconciling.

**I4 — Every person carries `(demo)`.** Staff, farmers, tractors. No exceptions.

**I5 — Derive, do not invent twice.** Dispatches are built *from* requests that
are already `scheduled` or `ready_for_dispatch`, with an implement the tractor
actually supports. If you generate dispatches independently, a Hub Manager's
schedule and a Booking Agent's worklist will describe different jobs, and the
first person to cross-check them stops believing the whole demo.

---

## 4. What makes synthetic operational data credible

Volume is the easy part. These are the things that decide whether an operations
person believes what they are looking at. Apply them to anything new you add.

**Real place names.** All 35 Kisumu and 35 Busia administrative wards are in
`KISUMU_WARDS` / `BUSIA_WARDS`. Pooling is a ward-level mechanic, so a demand
pool has to sound like a place. Invented ward names are the fastest way to lose
a room.

**Region-correct personal names.** Luo in Kisumu (`LUO_FEMALE`, `LUO_MALE`),
Luhya, Teso and Samia in Busia (`WESTERN_FEMALE`, `WESTERN_MALE`). This is the
first thing a Kisumu hub manager notices, and the agent says these names out
loud. If you add a county, research its naming traditions before you add a name
pool — Narok is Maasai, Nakuru is mixed Kikuyu and Kalenjin.

**Distributions, not averages.** `_acreage()` is smallholder-skewed: median 2.8
acres with a thin tail to 45. Uniform acreage would fill every ward pool at the
same rate and hide the single mechanic the pilot exists to demonstrate.
`_booking_agent_volume()` is skewed the same way — some agents carry 31
requests, some carry 2. Give everyone twelve and every briefing sounds
identical, which tells you nothing about whether the agent can prioritise.

**Seasonality.** Late August in the Lake Victoria basin is second-season land
preparation, so `SERVICE_WEIGHTS` puts ploughing and harrowing on top and
`_service_offset()` clusters dates into the coming weeks. Flat demand across the
year is a tell.

**Internal consistency.** See I5. Also: a tractor in `maintenance` never appears
on a dispatch; a planting job goes to a tractor whose `implements` include
planting.

**Deliberate mess.** Roughly 75 overdue follow-ups and 52 missing phone numbers
across the two counties. Real operational data has holes. An agent that never
has to say "this one has slipped" or handle a farmer it cannot phone has not
been tested on anything.

**Uniqueness where lookup depends on it.** `_person()` guarantees unique staff
names within a hub, falling back to two-part names when the pool is exhausted at
156 agents. Staff lookup is a substring match — two agents called Otieno make
role-scoping ambiguous and can show a caller the wrong worklist.

---

## 5. How to extend

### 5a. Add a county hub (Narok, Nakuru)

Three edits, in this order.

1. **Confirm coverage.** `DEMO_COUNTIES` in `agent_tools.py` already lists
   Nakuru, Narok, Uasin Gishu, Kiambu and Machakos. Availability and pricing
   already answer for these; what they lack is a hub, so briefings return
   `no_mock_hub_for_county`.

2. **Add a curated anchor hub** to `PILOT_HUBS` in `hello_tractor_mock.py`.
   Copy the Busia block's shape: `hub_id`, `hub_name`, `manager`, at least one
   champion with one booking agent and two or three farmer requests, plus
   `tractors`, `dispatches` and `issues`. `expand()` only touches counties that
   already have an anchor hub — this is deliberate, so a county cannot appear in
   the agent by accident.

3. **Add a `COUNTY_PLANS` entry** in `hello_tractor_synthetic.py`:

```python
"Narok": {
    "code": "NRK",
    "wards": NAROK_WARDS,          # real administrative wards
    "female_names": MAASAI_FEMALE, # research the region first
    "male_names": MAASAI_MALE,
    "champions": 4,
    "booking_agents": 45,
    "tractors": 11,
    "seed": 4103,                  # unique, never reused
},
```

Then run the summary and the preview script for all three roles.

### 5b. Add a field to farmer requests

Add it in `_build_requests()`, then decide whether it should surface: the agent
only sees what `_request_summary()` in `hello_tractor_mock.py` returns. Add it
to the curated anchor requests too, or anchor records will be missing a field
the generated ones have — the kind of inconsistency that surfaces as a
`KeyError` three weeks later.

### 5c. Change the scale

Edit `champions`, `booking_agents` and `tractors` in `COUNTY_PLANS`. Request
volume follows from `_booking_agent_volume()` and is not set directly. Re-run
the summary and sanity-check the ratio of tractors to pending acreage — a fleet
that could never service the demand is as unconvincing as one with nothing to do.

---

## 6. Payload discipline

Scale changes what a tool should return. A Hub Manager's dispatch schedule is
542 rows in Kisumu; recited into a phone call it is useless, and shipped into
the model's context it is wasteful.

Every list a briefing returns is capped the same way, through one `_capped()`
helper: the rows themselves plus `<key>_total`, `<key>_shown`, and
`<key>_truncated`. The agent says "you have 542 this week, the nearest are…"
rather than reading all of them.

| List | Cap |
| --- | --- |
| `dispatch_schedule().dispatches` | `MAX_DISPATCH_ROWS` (15) |
| `booking_agent_briefing().farmer_worklist` | `MAX_WORKLIST_ROWS` (10) |
| `champion_agent_briefing().booking_agents` | `MAX_TEAM_ROWS` (10) |
| `hub_manager_briefing().champion_agents` | `MAX_TEAM_ROWS` (10) |
| `hub_manager_briefing().fleet` | `MAX_FLEET_ROWS` (10) |
| `outstanding_issues` (both briefings) | `MAX_ISSUE_ROWS` (5) |

Capped lists are sorted worst-first, so the ten a champion sees are the ten
whose pools are furthest from dispatch rather than the first ten in the hub.

At pilot scale this takes the busiest booking agent's briefing from 12,490
characters to 4,636, and the busiest champion's from 7,652 to 4,139.

**Watch this as you scale.** The caps are row counts, not byte budgets. If a
single row grows - more fields per farmer request, longer status text - the
totals stay honest but the payload creeps back up. Re-measure rather than
assuming the cap still holds the size down.

---

## 7. Before you ship

```bash
cd voicera_backend

# 1. Curated behaviour is unchanged — all 50 must pass.
python -m unittest tests.test_hello_tractor_mvp

# 2. Distributions still look like farming.
HELLO_TRACTOR_DATA_SCALE=pilot python -m app.services.hello_tractor_synthetic

# 3. Determinism — identical output twice.
HELLO_TRACTOR_DATA_SCALE=pilot python -m app.services.hello_tractor_synthetic > /tmp/a.json
HELLO_TRACTOR_DATA_SCALE=pilot python -m app.services.hello_tractor_synthetic > /tmp/b.json
diff /tmp/a.json /tmp/b.json && echo "deterministic"

# 4. The scripted personas still work.
HELLO_TRACTOR_DATA_SCALE=pilot python -m scripts.preview_hello_tractor_mock \
  --county Kisumu --role booking_agent --staff-name Akinyi
```

Then read one generated briefing end to end and ask an honest question: would a
Kisumu hub manager believe this? Check the names against the county, the wards
against the map, the acreages against smallholder reality, and whether the
priority action makes operational sense.

---

## 8. What this deliberately does not do

- **No accuracy validation.** Synthetic data proves the agent handles realistic
  volume and shape. It cannot tell us the agent is right about Hello Tractor's
  actual operations. That still needs their data.
- **No write-back.** Requests and escalations the agent creates still land in
  `HelloTractorMvpRequests` / `HelloTractorMvpEscalations` with demo statuses.
- **Not a load test.** Generation is in-memory at import. If you need
  concurrency numbers, that is a separate exercise.

---

## 9. When Hello Tractor's data arrives

The generator is scaffolding and should come down. The target is the API path in
`deploy/VoicERA_HelloTractor_Pilot_Data_Access.pdf`: the accessor functions in
`hello_tractor_mock.py` are the seam. Replace their bodies with calls to Hello
Tractor's endpoints, keep the return shapes identical, and the twelve tools and
the agent prompt do not change.

Keep the curated anchors and the test suite. They become the fixtures that prove
the real integration returns what the agent expects.
