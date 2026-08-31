"""Pilot-scale synthetic operating data for the Hello Tractor voice agent.

The curated hubs in ``hello_tractor_mock`` are demo-sized: two hubs, six booking
agents, thirteen farmer requests. That is the right size for a scripted walk
through of the twelve tools, and the tests pin those counts.

It is the wrong size for judging whether the agent holds up in Kisumu, where
Hello Tractor runs 150+ agricultural agents. A briefing that lists three farmers
sounds fine; the same briefing over twenty-four farmers is where you find out
whether the agent summarises, prioritises, and keeps a phone call short.

This module expands the curated hubs to that scale without touching them. The
anchors keep their references, names and counts and stay first in every list, so
``HT-MOCK-KSM-001`` still resolves and "I'm Akinyi in Kisumu" still works. The
generated records are appended around them.

Expansion is opt-in, via ``HELLO_TRACTOR_DATA_SCALE=pilot``. Left unset, the
agent sees exactly the curated data it sees today.

Everything here is fabricated. Names are drawn from the naming traditions of
each county so the text-to-speech sounds right in the room, wards are real
administrative wards, and every person carries a "(demo)" suffix. No record
corresponds to a real farmer, a real staff member or a real machine.
"""

from __future__ import annotations

import copy
import random
from typing import Any

# Real administrative wards. The pooling mechanic is ward-level, so using real
# ward names is what makes a demand pool sound like a place rather than a row.
KISUMU_WARDS = [
    "Kajulu", "Kolwa East", "Kolwa Central", "Manyatta B", "Nyalenda A",
    "Nyalenda B", "Kondele", "Migosi", "Railways", "Market Milimani",
    "Shaurimoyo Kaloleni", "Central Kisumu", "Kisumu North", "West Kisumu",
    "North West Kisumu", "South West Kisumu", "West Seme", "Central Seme",
    "East Seme", "North Seme", "East Kano Wawidhi", "Awasi Onjiko", "Ahero",
    "Kabonyo Kanyagwal", "Kobura", "Miwani", "Ombeyi", "Masogo Nyangoma",
    "Chemelil", "Muhoroni Koru", "South East Nyakach", "West Nyakach",
    "North Nyakach", "Central Nyakach", "East Nyakach",
]

BUSIA_WARDS = [
    "Malaba North", "Malaba South", "Malaba Central", "Angurai North",
    "Angurai South", "Angurai East", "Angorom", "Chakol North", "Chakol South",
    "Amukura West", "Amukura East", "Amukura Central", "Nambale Township",
    "Bukhayo North Walatsi", "Bukhayo East", "Bukhayo Central", "Bukhayo West",
    "Mayenje", "Matayos South", "Busibwabo", "Burumba", "Marachi West",
    "Kingandole", "Marachi Central", "Marachi East", "Marachi North",
    "Elugulu", "Namboboto Nambuku", "Nangina", "Agenga Nanguba", "Bwiri",
    "Bunyala Central", "Bunyala North", "Bunyala West", "Bunyala South",
]

# Kisumu is predominantly Luo; Busia is Luhya, Teso and Samia. Getting this
# wrong is the kind of detail a Kisumu hub manager notices in the first minute.
LUO_FEMALE = [
    "Achieng", "Adhiambo", "Akinyi", "Anyango", "Atieno", "Awuor", "Auma",
    "Adoyo", "Aoko", "Apiyo", "Akoth", "Aluoch", "Anyier", "Amollo",
]
LUO_MALE = [
    "Otieno", "Omondi", "Odhiambo", "Ochieng", "Owino", "Onyango", "Okoth",
    "Oduor", "Ouma", "Opiyo", "Odongo", "Okello", "Oyugi", "Obara", "Ogutu",
    "Onyimbo", "Ojwang", "Owuor",
]
WESTERN_FEMALE = [
    "Nanjala", "Naliaka", "Nekesa", "Nasimiyu", "Nafula", "Namono", "Nabwire",
    "Nasambu", "Namukuru", "Akello", "Auma", "Adeya", "Nangira", "Nyongesa",
]
WESTERN_MALE = [
    "Wanjala", "Wekesa", "Barasa", "Wafula", "Simiyu", "Mukhwana", "Wandera",
    "Emojong", "Okiring", "Ojiambo", "Omuse", "Makokha", "Juma", "Were",
    "Ejakait", "Odongo", "Khisa", "Wanyonyi",
]

