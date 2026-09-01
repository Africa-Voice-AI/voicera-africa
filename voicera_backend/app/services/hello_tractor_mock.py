from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any


POOL_THRESHOLD_ACRES = 61.8

# A Hub Manager's dispatch schedule covers every booking agent in the county.
# At demo scale that is three rows; at pilot scale it is several hundred, which
# is both unreadable on a phone call and wasteful in the model's context. The
# count stays truthful either way, so the agent can say "you have 214 dispatches
# this week, the nearest fifteen are" rather than reciting all of them.
MAX_DISPATCH_ROWS = 15

# The same reasoning applies to every list a briefing returns. A booking agent
# with 31 open requests, or a champion with 22 booking agents under them, is a
# normal pilot-scale caller, and the full list is both unreadable on a call and
# thousands of tokens of context spent to produce two spoken sentences. Each
# capped list keeps a truthful total alongside it so the agent can say "you have
# thirty-one open requests, the nearest ten are" rather than reciting them.
MAX_WORKLIST_ROWS = 10
MAX_TEAM_ROWS = 10
MAX_FLEET_ROWS = 10
MAX_ISSUE_ROWS = 5

PILOT_HUBS: dict[str, dict[str, Any]] = {
    "Kisumu": {
        "hub_id": "HT-MOCK-HUB-KSM",
        "hub_name": "Kisumu Lakeside Demo Hub",
        "manager": {"staff_id": "HM-KSM-DEMO", "name": "Achieng (demo)"},
        "champions": [
            {
                "staff_id": "CA-KSM-01",
                "name": "Otieno (demo)",
                "booking_agents": [
                    {
                        "staff_id": "BA-KSM-01",
                        "name": "Akinyi (demo)",
                        "cluster": "Kisumu Lakeside Demo Cluster",
                        "existing_pool_acres": 48.0,
                        "requests": [
                            {
                                "reference": "HT-MOCK-KSM-001",
                                "farmer_name": "Amina (demo)",
                                "phone_number": "+254 7XX XXX 001",
                                "acreage": 4.0,
                                "service": "ploughing",
                                "land_condition": "cultivated",
                                "service_day_offset": 1,
                                "status": "awaiting_farmer_confirmation",
                            },
                            {
                                "reference": "HT-MOCK-KSM-002",
                                "farmer_name": "Juma (demo)",
                                "phone_number": "+254 7XX XXX 002",
                                "acreage": 6.5,
                                "service": "ploughing",
                                "land_condition": "virgin",
                                "service_day_offset": 2,
                                "status": "awaiting_pool",
                            },
                            {
                                "reference": "HT-MOCK-KSM-003",
                                "farmer_name": "Mercy (demo)",
                                "phone_number": "+254 7XX XXX 003",
                                "acreage": 3.5,
                                "service": "harrowing",
                                "land_condition": "cultivated",
                                "service_day_offset": 3,
                                "status": "scheduled",
                            },
                        ],
                    },
                    {
                        "staff_id": "BA-KSM-02",
                        "name": "Omondi (demo)",
                        "cluster": "Kisumu Plains Demo Cluster",
                        "existing_pool_acres": 36.0,
                        "requests": [
                            {
                                "reference": "HT-MOCK-KSM-004",
                                "farmer_name": "Atieno (demo)",
                                "phone_number": "+254 7XX XXX 004",
                                "acreage": 8.0,
                                "service": "planting",
                                "land_condition": "cultivated",
                                "service_day_offset": 2,
                                "status": "awaiting_tractor",
                            },
                            {
                                "reference": "HT-MOCK-KSM-005",
                                "farmer_name": "Ouma (demo)",
                                "phone_number": "+254 7XX XXX 005",
                                "acreage": 5.0,
                                "service": "ploughing",
                                "land_condition": "cultivated",
                                "service_day_offset": 4,
                                "status": "awaiting_pool",
                            },
                        ],
                    },
                ],
            },
            {
                "staff_id": "CA-KSM-02",
                "name": "Adhiambo (demo)",
                "booking_agents": [
                    {
                        "staff_id": "BA-KSM-03",
                        "name": "Odhiambo (demo)",
                        "cluster": "Kisumu Hills Demo Cluster",
                        "existing_pool_acres": 56.0,
                        "requests": [
                            {
                                "reference": "HT-MOCK-KSM-006",
                                "farmer_name": "Nyambura (demo)",
                                "phone_number": "+254 7XX XXX 006",
                                "acreage": 7.0,
                                "service": "ploughing",
                                "land_condition": "cultivated",
                                "service_day_offset": 1,
                                "status": "ready_for_dispatch",
                            },
                            {
                                "reference": "HT-MOCK-KSM-007",
                                "farmer_name": "Baraka (demo)",
                                "phone_number": "+254 7XX XXX 007",
                                "acreage": 3.0,
                                "service": "harvesting",
                                "land_condition": "cultivated",
                                "service_day_offset": 5,
                                "status": "scheduled",
                            },
                        ],
                    }
                ],
            },
        ],
        "tractors": [
            {
                "tractor_id": "TR-KSM-DEMO-01",
                "name": "Massey Ferguson Demo One",
                "status": "available",
                "implements": ["ploughing", "harrowing"],
            },
            {
                "tractor_id": "TR-KSM-DEMO-02",
                "name": "New Holland Demo Two",
                "status": "assigned",
                "implements": ["planting", "ploughing"],
            },
            {
                "tractor_id": "TR-KSM-DEMO-03",
                "name": "John Deere Demo Three",
                "status": "maintenance",
                "implements": ["harvesting", "ploughing"],
            },
        ],
        "dispatches": [
            {
                "dispatch_id": "DSP-KSM-DEMO-01",
                "booking_agent_id": "BA-KSM-01",
                "tractor_id": "TR-KSM-DEMO-02",
                "service_day_offset": 3,
                "service": "harrowing",
                "acreage": 3.5,
                "status": "scheduled",
            },
            {
                "dispatch_id": "DSP-KSM-DEMO-02",
                "booking_agent_id": "BA-KSM-03",
                "tractor_id": "TR-KSM-DEMO-01",
                "service_day_offset": 1,
                "service": "ploughing",
                "acreage": 7.0,
                "status": "ready_for_dispatch",
            },
        ],
        "issues": [
            {
                "issue_id": "ISS-KSM-DEMO-01",
                "champion_id": "CA-KSM-01",
                "booking_agent_id": "BA-KSM-02",
                "urgency": "high",
                "summary": "Planting request needs a tractor with the correct implement.",
            },
            {
                "issue_id": "ISS-KSM-DEMO-02",
                "champion_id": "CA-KSM-02",
                "booking_agent_id": "BA-KSM-03",
                "urgency": "normal",
                "summary": "A ready demand pool needs dispatch confirmation.",
            },
        ],
    },
    "Busia": {
        "hub_id": "HT-MOCK-HUB-BSA",
        "hub_name": "Busia Borderlands Demo Hub",
        "manager": {"staff_id": "HM-BSA-DEMO", "name": "Nanjala (demo)"},
        "champions": [
            {
                "staff_id": "CA-BSA-01",
                "name": "Wekesa (demo)",
                "booking_agents": [
                    {
                        "staff_id": "BA-BSA-01",
                        "name": "Wanjala (demo)",
                        "cluster": "Busia Central Demo Cluster",
                        "existing_pool_acres": 52.0,
                        "requests": [
                            {
                                "reference": "HT-MOCK-BSA-001",
                                "farmer_name": "Auma (demo)",
                                "phone_number": "+254 7XX XXX 101",
                                "acreage": 6.0,
                                "service": "ploughing",
                                "land_condition": "cultivated",
                                "service_day_offset": 1,
                                "status": "ready_for_dispatch",
                            },
                            {
                                "reference": "HT-MOCK-BSA-002",
                                "farmer_name": "Wafula (demo)",
                                "phone_number": "+254 7XX XXX 102",
                                "acreage": 4.5,
                                "service": "planting",
                                "land_condition": "cultivated",
                                "service_day_offset": 3,
                                "status": "awaiting_farmer_confirmation",
                            },
                        ],
                    },
                    {
                        "staff_id": "BA-BSA-02",
                        "name": "Atieno (demo)",
                        "cluster": "Busia Riverside Demo Cluster",
                        "existing_pool_acres": 39.0,
                        "requests": [
                            {
                                "reference": "HT-MOCK-BSA-003",
                                "farmer_name": "Namatsi (demo)",
                                "phone_number": "+254 7XX XXX 103",
                                "acreage": 9.0,
                                "service": "harrowing",
                                "land_condition": "cultivated",
                                "service_day_offset": 2,
                                "status": "scheduled",
                            },
                            {
                                "reference": "HT-MOCK-BSA-004",
                                "farmer_name": "Ochieng (demo)",
                                "phone_number": "+254 7XX XXX 104",
                                "acreage": 5.0,
                                "service": "ploughing",
                                "land_condition": "virgin",
                                "service_day_offset": 4,
                                "status": "awaiting_pool",
                            },
                        ],
                    },
                ],
            },
            {
                "staff_id": "CA-BSA-02",
                "name": "Naliaka (demo)",
                "booking_agents": [
                    {
                        "staff_id": "BA-BSA-03",
                        "name": "Barasa (demo)",
                        "cluster": "Busia North Demo Cluster",
                        "existing_pool_acres": 44.0,
                        "requests": [
                            {
                                "reference": "HT-MOCK-BSA-005",
                                "farmer_name": "Nekesa (demo)",
                                "phone_number": "+254 7XX XXX 105",
                                "acreage": 11.0,
                                "service": "planting",
                                "land_condition": "cultivated",
                                "service_day_offset": 2,
                                "status": "awaiting_tractor",
                            },
                            {
                                "reference": "HT-MOCK-BSA-006",
                                "farmer_name": "Musungu (demo)",
                                "phone_number": "+254 7XX XXX 106",
                                "acreage": 8.0,
                                "service": "ploughing",
                                "land_condition": "cultivated",
                                "service_day_offset": 3,
                                "status": "ready_for_dispatch",
                            },
                        ],
                    }
                ],
            },
        ],
        "tractors": [
            {
                "tractor_id": "TR-BSA-DEMO-01",
                "name": "Sonalika Demo One",
                "status": "available",
                "implements": ["ploughing", "planting"],
            },
            {
                "tractor_id": "TR-BSA-DEMO-02",
                "name": "Massey Ferguson Demo Two",
                "status": "assigned",
                "implements": ["harrowing", "ploughing"],
            },
            {
                "tractor_id": "TR-BSA-DEMO-03",
                "name": "New Holland Demo Three",
                "status": "available",
                "implements": ["planting", "harvesting"],
            },
        ],
        "dispatches": [
            {
                "dispatch_id": "DSP-BSA-DEMO-01",
                "booking_agent_id": "BA-BSA-01",
                "tractor_id": "TR-BSA-DEMO-02",
                "service_day_offset": 1,
                "service": "ploughing",
                "acreage": 6.0,
                "status": "ready_for_dispatch",
            },
            {
                "dispatch_id": "DSP-BSA-DEMO-02",
                "booking_agent_id": "BA-BSA-02",
                "tractor_id": "TR-BSA-DEMO-02",
                "service_day_offset": 2,
                "service": "harrowing",
                "acreage": 9.0,
                "status": "scheduled",
            },
            {
                "dispatch_id": "DSP-BSA-DEMO-03",
                "booking_agent_id": "BA-BSA-03",
                "tractor_id": "TR-BSA-DEMO-01",
                "service_day_offset": 3,
                "service": "ploughing",
                "acreage": 8.0,
                "status": "ready_for_dispatch",
            },
        ],
        "issues": [
            {
                "issue_id": "ISS-BSA-DEMO-01",
                "champion_id": "CA-BSA-02",
                "booking_agent_id": "BA-BSA-03",
                "urgency": "high",
                "summary": "A planting group needs a compatible tractor before the requested date.",
            },
            {
                "issue_id": "ISS-BSA-DEMO-02",
                "champion_id": "CA-BSA-01",
                "booking_agent_id": "BA-BSA-01",
                "urgency": "normal",
                "summary": "Farmer confirmation is outstanding for an upcoming planting request.",
            },
        ],
    },
}


