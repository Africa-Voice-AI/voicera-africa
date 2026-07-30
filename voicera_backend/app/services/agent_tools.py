"""Safe execution of partner tools requested by an LLM.

Tool definitions live on an agent's configuration, but partner credentials and
the host allowlist remain deployment configuration. This prevents prompts and
dashboard data from being used to exfiltrate arbitrary environment secrets or
to make server-side requests to internal services.
"""

from __future__ import annotations

import json
import os
import re
import string
from datetime import date
from typing import Any, Dict, List
from urllib.parse import quote, urlparse

import requests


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


def _execute_hello_tractor_mvp(
    config: Dict[str, Any], tool_name: str, arguments: Dict[str, Any]
) -> Dict[str, Any]:
    """Provide a clearly labelled local demo until Hello Tractor API access exists."""
    county = str(arguments.get("county") or "").strip().title()
    service_date = str(arguments.get("service_date") or "").strip()
    try:
        requested_date = date.fromisoformat(service_date)
    except ValueError as exc:
        raise AgentToolError("service_date must use YYYY-MM-DD") from exc
    if requested_date < date.today():
        raise AgentToolError("service_date cannot be in the past")
    implement = str(arguments.get("implement") or "").strip()
    if not implement:
        raise AgentToolError("implement is required")
    if tool_name == "check_tractor_availability":
        supported_counties = {"Nakuru", "Uasin Gishu", "Narok", "Kiambu", "Machakos"}
        return {
            "ok": True,
            "demo": True,
            "available": county in supported_counties,
            "county": county,
            "message": "Sample MVP availability only; this is not a live Hello Tractor booking result.",
        }
    if tool_name == "create_tractor_service_request":
        from datetime import datetime, timezone
        from uuid import uuid4

        from app.database import get_database

        if arguments.get("confirmed") is not True:
            raise AgentToolError("The caller must confirm all details before saving the request")
        farmer_name = str(arguments.get("farmer_name") or "").strip()
        phone_number = str(arguments.get("phone_number") or "").strip()
        try:
            acreage = float(arguments.get("acreage"))
        except (TypeError, ValueError) as exc:
            raise AgentToolError("acreage must be a number") from exc
        if not farmer_name or not phone_number:
            raise AgentToolError("farmer_name and phone_number are required")
        if acreage <= 0 or acreage > 100_000:
            raise AgentToolError("acreage must be greater than zero")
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
            "message": "Sample request saved. A real booking requires Hello Tractor API approval.",
        }
    raise AgentToolError(f"Unknown Hello Tractor MVP tool '{tool_name}'")