# Tractors that actually work Kenyan smallholder land.
TRACTOR_MODELS = [
    ("Massey Ferguson 375", ["ploughing", "harrowing", "transport"]),
    ("Massey Ferguson 385", ["ploughing", "harrowing", "ridging"]),
    ("Massey Ferguson 290", ["ploughing", "harrowing"]),
    ("New Holland TT75", ["ploughing", "harrowing", "planting"]),
    ("New Holland TD80", ["ploughing", "planting", "transport"]),
    ("John Deere 5045D", ["ploughing", "harrowing", "harvesting"]),
    ("John Deere 5310", ["ploughing", "planting", "harvesting"]),
    ("Sonalika DI-745", ["ploughing", "harrowing"]),
    ("Farmtrac 60", ["ploughing", "ridging", "transport"]),
    ("Case JX55", ["ploughing", "harrowing", "planting"]),
]

# Late August in the Lake Victoria basin is second-season land preparation:
# ploughing and harrowing peak now, planting follows the first rains.
SERVICE_WEIGHTS = [
    ("ploughing", 46),
    ("harrowing", 24),
    ("planting", 14),
    ("ridging", 7),
    ("transport", 5),
    ("harvesting", 4),
]

STATUS_WEIGHTS = [
    ("awaiting_pool", 30),
    ("awaiting_farmer_confirmation", 22),
    ("awaiting_tractor", 17),
    ("scheduled", 18),
    ("ready_for_dispatch", 13),
]

ISSUE_TEMPLATES = [
    ("high", "Tractor {tractor} broke a plough shear and the {ward} pool is waiting."),
    ("high", "Two farmers in {ward} want to cancel after last week's dispatch slipped."),
    ("urgent", "No planting-capable tractor is free before the rains in {ward}."),
    ("normal", "{ward} pool is ready but the operator has not confirmed the route."),
    ("normal", "Fuel advance for the {ward} dispatch has not come through."),
    ("normal", "Booking agent in {ward} has not reported in for four days."),
    ("high", "Farmer in {ward} disputes the acreage measured on arrival."),
    ("normal", "Repeat request from {ward} was logged twice under different names."),
]

# Hello Tractor's own figure for the Kisumu pilot hub is 150+ agricultural
# agents. Busia is the smaller second hub.
COUNTY_PLANS: dict[str, dict[str, Any]] = {
    "Kisumu": {
        "code": "KSM",
        "wards": KISUMU_WARDS,
        "female_names": LUO_FEMALE,
        "male_names": LUO_MALE,
        "champions": 9,
        "booking_agents": 156,
        "tractors": 24,
        "seed": 4101,
    },
    "Busia": {
        "code": "BSA",
        "wards": BUSIA_WARDS,
        "female_names": WESTERN_FEMALE,
        "male_names": WESTERN_MALE,
        "champions": 5,
        "booking_agents": 68,
        "tractors": 14,
        "seed": 4102,
    },
}


def _weighted(rng: random.Random, weights: list[tuple[str, int]]) -> str:
    values = [value for value, _ in weights]
    counts = [count for _, count in weights]
    return rng.choices(values, weights=counts, k=1)[0]


def _person(rng: random.Random, plan: dict[str, Any], used: set[str]) -> str:
    """A demo person's name, unique within the hub.

    Uniqueness matters more than it looks: staff lookup is a substring match, so
    two agents called Otieno would make role-scoping ambiguous and a caller
    could be shown the wrong worklist.
    """
    pool = plan["female_names"] + plan["male_names"]
    for _ in range(200):
        name = rng.choice(pool)
        if name not in used:
            used.add(name)
            return f"{name} (demo)"
    # Name pool exhausted, which it will be at 156 agents. Fall back to a
    # second name so every staff member still reads as a person.
    while True:
        first = rng.choice(pool)
        second = rng.choice(pool)
        name = f"{first} {second}"
        if first != second and name not in used:
            used.add(name)
            return f"{name} (demo)"