def _use_pilot_scale() -> bool:
    return os.getenv("HELLO_TRACTOR_DATA_SCALE", "demo").strip().lower() == "pilot"


if _use_pilot_scale():
    # Opt-in only. Unset, the agent sees exactly the curated hubs above, which
    # is what the test suite pins. Set to "pilot", the curated records are kept
    # and a Kisumu-sized operation is generated around them.
    from app.services import hello_tractor_synthetic

    PILOT_HUBS = hello_tractor_synthetic.expand(PILOT_HUBS)


class MockOperationError(ValueError):
    pass


def pilot_hub(county: str) -> dict[str, Any] | None:
    return PILOT_HUBS.get(county.strip().title())


def _matches_staff(staff: dict[str, Any], staff_ref: str) -> bool:
    """Match a resolved session identity against a staff record.

    ``staff_ref`` comes from the caller's resolved identity, never from speech,
    so it is matched exactly. Empty matches nobody: an unidentified caller used
    to fall through to the first booking agent in the hub and receive that
    agent's farmer names and phone numbers.
    """
    requested = staff_ref.strip().casefold()
    if not requested:
        return False
    return requested == staff["staff_id"].casefold() or requested == staff["name"].casefold()


def _booking_agent(
    hub: dict[str, Any], staff_ref: str
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    for champion in hub["champions"]:
        for booking_agent in champion["booking_agents"]:
            if _matches_staff(booking_agent, staff_ref):
                return booking_agent, champion
    return None


def _champion(hub: dict[str, Any], staff_ref: str) -> dict[str, Any] | None:
    return next(
        (champion for champion in hub["champions"] if _matches_staff(champion, staff_ref)),
        None,
    )


def _capped(rows: list[Any], limit: int, key: str) -> dict[str, Any]:
    """Return a bounded slice of ``rows`` plus the honest total."""
    return {
        key: rows[:limit],
        f"{key}_total": len(rows),
        f"{key}_shown": min(len(rows), limit),
        f"{key}_truncated": len(rows) > limit,
    }


def _all_booking_agents(hub: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        booking_agent
        for champion in hub["champions"]
        for booking_agent in champion["booking_agents"]
    ]


def _request_date(request: dict[str, Any]) -> str:
    return (date.today() + timedelta(days=request["service_day_offset"])).isoformat()


def _next_action(status: str) -> str:
    return {
        "awaiting_farmer_confirmation": "Call the farmer and confirm the service details.",
        "awaiting_pool": "Aggregate more nearby farmer acreage into the local demand pool.",
        "awaiting_tractor": "Ask the Champion Agent to locate a compatible tractor.",
        "ready_for_dispatch": "Ask the Champion Agent to confirm tractor dispatch.",
        "scheduled": "Confirm the service date with the farmer before the tractor arrives.",
    }.get(status, "Review the request with the appropriate supervisor.")


def _request_summary(
    request: dict[str, Any], booking_agent: dict[str, Any]
) -> dict[str, Any]:
    return {
        "reference": request["reference"],
        "farmer_name": request["farmer_name"],
        "phone_number": request["phone_number"],
        "booking_agent": booking_agent["name"],
        "cluster": booking_agent["cluster"],
        "acreage": request["acreage"],
        "service": request["service"],
        "land_condition": request["land_condition"],
        "service_date": _request_date(request),
        "status": request["status"],
        "recommended_action": _next_action(request["status"]),
    }


def _booking_summary(booking_agent: dict[str, Any]) -> dict[str, Any]:
    requests = booking_agent["requests"]
    request_acres = round(sum(request["acreage"] for request in requests), 1)
    pooled_acres = round(booking_agent["existing_pool_acres"] + request_acres, 1)
    return {
        "booking_agent": booking_agent["name"],
        "booking_agent_id": booking_agent["staff_id"],
        "cluster": booking_agent["cluster"],
        "farmer_requests": len(requests),
        "requested_acres": request_acres,
        "pooled_acres": pooled_acres,
        "pool_threshold_acres": POOL_THRESHOLD_ACRES,
        "acres_until_dispatch": max(round(POOL_THRESHOLD_ACRES - pooled_acres, 1), 0.0),
        "pool_ready": pooled_acres >= POOL_THRESHOLD_ACRES,
        "awaiting_confirmation": sum(
            request["status"] == "awaiting_farmer_confirmation" for request in requests
        ),
        "awaiting_tractor": sum(request["status"] == "awaiting_tractor" for request in requests),
        "scheduled": sum(request["status"] == "scheduled" for request in requests),
    }


def county_booking_agent(county: str) -> dict[str, Any]:
    """Name the booking agent covering a county, with no farmer records.

    This answers a farmer's "who is my contact?", so it deliberately does not
    go through the scoped briefing: it is a directory entry, not a worklist.
    """
    hub = pilot_hub(county)
    if hub is None:
        return {"found": False, "reason": "no_mock_hub_for_county"}
    agents = _all_booking_agents(hub)
    if not agents:
        return {"found": False, "reason": "no_booking_agent_for_county"}
    booking_agent = agents[0]
    champion = next(
        champion
        for champion in hub["champions"]
        if booking_agent in champion["booking_agents"]
    )
    return {
        "found": True,
        "booking_agent": booking_agent["name"],
        "champion_agent": champion["name"],
        "cluster": booking_agent["cluster"],
    }


def booking_agent_briefing(county: str, staff_ref: str) -> dict[str, Any]:
    hub = pilot_hub(county)
    if hub is None:
        return {"found": False, "reason": "no_mock_hub_for_county"}
    selected = _booking_agent(hub, staff_ref)
    if selected is None:
        # No roster of the other booking agents here: the caller's identity is
        # resolved server-side, so a miss is a directory problem to escalate,
        # not a prompt for the model to guess another name.
        return {"found": False, "reason": "booking_agent_not_found_in_county"}
    booking_agent, champion = selected
    requests = [_request_summary(request, booking_agent) for request in booking_agent["requests"]]
    requests.sort(key=lambda request: (request["service_date"], request["reference"]))
    return {
        "found": True,
        "hub": hub["hub_name"],
        "champion_agent": champion["name"],
        "hub_manager": hub["manager"]["name"],
        **_booking_summary(booking_agent),
        **_capped(requests, MAX_WORKLIST_ROWS, "farmer_worklist"),
        "priority_action": requests[0]["recommended_action"] if requests else "No pending requests.",
    }


def champion_agent_briefing(county: str, staff_ref: str) -> dict[str, Any]:
    hub = pilot_hub(county)
    if hub is None:
        return {"found": False, "reason": "no_mock_hub_for_county"}
    champion = _champion(hub, staff_ref)
    if champion is None:
        return {"found": False, "reason": "champion_agent_not_found_in_county"}
    booking_agents = [_booking_summary(agent) for agent in champion["booking_agents"]]
    issues = [issue.copy() for issue in hub["issues"] if issue["champion_id"] == champion["staff_id"]]
    return {
        "found": True,
        "hub": hub["hub_name"],
        "champion_agent": champion["name"],
        "champion_agent_id": champion["staff_id"],
        "reports_to": hub["manager"]["name"],
        "booking_agent_count": len(booking_agents),
        # Worst pools first: a champion with 22 booking agents wants the ones
        # that need help, not the first ten the hub happens to list.
        **_capped(
            sorted(booking_agents, key=lambda agent: agent["acres_until_dispatch"], reverse=True),
            MAX_TEAM_ROWS,
            "booking_agents",
        ),
        "farmer_request_count": sum(agent["farmer_requests"] for agent in booking_agents),
        "pooled_acres": round(sum(agent["pooled_acres"] for agent in booking_agents), 1),
        "ready_pools": sum(agent["pool_ready"] for agent in booking_agents),
        **_capped(issues, MAX_ISSUE_ROWS, "outstanding_issues"),
        "priority_action": (
            issues[0]["summary"] if issues else "Review booking-agent pools and upcoming dispatches."
        ),
    }


def hub_manager_briefing(county: str, staff_ref: str) -> dict[str, Any]:
    hub = pilot_hub(county)
    if hub is None:
        return {"found": False, "reason": "no_mock_hub_for_county"}
    if not _matches_staff(hub["manager"], staff_ref):
        return {"found": False, "reason": "hub_manager_not_found_in_county"}
    booking_agents = _all_booking_agents(hub)
    booking_summaries = [_booking_summary(agent) for agent in booking_agents]
    champion_summaries = [
        {
            "champion_agent": champion["name"],
            "booking_agent_count": len(champion["booking_agents"]),
            "farmer_request_count": sum(
                len(booking_agent["requests"]) for booking_agent in champion["booking_agents"]
            ),
            "outstanding_issues": sum(
                issue["champion_id"] == champion["staff_id"] for issue in hub["issues"]
            ),
        }
        for champion in hub["champions"]
    ]
    return {
        "found": True,
        "hub": hub["hub_name"],
        "hub_id": hub["hub_id"],
        "hub_manager": hub["manager"]["name"],
        "champion_agent_count": len(champion_summaries),
        "booking_agent_count": len(booking_agents),
        "farmer_request_count": sum(item["farmer_requests"] for item in booking_summaries),
        "pooled_acres": round(sum(item["pooled_acres"] for item in booking_summaries), 1),
        "ready_pools": sum(item["pool_ready"] for item in booking_summaries),
        "tractor_count": len(hub["tractors"]),
        "available_tractors": sum(tractor["status"] == "available" for tractor in hub["tractors"]),
        "assigned_tractors": sum(tractor["status"] == "assigned" for tractor in hub["tractors"]),
        "tractors_in_maintenance": sum(
            tractor["status"] == "maintenance" for tractor in hub["tractors"]
        ),
        "scheduled_dispatches": len(hub["dispatches"]),
        **_capped(
            sorted(
                champion_summaries,
                key=lambda item: item["outstanding_issues"],
                reverse=True,
            ),
            MAX_TEAM_ROWS,
            "champion_agents",
        ),
        **_capped(
            [tractor.copy() for tractor in hub["tractors"]], MAX_FLEET_ROWS, "fleet"
        ),
        **_capped(
            [issue.copy() for issue in hub["issues"]], MAX_ISSUE_ROWS, "outstanding_issues"
        ),
        "priority_action": (
            next(
                (issue["summary"] for issue in hub["issues"] if issue["urgency"] == "high"),
                "Review hub capacity and upcoming dispatches.",
            )
        ),
    }


def _staff_scope(
    hub: dict[str, Any], role: str, staff_ref: str
) -> tuple[str, set[str]] | None:
    if role == "booking_agent":
        selected = _booking_agent(hub, staff_ref)
        if selected is None:
            return None
        booking_agent, _ = selected
        return booking_agent["name"], {booking_agent["staff_id"]}
    if role == "champion_agent":
        champion = _champion(hub, staff_ref)
        if champion is None:
            return None
        return champion["name"], {
            booking_agent["staff_id"] for booking_agent in champion["booking_agents"]
        }
    if role == "hub_manager":
        if not _matches_staff(hub["manager"], staff_ref):
            return None
        return hub["manager"]["name"], {
            booking_agent["staff_id"] for booking_agent in _all_booking_agents(hub)
        }
    raise MockOperationError("role must be booking_agent, champion_agent, or hub_manager")


def farmer_request_details(
    county: str, role: str, reference: str, staff_ref: str
) -> dict[str, Any]:
    hub = pilot_hub(county)
    if hub is None:
        return {"found": False, "reason": "no_mock_hub_for_county"}
    selected_scope = _staff_scope(hub, role, staff_ref)
    if selected_scope is None:
        return {"found": False, "reason": "staff_member_not_found_in_county"}
    actor, permitted_agents = selected_scope
    requested_reference = reference.strip().upper()
    if not requested_reference:
        raise MockOperationError("reference is required")
    for booking_agent in _all_booking_agents(hub):
        for request in booking_agent["requests"]:
            if request["reference"] != requested_reference:
                continue
            if booking_agent["staff_id"] not in permitted_agents:
                return {
                    "found": False,
                    "reason": "outside_staff_operational_scope",
                    "actor": actor,
                }
            return {
                "found": True,
                "actor": actor,
                "role": role,
                "hub": hub["hub_name"],
                **_request_summary(request, booking_agent),
            }
    return {"found": False, "reason": "mock_farmer_request_not_found", "actor": actor}


def dispatch_schedule(
    county: str, role: str, staff_ref: str, service_date: str = ""
) -> dict[str, Any]:
    hub = pilot_hub(county)
    if hub is None:
        return {"found": False, "reason": "no_mock_hub_for_county"}
    selected_scope = _staff_scope(hub, role, staff_ref)
    if selected_scope is None:
        return {"found": False, "reason": "staff_member_not_found_in_county"}
    actor, permitted_agents = selected_scope
    if service_date:
        try:
            requested_date = date.fromisoformat(service_date)
        except ValueError as exc:
            raise MockOperationError("service_date must use YYYY-MM-DD") from exc
        if requested_date < date.today():
            raise MockOperationError("service_date cannot be in the past")
    tractor_lookup = {tractor["tractor_id"]: tractor for tractor in hub["tractors"]}
    agents = {agent["staff_id"]: agent for agent in _all_booking_agents(hub)}
    dispatches = []
    for dispatch in hub["dispatches"]:
        if dispatch["booking_agent_id"] not in permitted_agents:
            continue
        dispatch_date = (date.today() + timedelta(days=dispatch["service_day_offset"])).isoformat()
        if service_date and dispatch_date != service_date:
            continue
        booking_agent = agents[dispatch["booking_agent_id"]]
        tractor = tractor_lookup[dispatch["tractor_id"]]
        dispatches.append(
            {
                "dispatch_id": dispatch["dispatch_id"],
                "service_date": dispatch_date,
                "booking_agent": booking_agent["name"],
                "cluster": booking_agent["cluster"],
                "tractor": tractor["name"],
                "service": dispatch["service"],
                "acreage": dispatch["acreage"],
                "status": dispatch["status"],
            }
        )
    dispatches.sort(key=lambda dispatch: (dispatch["service_date"], dispatch["dispatch_id"]))
    return {
        "found": True,
        "hub": hub["hub_name"],
        "actor": actor,
        "role": role,
        "service_date": service_date or None,
        **_capped(dispatches, MAX_DISPATCH_ROWS, "dispatches"),
    }


def escalation_recipient(
    county: str, role: str, staff_ref: str
) -> dict[str, Any]:
    hub = pilot_hub(county)
    if hub is None:
        return {"found": False, "reason": "no_mock_hub_for_county"}
    if role == "booking_agent":
        selected = _booking_agent(hub, staff_ref)
        if selected is None:
            return {"found": False, "reason": "staff_member_not_found_in_county"}
        booking_agent, champion = selected
        return {
            "found": True,
            "actor": booking_agent["name"],
            "assigned_to": champion["name"],
            "assigned_role": "Champion Agent",
            "hub": hub["hub_name"],
        }
    if role == "champion_agent":
        champion = _champion(hub, staff_ref)
        if champion is None:
            return {"found": False, "reason": "staff_member_not_found_in_county"}
        return {
            "found": True,
            "actor": champion["name"],
            "assigned_to": hub["manager"]["name"],
            "assigned_role": "Hub Manager",
            "hub": hub["hub_name"],
        }
    if role == "hub_manager":
        if not _matches_staff(hub["manager"], staff_ref):
            return {"found": False, "reason": "staff_member_not_found_in_county"}
        return {
            "found": True,
            "actor": hub["manager"]["name"],
            "assigned_to": "Hub operations follow-up (demo)",
            "assigned_role": "Hub operations",
            "hub": hub["hub_name"],
        }
    raise MockOperationError("role must be booking_agent, champion_agent, or hub_manager")
