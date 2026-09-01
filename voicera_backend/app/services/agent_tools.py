"""Safe execution of partner tools requested by an LLM.

Tool definitions live on an agent's configuration, but partner credentials and
the host allowlist remain deployment configuration. This prevents prompts and
dashboard data from being used to exfiltrate arbitrary environment secrets or
to make server-side requests to internal services.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import string
from datetime import date
from typing import Any, Dict, List, NamedTuple
from urllib.parse import quote, urlparse

import requests

from app.services import hello_tractor_mock


MAX_TOOL_RESPONSE_BYTES = 16_000
ALLOWED_METHODS = {"GET", "POST"}
NAME_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$")
SECRET_PATTERN = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")


class AgentToolError(ValueError):
    """Raised for invalid or blocked agent-tool operations."""


def _allowed_hosts() -> set[str]:
    return {
        host.strip().lower()
        for host in os.getenv("PARTNER_TOOL_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    }


def _validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise AgentToolError("Partner tools must use an HTTPS URL")
    if parsed.hostname.lower() not in _allowed_hosts():
        raise AgentToolError("Partner tool host is not approved for this deployment")


def _definition_for(config: Dict[str, Any], tool_name: str) -> Dict[str, Any]:
    tools = config.get("tools") or []
    if not isinstance(tools, list):
        raise AgentToolError("Agent tools must be a list")
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        function = tool.get("function") if tool.get("type") == "function" else tool
        if isinstance(function, dict) and function.get("name") == tool_name:
            return tool
    raise AgentToolError(f"Tool '{tool_name}' is not enabled for this agent")


def _function_definition(tool: Dict[str, Any]) -> Dict[str, Any]:
    function = tool.get("function") if tool.get("type") == "function" else tool
    if not isinstance(function, dict):
        raise AgentToolError("Tool function definition is invalid")
    name = function.get("name")
    description = function.get("description")
    parameters = function.get("parameters")
    if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
        raise AgentToolError("Tool name is invalid")
    if not isinstance(description, str) or not description.strip():
        raise AgentToolError(f"Tool '{name}' needs a description")
    if not isinstance(parameters, dict) or parameters.get("type") != "object":
        raise AgentToolError(f"Tool '{name}' needs an object JSON schema")
    return {"name": name, "description": description, "parameters": parameters}


def build_openai_tools(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return valid OpenAI tool schemas for an agent without request secrets."""
    definitions: List[Dict[str, Any]] = []
    for tool in config.get("tools") or []:
        if not isinstance(tool, dict) or (
            not isinstance(tool.get("request"), dict) and tool.get("handler") != "hello_tractor_mvp"
        ):
            continue
        function = _function_definition(tool)
        definitions.append({"type": "function", "function": function})
    return definitions


def _expand_url(template: str, arguments: Dict[str, Any]) -> str:
    try:
        fields = [field_name for _, field_name, _, _ in string.Formatter().parse(template) if field_name]
    except ValueError as exc:
        raise AgentToolError("Tool URL template is invalid") from exc
    values: Dict[str, str] = {}
    for field_name in fields:
        if not NAME_PATTERN.fullmatch(field_name) or field_name not in arguments:
            raise AgentToolError(f"Missing or invalid URL parameter '{field_name}'")
        values[field_name] = quote(str(arguments[field_name]), safe="")
    try:
        return template.format(**values)
    except (KeyError, ValueError) as exc:
        raise AgentToolError("Tool URL template could not be filled") from exc


def _resolve_headers(raw_headers: Any) -> Dict[str, str]:
    if raw_headers is None:
        return {}
    if not isinstance(raw_headers, dict):
        raise AgentToolError("Tool headers must be an object")
    headers: Dict[str, str] = {}
    for name, raw_value in raw_headers.items():
        if not isinstance(name, str) or not isinstance(raw_value, str):
            raise AgentToolError("Tool headers must contain strings")

        def read_secret(match: re.Match[str]) -> str:
            variable = match.group(1)
            if not variable.startswith("PARTNER_TOOL_"):
                raise AgentToolError("Tool headers may only reference PARTNER_TOOL_* secrets")
            value = os.getenv(variable)
            if not value:
                raise AgentToolError(f"Partner secret '{variable}' is not configured")
            return value

        headers[name] = SECRET_PATTERN.sub(read_secret, raw_value)
    return headers