def _acreage(rng: random.Random) -> float:
    """Smallholder-skewed acreage.

    Most plots are one to four acres, with a thin tail of larger holdings. A
    uniform distribution would make every ward pool fill at the same rate and
    hide the mechanic the pilot is meant to demonstrate.
    """
    draw = rng.random()
    if draw < 0.55:
        return round(rng.uniform(0.8, 3.0), 1)
    if draw < 0.85:
        return round(rng.uniform(3.0, 7.0), 1)
    if draw < 0.97:
        return round(rng.uniform(7.0, 18.0), 1)
    return round(rng.uniform(18.0, 45.0), 1)


def _service_offset(rng: random.Random, status: str) -> int:
    """Days from today, shaped by where the request has got to.

    A scheduled job sits close in; a request still gathering pool acreage sits
    further out. A few land in the past, because real worklists carry overdue
    follow-ups and an agent that never has to say "this one has slipped" has
    not been tested.
    """
    if status == "scheduled":
        return rng.randint(1, 9)
    if status == "ready_for_dispatch":
        return rng.randint(1, 6)
    if status == "awaiting_tractor":
        return rng.randint(2, 16)
    if status == "awaiting_farmer_confirmation":
        return rng.choice([-3, -2, -1] + list(range(2, 20)))
    return rng.randint(5, 34)


def _phone(rng: random.Random, index: int) -> str:
    """Masked in the same shape the curated data uses."""
    return f"+254 7XX XXX {index % 1000:03d}"


def _build_requests(
    rng: random.Random,
    plan: dict[str, Any],
    ward: str,
    counter: dict[str, int],
    volume: int,
) -> list[dict[str, Any]]:
    requests = []
    for _ in range(volume):
        counter["request"] += 1
        index = counter["request"]
        status = _weighted(rng, STATUS_WEIGHTS)
        service = _weighted(rng, SERVICE_WEIGHTS)
        first = rng.choice(plan["female_names"] + plan["male_names"])
        request = {
            "reference": f"HT-{plan['code']}-{index:05d}",
            "farmer_name": f"{first} (demo)",
            "phone_number": _phone(rng, index),
            "acreage": _acreage(rng),
            "service": service,
            # Virgin land is the minority and prices at the top of the band.
            "land_condition": "virgin" if rng.random() < 0.18 else "cultivated",
            "service_day_offset": _service_offset(rng, status),
            "status": status,
            "ward": ward,
        }
        # Real operational data has holes in it. A worklist where every record
        # is complete does not exercise the agent's handling of one that isn't.
        if rng.random() < 0.02:
            request["phone_number"] = ""
        requests.append(request)
    return requests


def _booking_agent_volume(rng: random.Random) -> int:
    """Workload is skewed, not uniform.

    A minority of booking agents carry most of the demand, a few are barely
    active. Averaging everyone to twelve requests would make every briefing
    sound the same and hide whether the agent can prioritise.
    """
    draw = rng.random()
    if draw < 0.12:
        return rng.randint(0, 2)
    if draw < 0.62:
        return rng.randint(4, 11)
    if draw < 0.90:
        return rng.randint(12, 20)
    return rng.randint(21, 31)


def _build_tractors(
    rng: random.Random, plan: dict[str, Any], existing: int
) -> list[dict[str, Any]]:
    tractors = []
    for offset in range(plan["tractors"] - existing):
        index = existing + offset + 1
        model, implements = rng.choice(TRACTOR_MODELS)
        # A fleet with nothing in the workshop is a fleet nobody is using.
        draw = rng.random()
        status = "available" if draw < 0.42 else "assigned" if draw < 0.86 else "maintenance"
        tractors.append(
            {
                "tractor_id": f"TR-{plan['code']}-DEMO-{index:02d}",
                "name": f"{model} (demo {index:02d})",
                "status": status,
                "implements": list(implements),
            }
        )
    return tractors


def _build_dispatches(
    rng: random.Random,
    plan: dict[str, Any],
    booking_agents: list[dict[str, Any]],
    tractors: list[dict[str, Any]],
    counter: dict[str, int],
) -> list[dict[str, Any]]:
    """Dispatches are derived from requests, not invented alongside them.

    Every dispatch points at a real request that is scheduled or ready, so a
    Hub Manager reading the schedule and a Booking Agent reading their worklist
    see the same job rather than two unrelated fabrications.
    """
    usable = [tractor for tractor in tractors if tractor["status"] != "maintenance"]
    if not usable:
        return []
    dispatches = []
    for booking_agent in booking_agents:
        for request in booking_agent["requests"]:
            if request["status"] not in {"scheduled", "ready_for_dispatch"}:
                continue
            # Match the implement where possible; a planter cannot plough.
            candidates = [
                tractor for tractor in usable if request["service"] in tractor["implements"]
            ] or usable
            counter["dispatch"] += 1
            dispatches.append(
                {
                    "dispatch_id": f"DSP-{plan['code']}-DEMO-{counter['dispatch']:04d}",
                    "booking_agent_id": booking_agent["staff_id"],
                    "tractor_id": rng.choice(candidates)["tractor_id"],
                    "service_day_offset": max(request["service_day_offset"], 1),
                    "service": request["service"],
                    "acreage": request["acreage"],
                    "status": request["status"],
                }
            )
    return dispatches


def _build_issues(
    rng: random.Random,
    plan: dict[str, Any],
    champions: list[dict[str, Any]],
    tractors: list[dict[str, Any]],
    counter: dict[str, int],
) -> list[dict[str, Any]]:
    issues = []
    for champion in champions:
        for _ in range(rng.randint(0, 3)):
            booking_agent = rng.choice(champion["booking_agents"])
            urgency, template = rng.choice(ISSUE_TEMPLATES)
            counter["issue"] += 1
            issues.append(
                {
                    "issue_id": f"ISS-{plan['code']}-DEMO-{counter['issue']:03d}",
                    "champion_id": champion["staff_id"],
                    "booking_agent_id": booking_agent["staff_id"],
                    "urgency": urgency,
                    "summary": template.format(
                        ward=booking_agent["cluster"].replace(" Cluster", ""),
                        tractor=rng.choice(tractors)["name"] if tractors else "a hub tractor",
                    ),
                }
            )
    return issues


def _top_up_anchor_agents(
    rng: random.Random, plan: dict[str, Any], hub: dict[str, Any], counter: dict[str, int]
) -> None:
    """Give the curated demo agents a realistic caseload too.

    Akinyi is the scripted persona for the Kisumu walkthrough. At pilot scale
    she should not be the one agent in the county with three farmers on her
    list. Her anchor requests stay first and keep their references.
    """
    for champion in hub["champions"]:
        for booking_agent in champion["booking_agents"]:
            if not booking_agent["staff_id"].endswith(("-01", "-02", "-03")):
                continue
            ward = booking_agent["cluster"].replace(" Demo Cluster", "")
            extra = _booking_agent_volume(rng)
            booking_agent["requests"].extend(
                _build_requests(rng, plan, ward, counter, max(extra, 5))
            )