def _response_content(response: requests.Response) -> Any:
    content = response.content[:MAX_TOOL_RESPONSE_BYTES]
    if not content:
        return None
    try:
        return json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return content.decode("utf-8", "replace")


def execute_tool(config: Dict[str, Any], tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Call a configured partner endpoint and return a size-limited result."""
    tool = _definition_for(config, tool_name)
    _function_definition(tool)
    if tool.get("handler") == "hello_tractor_mvp":
        return _execute_hello_tractor_mvp(config, tool_name, arguments)
    request_config = tool.get("request")
    if not isinstance(request_config, dict):
        raise AgentToolError(f"Tool '{tool_name}' has no request configuration")

    method = str(request_config.get("method", "GET")).upper()
    if method not in ALLOWED_METHODS:
        raise AgentToolError("Only GET and POST partner tools are supported")
    url_template = request_config.get("url")
    if not isinstance(url_template, str):
        raise AgentToolError("Tool request URL is required")
    url = _expand_url(url_template, arguments)
    _validate_url(url)
    headers = _resolve_headers(request_config.get("headers"))
    timeout = min(max(float(request_config.get("timeout_seconds", 8)), 1), 15)

    try:
        if method == "GET":
            response = requests.get(url, params=arguments, headers=headers, timeout=timeout, allow_redirects=False)
        else:
            response = requests.post(url, json=arguments, headers=headers, timeout=timeout, allow_redirects=False)
    except requests.RequestException as exc:
        return {"ok": False, "error": f"Partner request failed: {exc.__class__.__name__}"}

    if not response.ok:
        return {"ok": False, "status_code": response.status_code, "error": "Partner request was rejected"}
    return {"ok": True, "status_code": response.status_code, "data": _response_content(response)}


# Counties the demo pretends to cover. A caller outside these is not an error:
# Hello Tractor grows county by county, so the honest answer is "not yet here".
DEMO_COUNTIES = {"Busia", "Kisumu", "Nakuru", "Uasin Gishu", "Narok", "Kiambu", "Machakos"}

DEMO_STAFF_ROLES = {
    "booking_agent": {
        "role": "Booking Agent",
        "reports_to": "Champion Agent",
        "direct_reports": [],
        "primary_contact_for": "Farmers seeking mechanisation services",
        "responsibilities": [
            "Act as the farmer's direct Hello Tractor point of contact.",
            "Collect farmer service needs and aggregate demand in the ward.",
            "Check indicative availability, pricing, and request status.",
            "Record a farmer service request after explicit confirmation.",
            "Escalate unresolved operational issues to the Champion Agent.",
        ],
    },
    "champion_agent": {
        "role": "Champion Agent",
        "reports_to": "Hub Manager",
        "direct_reports": ["Booking Agents"],
        "primary_contact_for": "Booking Agents assigned to the champion",
        "responsibilities": [
            "Coordinate and support the Booking Agents assigned to the champion.",
            "Follow up on booking-agent requests and unresolved farmer issues.",
            "Monitor demand aggregation and booking progress across the team.",
            "Escalate hub-level operational issues to the Hub Manager.",
        ],
    },
    "hub_manager": {
        "role": "Hub Manager",
        "reports_to": None,
        "direct_reports": ["Champion Agents"],
        "primary_contact_for": "Champion Agents and overall hub operations",
        "responsibilities": [
            "Manage the hub and oversee the Champion Agents reporting to it.",
            "Review booking-agent activity through the champion reporting chain.",
            "Coordinate hub-level demand, service availability, and escalations.",
            "Resolve operational issues escalated by Champion Agents.",
        ],
    },
}

# Hello Tractor dispatches against pooled ward demand rather than single farms:
# roughly 25 hectares within a 5 km radius before a tractor is scheduled. Kenyan
# callers talk in acres, so the demo reports the threshold in acres.
POOL_THRESHOLD_ACRES = 61.8
POOL_RADIUS_KM = 5

DEMO_MACHINES = (
    "Massey Ferguson 375, 75 horsepower",
    "New Holland TD5.90, 90 horsepower",
    "John Deere 5045D, 45 horsepower",
    "Sonalika DI 745, 50 horsepower",
)

# Indicative Kenyan shilling bands per acre, as (cultivated_low, cultivated_high,
# virgin_low, virgin_high). Public 2026 reporting puts ploughing at roughly 2,500
# to 4,500 per acre with virgin land at the top of the band; the rest are scaled
# from that anchor. These exist to make the demo sound real, not to quote anyone.
PRICE_BANDS = {
    "ploughing": (2500, 3500, 3500, 4500),
    "harrowing": (1500, 2200, 2000, 2800),
    "ripping": (3000, 4000, 3800, 4800),
    "rotavating": (2800, 3600, 3500, 4300),
    "planting": (2500, 3200, 2800, 3600),
    "harvesting": (4500, 6000, 5000, 7000),
}

# Callers say "plow", "kulima", "disc", "kuvuna" and expect the same answer.
IMPLEMENT_ALIASES = {
    "plough": "ploughing",
    "plow": "ploughing",
    "plowing": "ploughing",
    "kulima": "ploughing",
    "kupalilia": "ploughing",
    "harrow": "harrowing",
    "disc": "harrowing",
    "disc harrow": "harrowing",
    "kusawazisha": "harrowing",
    "ripper": "ripping",
    "ripping": "ripping",
    "rotavator": "rotavating",
    "rotavating": "rotavating",
    "planter": "planting",
    "planting": "planting",
    "kupanda": "planting",
    "harvester": "harvesting",
    "harvesting": "harvesting",
    "kuvuna": "harvesting",
}

DEMO_DISCLAIMER = (
    "Sample MVP result only; this is not live Hello Tractor data and creates no real booking."
)


def _normalise_implement(implement: str) -> str:
    """Map whatever the caller said onto a demo service, keeping their word if unknown."""
    cleaned = implement.strip().lower()
    if cleaned in IMPLEMENT_ALIASES:
        return IMPLEMENT_ALIASES[cleaned]
    for alias, service in IMPLEMENT_ALIASES.items():
        if alias in cleaned:
            return service
    return cleaned


def _stable_fraction(*parts: str) -> float:
    """Derive a repeatable 0-1 value so a demo answers the same question the same way."""
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return int(digest[:8], 16) / 0xFFFFFFFF


def _required_date(arguments: Dict[str, Any]) -> date:
    service_date = str(arguments.get("service_date") or "").strip()
    try:
        requested_date = date.fromisoformat(service_date)
    except ValueError as exc:
        raise AgentToolError("service_date must use YYYY-MM-DD") from exc
    if requested_date < date.today():
        raise AgentToolError("service_date cannot be in the past")
    return requested_date


def _required_county(arguments: Dict[str, Any]) -> str:
    county = str(arguments.get("county") or "").strip().title()
    if not county:
        raise AgentToolError("county is required")
    return county


def _required_acreage(arguments: Dict[str, Any]) -> float:
    try:
        acreage = float(arguments.get("acreage"))
    except (TypeError, ValueError) as exc:
        raise AgentToolError("acreage must be a number") from exc
    if acreage <= 0 or acreage > 100_000:
        raise AgentToolError("acreage must be greater than zero")
    return acreage


def _check_tractor_availability(arguments: Dict[str, Any]) -> Dict[str, Any]:
    county = _required_county(arguments)
    requested_date = _required_date(arguments)
    implement = str(arguments.get("implement") or "").strip()
    if not implement:
        raise AgentToolError("implement is required")
    if county not in DEMO_COUNTIES:
        return {
            "ok": True,
            "demo": True,
            "available": False,
            "county": county,
            "reason": "county_not_covered_in_demo",
            "covered_counties": sorted(DEMO_COUNTIES),
            "message": DEMO_DISCLAIMER,
        }
    # One pool per county per ISO week: a caller asking about Tuesday and Thursday
    # of the same week is asking about the same dispatch.
    year, week, _ = requested_date.isocalendar()
    pool_key = f"{county}|{year}-{week}"
    pooled_acres = round(POOL_THRESHOLD_ACRES * (0.35 + 0.75 * _stable_fraction(pool_key)), 1)
    pool_ready = pooled_acres >= POOL_THRESHOLD_ACRES
    machine = DEMO_MACHINES[int(_stable_fraction(pool_key, "machine") * len(DEMO_MACHINES))]
    return {
        "ok": True,
        "demo": True,
        "available": True,
        "county": county,
        "service_date": requested_date.isoformat(),
        "service": _normalise_implement(implement),
        "nearest_machine": machine,
        "operator_distance_km": round(2 + 16 * _stable_fraction(pool_key, "distance"), 1),
        "pooled_acres": pooled_acres,
        "pool_threshold_acres": POOL_THRESHOLD_ACRES,
        "pool_radius_km": POOL_RADIUS_KM,
        "pool_ready": pool_ready,
        "dispatch_note": (
            "Ward pool is full, so a tractor can be scheduled for that week."
            if pool_ready
            else f"Ward pool needs about {round(POOL_THRESHOLD_ACRES - pooled_acres, 1)} "
            "more acres before a tractor is dispatched. The caller's acres join the pool; "
            "they are not turned away."
        ),
        "message": DEMO_DISCLAIMER,
    }


def _get_service_price_estimate(arguments: Dict[str, Any]) -> Dict[str, Any]:
    county = _required_county(arguments)
    acreage = _required_acreage(arguments)
    service = _normalise_implement(str(arguments.get("implement") or ""))
    condition = str(arguments.get("land_condition") or "cultivated").strip().lower()
    band = PRICE_BANDS.get(service)
    if band is None:
        return {
            "ok": True,
            "demo": True,
            "priced": False,
            "service": service or "unknown",
            "reason": "no_indicative_band_for_this_service",
            "message": (
                "The demo has no indicative rate for this service. Offer a callback rather "
                "than estimating. " + DEMO_DISCLAIMER
            ),
        }
    low, high = (band[2], band[3]) if condition == "virgin" else (band[0], band[1])
    return {
        "ok": True,
        "demo": True,
        "priced": True,
        "county": county,
        "service": service,
        "land_condition": condition,
        "acreage": acreage,
        "currency": "KES",
        "per_acre_low": low,
        "per_acre_high": high,
        "total_low": int(low * acreage),
        "total_high": int(high * acreage),
        "booking_agent_commission_percent": "5 to 10, included in what the farmer pays",
        "message": (
            "Indicative range only. Soil, terrain, machine travel distance and seasonal "
            "scarcity move the final figure, which the operator confirms after seeing the "
            "land. " + DEMO_DISCLAIMER
        ),
    }


def _find_booking_agent(arguments: Dict[str, Any]) -> Dict[str, Any]:
    county = _required_county(arguments)
    if county not in DEMO_COUNTIES:
        return {
            "ok": True,
            "demo": True,
            "found": False,
            "county": county,
            "covered_counties": sorted(DEMO_COUNTIES),
            "message": DEMO_DISCLAIMER,
        }
    pilot_agent = hello_tractor_mock.county_booking_agent(county)
    if pilot_agent.get("found"):
        agent_name = pilot_agent["booking_agent"]
        champion_agent = pilot_agent["champion_agent"]
        cluster = pilot_agent["cluster"]
    else:
        names = ("Wanjiru", "Kiprop", "Otieno", "Mutiso", "Naserian")
        name = names[int(_stable_fraction(county, "agent") * len(names))]
        agent_name = f"{name} (demo booking agent)"
        champion_agent = "Champion Agent (demo)"
        cluster = f"{county} Demo Cluster"
    return {
        "ok": True,
        "demo": True,
        "found": True,
        "county": county,
        "agent_name": agent_name,
        # Deliberately an unassigned placeholder so nobody calls a stranger.
        "agent_phone": "+254 700 000 000",
        "role": (
            "Is the farmer's direct point of contact, aggregates ward demand, books through "
            "the Hello Tractor app, and reports to a Champion Agent."
        ),
        "champion_agent": champion_agent,
        "cluster": cluster,
        "message": DEMO_DISCLAIMER,
    }


def _get_staff_workflow(config: Dict[str, Any], arguments: Dict[str, Any]) -> Dict[str, Any]:
    identity = _staff_identity(config)
    county = identity.county
    # `role` stays an argument here: this tool returns the static description of
    # a role in the hierarchy, so a Booking Agent legitimately asks what their
    # Champion Agent is responsible for. It carries no records, so it grants no
    # scope, and it defaults to the caller's own role.
    role_key = str(arguments.get("role") or identity.role).strip().lower()
    role = DEMO_STAFF_ROLES.get(role_key)
    if role is None:
        raise AgentToolError("role must be booking_agent, champion_agent, or hub_manager")
    if county not in DEMO_COUNTIES:
        return {
            "ok": True,
            "demo": True,
            "supported": False,
            "role": role["role"],
            "county": county,
            "reason": "county_not_covered_in_demo",
            "covered_counties": sorted(DEMO_COUNTIES),
            "message": DEMO_DISCLAIMER,
        }
    return {
        "ok": True,
        "demo": True,
        "supported": True,
        "county": county,
        "role": role["role"],
        "reports_to": role["reports_to"],
        "direct_reports": role["direct_reports"],
        "primary_contact_for": role["primary_contact_for"],
        "responsibilities": role["responsibilities"],
        "access_note": (
            "Role descriptions are not identity verification. Live farmer, team, and hub "
            "records require an authenticated Hello Tractor identity and approved access."
        ),
        "message": DEMO_DISCLAIMER,
    }


class CallerIdentity(NamedTuple):
    """Who the caller is, resolved server-side before the model ever runs."""

    role: str
    staff_ref: str
    county: str


def _staff_identity(config: Dict[str, Any]) -> CallerIdentity:
    """Return the session's resolved staff identity, or refuse.

    Scope is a property of the session, not of what the caller said out loud.
    The model cannot widen it by claiming a role or a name, because none of the
    staff tools accept those as arguments any more. A session with no resolved
    staff identity gets no staff data at all: identity resolution fails closed,
    so a directory outage degrades the line rather than widening access.
    """
    identity = config.get("caller_identity")
    if not isinstance(identity, dict):
        raise AgentToolError(
            "This session has no verified staff identity, so staff records are unavailable. "
            "Offer the caller a callback from their Booking Agent instead."
        )
    role = str(identity.get("role") or "").strip().lower()
    staff_ref = str(identity.get("staff_id") or identity.get("staff_name") or "").strip()
    county = str(identity.get("county") or "").strip().title()
    if role not in DEMO_STAFF_ROLES or not staff_ref or not county:
        raise AgentToolError(
            "This session's staff identity is incomplete, so staff records are unavailable."
        )
    return CallerIdentity(role=role, staff_ref=staff_ref, county=county)


def _mock_operational_result(county: str, result: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "demo": True,
        "county": county,
        **result,
        "message": DEMO_DISCLAIMER,
    }


def _require_role(identity: CallerIdentity, *allowed: str) -> None:
    """Refuse a briefing belonging to a role the caller does not hold."""
    if identity.role not in allowed:
        raise AgentToolError(
            f"A {DEMO_STAFF_ROLES[identity.role]['role']} cannot open this briefing. "
            "Offer the matching handoff instead."
        )


def _get_booking_agent_briefing(config: Dict[str, Any]) -> Dict[str, Any]:
    identity = _staff_identity(config)
    _require_role(identity, "booking_agent")
    return _mock_operational_result(
        identity.county,
        hello_tractor_mock.booking_agent_briefing(identity.county, identity.staff_ref),
    )


def _get_champion_agent_briefing(config: Dict[str, Any]) -> Dict[str, Any]:
    identity = _staff_identity(config)
    _require_role(identity, "champion_agent")
    return _mock_operational_result(
        identity.county,
        hello_tractor_mock.champion_agent_briefing(identity.county, identity.staff_ref),
    )


def _get_hub_manager_briefing(config: Dict[str, Any]) -> Dict[str, Any]:
    identity = _staff_identity(config)
    _require_role(identity, "hub_manager")
    return _mock_operational_result(
        identity.county,
        hello_tractor_mock.hub_manager_briefing(identity.county, identity.staff_ref),
    )


def _get_farmer_request_details(
    config: Dict[str, Any], arguments: Dict[str, Any]
) -> Dict[str, Any]:
    identity = _staff_identity(config)
    reference = str(arguments.get("reference") or "").strip()
    try:
        result = hello_tractor_mock.farmer_request_details(
            identity.county, identity.role, reference, identity.staff_ref
        )
    except hello_tractor_mock.MockOperationError as exc:
        raise AgentToolError(str(exc)) from exc
    return _mock_operational_result(identity.county, result)


def _get_dispatch_schedule(config: Dict[str, Any], arguments: Dict[str, Any]) -> Dict[str, Any]:
    identity = _staff_identity(config)
    service_date = str(arguments.get("service_date") or "").strip()
    try:
        result = hello_tractor_mock.dispatch_schedule(
            identity.county, identity.role, identity.staff_ref, service_date
        )
    except hello_tractor_mock.MockOperationError as exc:
        raise AgentToolError(str(exc)) from exc
    return _mock_operational_result(identity.county, result)


def _record_operational_escalation(
    config: Dict[str, Any], arguments: Dict[str, Any]
) -> Dict[str, Any]:
    from datetime import datetime, timezone
    from uuid import uuid4

    from app.database import get_database

    if arguments.get("confirmed") is not True:
        raise AgentToolError("The caller must confirm the issue before recording an escalation")
    identity = _staff_identity(config)
    county, role = identity.county, identity.role
    issue_summary = str(arguments.get("issue_summary") or "").strip()
    if len(issue_summary) < 8 or len(issue_summary) > 500:
        raise AgentToolError("issue_summary must contain between 8 and 500 characters")
    urgency = str(arguments.get("urgency") or "normal").strip().lower()
    if urgency not in {"normal", "high", "urgent"}:
        raise AgentToolError("urgency must be normal, high, or urgent")
    try:
        recipient = hello_tractor_mock.escalation_recipient(county, role, identity.staff_ref)
    except hello_tractor_mock.MockOperationError as exc:
        raise AgentToolError(str(exc)) from exc
    if not recipient.get("found"):
        return _mock_operational_result(county, recipient)

    request_reference = str(arguments.get("request_reference") or "").strip().upper()
    if request_reference:
        related_request = hello_tractor_mock.farmer_request_details(
            county, role, request_reference, identity.staff_ref
        )
        if not related_request.get("found"):
            raise AgentToolError("request_reference is outside the caller's demo operational scope")

    reference = f"HT-ESC-DEMO-{uuid4().hex[:8].upper()}"
    record = {
        "reference": reference,
        "org_id": config.get("org_id"),
        "agent_type": config.get("agent_type"),
        "county": county,
        "caller_role": role,
        "caller_name": recipient["actor"],
        "assigned_to": recipient["assigned_to"],
        "assigned_role": recipient["assigned_role"],
        "issue_summary": issue_summary,
        "urgency": urgency,
        "request_reference": request_reference or None,
        "status": "demo_escalation_recorded",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    get_database()["HelloTractorMvpEscalations"].insert_one(record)
    return _mock_operational_result(
        county,
        {
            "found": True,
            "reference": reference,
            "caller_role": role,
            "caller_name": recipient["actor"],
            "assigned_to": recipient["assigned_to"],
            "assigned_role": recipient["assigned_role"],
            "urgency": urgency,
            "request_reference": request_reference or None,
            "status": "demo_escalation_recorded",
        },
    )


def _check_request_status(arguments: Dict[str, Any]) -> Dict[str, Any]:
    from app.database import get_database

    reference = str(arguments.get("reference") or "").strip().upper()
    if not reference:
        raise AgentToolError("reference is required")
    record = get_database()["HelloTractorMvpRequests"].find_one({"reference": reference})
    if not record:
        return {
            "ok": True,
            "demo": True,
            "found": False,
            "reference": reference,
            "message": "No demo request with that reference. " + DEMO_DISCLAIMER,
        }
    saved = record.get("arguments") or {}
    return {
        "ok": True,
        "demo": True,
        "found": True,
        "reference": reference,
        "status": record.get("status"),
        "county": saved.get("county"),
        "service_date": saved.get("service_date"),
        "implement": saved.get("implement"),
        "acreage": saved.get("acreage"),
        "message": (
            "Recorded for partner follow-up; no tractor has been dispatched. " + DEMO_DISCLAIMER
        ),
    }


def _create_tractor_service_request(
    config: Dict[str, Any], arguments: Dict[str, Any]
) -> Dict[str, Any]:
    from datetime import datetime, timezone
    from uuid import uuid4

    from app.database import get_database

    if arguments.get("confirmed") is not True:
        raise AgentToolError("The caller must confirm all details before saving the request")
    county = _required_county(arguments)
    _required_date(arguments)
    acreage = _required_acreage(arguments)
    implement = str(arguments.get("implement") or "").strip()
    if not implement:
        raise AgentToolError("implement is required")
    farmer_name = str(arguments.get("farmer_name") or "").strip()
    phone_number = str(arguments.get("phone_number") or "").strip()
    if not farmer_name or not phone_number:
        raise AgentToolError("farmer_name and phone_number are required")
    reference = f"HT-DEMO-{uuid4().hex[:8].upper()}"
    get_database()["HelloTractorMvpRequests"].insert_one(
        {
            "reference": reference,
            "org_id": config.get("org_id"),
            "agent_type": config.get("agent_type"),
            "arguments": arguments,
            "status": "demo_request_received",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    return {
        "ok": True,
        "demo": True,
        "reference": reference,
        "county": county,
        "acreage": acreage,
        "pooled_into_ward": True,
        "message": (
            "Sample request saved and pooled against ward demand. A real booking requires "
            "Hello Tractor API approval."
        ),
    }


def _execute_hello_tractor_mvp(
    config: Dict[str, Any], tool_name: str, arguments: Dict[str, Any]
) -> Dict[str, Any]:
    """Provide a clearly labelled local demo until Hello Tractor API access exists."""
    if tool_name == "check_tractor_availability":
        return _check_tractor_availability(arguments)
    if tool_name == "get_service_price_estimate":
        return _get_service_price_estimate(arguments)
    if tool_name == "find_booking_agent":
        return _find_booking_agent(arguments)
    if tool_name == "get_staff_workflow":
        return _get_staff_workflow(config, arguments)
    if tool_name == "get_booking_agent_briefing":
        return _get_booking_agent_briefing(config)
    if tool_name == "get_champion_agent_briefing":
        return _get_champion_agent_briefing(config)
    if tool_name == "get_hub_manager_briefing":
        return _get_hub_manager_briefing(config)
    if tool_name == "get_farmer_request_details":
        return _get_farmer_request_details(config, arguments)
    if tool_name == "get_dispatch_schedule":
        return _get_dispatch_schedule(config, arguments)
    if tool_name == "check_request_status":
        return _check_request_status(arguments)
    if tool_name == "create_tractor_service_request":
        return _create_tractor_service_request(config, arguments)
    if tool_name == "record_operational_escalation":
        return _record_operational_escalation(config, arguments)
    raise AgentToolError(f"Unknown Hello Tractor MVP tool '{tool_name}'")