def _expand_hub(hub: dict[str, Any], plan: dict[str, Any]) -> None:
    rng = random.Random(plan["seed"])
    counter = {"request": 0, "dispatch": 100, "issue": 100}

    used_names: set[str] = set()
    for champion in hub["champions"]:
        used_names.add(champion["name"].replace(" (demo)", ""))
        for booking_agent in champion["booking_agents"]:
            used_names.add(booking_agent["name"].replace(" (demo)", ""))
    used_names.add(hub["manager"]["name"].replace(" (demo)", ""))

    _top_up_anchor_agents(rng, plan, hub, counter)

    existing_champions = len(hub["champions"])
    existing_agents = sum(len(c["booking_agents"]) for c in hub["champions"])
    new_champions = max(plan["champions"] - existing_champions, 0)
    new_agents = max(plan["booking_agents"] - existing_agents, 0)
    if new_champions == 0:
        return

    wards = list(plan["wards"])
    rng.shuffle(wards)
    per_champion = new_agents // new_champions

    agent_index = existing_agents
    for champion_offset in range(new_champions):
        champion_index = existing_champions + champion_offset + 1
        booking_agents = []
        # Spread the remainder so team sizes vary the way real ones do.
        team_size = per_champion + (1 if champion_offset < new_agents % new_champions else 0)
        for _ in range(team_size):
            agent_index += 1
            ward = wards[agent_index % len(wards)]
            requests = _build_requests(
                rng, plan, ward, counter, _booking_agent_volume(rng)
            )
            booking_agents.append(
                {
                    "staff_id": f"BA-{plan['code']}-{agent_index:03d}",
                    "name": _person(rng, plan, used_names),
                    "cluster": f"{ward} Cluster",
                    # Acreage already pooled in the ward from earlier weeks,
                    # before this agent's current requests are counted.
                    "existing_pool_acres": round(rng.uniform(0.0, 52.0), 1),
                    "requests": requests,
                }
            )
        hub["champions"].append(
            {
                "staff_id": f"CA-{plan['code']}-{champion_index:02d}",
                "name": _person(rng, plan, used_names),
                "booking_agents": booking_agents,
            }
        )

    hub["tractors"].extend(_build_tractors(rng, plan, len(hub["tractors"])))

    generated_agents = [
        booking_agent
        for champion in hub["champions"][existing_champions:]
        for booking_agent in champion["booking_agents"]
    ]
    hub["dispatches"].extend(
        _build_dispatches(rng, plan, generated_agents, hub["tractors"], counter)
    )
    hub["issues"].extend(
        _build_issues(rng, plan, hub["champions"][existing_champions:], hub["tractors"], counter)
    )


GENERATED_MARKER = "_pilot_scale_generated"


def expand(anchor_hubs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Return pilot-scale hubs built around the curated anchors.

    Deterministic: the same input always produces the same output, so a demo
    that is run twice tells the same story both times.

    Idempotent: expanding already-expanded hubs returns them unchanged. Without
    this, importing the module twice through different paths silently doubles
    every count, which reads as a plausible dataset right up until the totals
    stop reconciling.
    """
    hubs = copy.deepcopy(anchor_hubs)
    for county, plan in COUNTY_PLANS.items():
        hub = hubs.get(county)
        if hub is None or hub.get(GENERATED_MARKER):
            continue
        _expand_hub(hub, plan)
        hub[GENERATED_MARKER] = True
    return hubs


def summarise(hubs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Counts for eyeballing what the generator produced."""
    summary: dict[str, Any] = {}
    for county, hub in hubs.items():
        agents = [
            booking_agent
            for champion in hub["champions"]
            for booking_agent in champion["booking_agents"]
        ]
        requests = [request for agent in agents for request in agent["requests"]]
        statuses: dict[str, int] = {}
        services: dict[str, int] = {}
        for request in requests:
            statuses[request["status"]] = statuses.get(request["status"], 0) + 1
            services[request["service"]] = services.get(request["service"], 0) + 1
        acres = [request["acreage"] for request in requests]
        summary[county] = {
            "champion_agents": len(hub["champions"]),
            "booking_agents": len(agents),
            "farmer_requests": len(requests),
            "total_acres": round(sum(acres), 1),
            "median_acreage": round(sorted(acres)[len(acres) // 2], 1) if acres else 0.0,
            "tractors": len(hub["tractors"]),
            "dispatches": len(hub["dispatches"]),
            "issues": len(hub["issues"]),
            "overdue_requests": sum(r["service_day_offset"] < 0 for r in requests),
            "missing_phone": sum(not r["phone_number"] for r in requests),
            "by_status": dict(sorted(statuses.items(), key=lambda kv: -kv[1])),
            "by_service": dict(sorted(services.items(), key=lambda kv: -kv[1])),
        }
    return summary


if __name__ == "__main__":  # pragma: no cover - manual inspection helper
    import json

    from app.services.hello_tractor_mock import PILOT_HUBS

    # expand() is idempotent, so this prints the same figures whether or not
    # HELLO_TRACTOR_DATA_SCALE=pilot is already set in the environment.
    print(json.dumps(summarise(expand(PILOT_HUBS)), indent=2))
