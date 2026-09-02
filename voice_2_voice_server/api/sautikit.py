"""Sautikit telephony adapter for Voicera's realtime agent pipeline."""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import quote, urlencode, urlparse, urlunparse
from xml.sax.saxutils import quoteattr

import requests
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse, Response
from loguru import logger
from pydantic import BaseModel, Field
from starlette.websockets import WebSocketDisconnect

from .backend_utils import (
    create_meeting_in_backend,
    fetch_agent_config_from_backend,
    update_meeting_end_time,
)


router = APIRouter(prefix="/sautikit", tags=["sautikit"])

SAUTIKIT_SUBPROTOCOL = "audio.drachtio.org"
SAUTIKIT_SAMPLE_RATE = 16000


class SautikitOutboundCallRequest(BaseModel):
    """Place a Sautikit call that hands the answered leg to a Voicera agent."""

    customer_number: str = Field(min_length=8, max_length=32)
    agent_id: str = Field(min_length=1, max_length=200)
    caller_id: Optional[str] = Field(default=None, min_length=8, max_length=32)
    client_request_id: Optional[str] = Field(default=None, max_length=5000)


def _sautikit_api_base() -> str:
    return os.getenv("SAUTIKIT_API_BASE", "https://api.sautikit.com").rstrip("/")


def _public_http_base() -> str:
    value = os.getenv("SAUTIKIT_PUBLIC_URL") or os.getenv("JOHNAIC_SERVER_URL")
    if not value:
        raise HTTPException(
            status_code=503,
            detail="SAUTIKIT_PUBLIC_URL or JOHNAIC_SERVER_URL is not configured",
        )
    return value.rstrip("/")


def _public_websocket_base() -> str:
    value = os.getenv("SAUTIKIT_WEBSOCKET_URL") or os.getenv("JOHNAIC_WEBSOCKET_URL")
    if value:
        return value.rstrip("/")

    parsed = urlparse(_public_http_base())
    scheme = "wss" if parsed.scheme == "https" else "ws"
    return urlunparse((scheme, parsed.netloc, parsed.path.rstrip("/"), "", "", ""))


def _callback_token() -> str:
    token = os.getenv("SAUTIKIT_CALLBACK_TOKEN")
    if not token:
        raise HTTPException(
            status_code=503,
            detail="SAUTIKIT_CALLBACK_TOKEN is not configured",
        )
    return token


def _require_callback_token(provided: Optional[str]) -> None:
    expected = _callback_token()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid Sautikit callback token")


def _stream_secret() -> str:
    secret = os.getenv("SAUTIKIT_STREAM_SECRET") or os.getenv("SAUTIKIT_CALLBACK_TOKEN")
    if not secret:
        raise HTTPException(
            status_code=503,
            detail="SAUTIKIT_STREAM_SECRET or SAUTIKIT_CALLBACK_TOKEN is not configured",
        )
    return secret


def _stream_signature(agent_id: str, call_id: str, expires: int) -> str:
    message = f"{agent_id}\n{call_id}\n{expires}".encode("utf-8")
    digest = hmac.new(_stream_secret().encode("utf-8"), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _verify_stream_signature(
    agent_id: str,
    call_id: str,
    expires: int,
    signature: str,
) -> bool:
    if expires < int(time.time()) or expires > int(time.time()) + 600:
        return False
    expected = _stream_signature(agent_id, call_id, expires)
    return hmac.compare_digest(signature, expected)


def _voice_callback_url(agent_id: str) -> str:
    query = urlencode({"agent_id": agent_id, "token": _callback_token()})
    return f"{_public_http_base()}/sautikit/voice?{query}"


def _events_callback_url(agent_id: str) -> str:
    query = urlencode({"agent_id": agent_id, "token": _callback_token()})
    return f"{_public_http_base()}/sautikit/events?{query}"


def build_stream_xml(agent_id: str, call_id: str) -> str:
    """Build the exact Sautikit Stream response for a Voicera call."""
    expires = int(time.time()) + 300
    stream_query = urlencode(
        {
            "call_id": call_id,
            "expires": expires,
            "signature": _stream_signature(agent_id, call_id, expires),
        }
    )
    stream_url = (
        f"{_public_websocket_base()}/sautikit/stream/{quote(agent_id, safe='')}"
        f"?{stream_query}"
    )
    status_url = _events_callback_url(agent_id)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"<Stream name={quoteattr('voicera')} "
        f"url={quoteattr(stream_url)} "
        f"track={quoteattr('inbound_track')} "
        f"connect={quoteattr('true')} "
        f"outputSamplingRate={quoteattr(str(SAUTIKIT_SAMPLE_RATE))} "
        f"bidirectionalSamplingRate={quoteattr(str(SAUTIKIT_SAMPLE_RATE))} "
        f"statusCallback={quoteattr(status_url)} "
        f"statusEvents={quoteattr('stream-started stream-stopped stream-error')} />"
        "</Response>"
    )


async def _request_payload(request: Request) -> dict[str, Any]:
    content_type = request.headers.get("content-type", "").lower()
    try:
        if "application/json" in content_type:
            payload = await request.json()
            return payload if isinstance(payload, dict) else {}
        form = await request.form()
        return {key: str(value) for key, value in form.items()}
    except Exception as exc:
        logger.warning(f"Could not parse Sautikit callback payload: {exc}")
        return {}


def _flatten_event(payload: dict[str, Any]) -> dict[str, Any]:
    nested = payload.get("data")
    if isinstance(nested, dict):
        return {**payload, **nested}
    return payload


def _value(payload: dict[str, Any], *names: str, default: str = "") -> str:
    lowered = {str(key).lower(): value for key, value in payload.items()}
    for name in names:
        value = payload.get(name)
        if value is None:
            value = lowered.get(name.lower())
        if value not in (None, ""):
            return str(value)
    return default


def _call_id(payload: dict[str, Any]) -> str:
    return _value(
        payload,
        "call_id",
        "sessionId",
        "session_id",
        "pbx_call_id",
        "CallUUID",
        default=f"SK_{uuid.uuid4().hex}",
    )


def _terminal_callback(payload: dict[str, Any]) -> bool:
    active = _value(payload, "isActive", "is_active").lower()
    state = _value(payload, "callSessionState", "state", "status", "event").lower()
    return active in {"0", "false"} or state in {
        "completed",
        "failed",
        "busy",
        "missed",
        "no-answer",
        "no_answer",
    }


@router.api_route("/voice", methods=["GET", "POST"])
async def voice_callback(
    request: Request,
    agent_id: Optional[str] = None,
    token: Optional[str] = None,
):
    """Return a live Sautikit Stream that runs the selected Voicera agent."""
    _require_callback_token(token)
    payload = _flatten_event(await _request_payload(request))
    if _terminal_callback(payload):
        return Response(status_code=200)

    resolved_agent_id = agent_id or os.getenv("SAUTIKIT_DEFAULT_AGENT_ID")
    if not resolved_agent_id:
        raise HTTPException(status_code=400, detail="agent_id is required")

    call_id = _call_id(payload)
    logger.info(f"Sautikit voice callback: call={call_id} agent={resolved_agent_id}")
    return Response(
        content=build_stream_xml(resolved_agent_id, call_id),
        media_type="application/xml",
    )


class MixedFrameWebSocket:
    """Expose only binary audio to Pipecat while accepting Sautikit text frames."""

    def __init__(self, websocket: WebSocket):
        self._websocket = websocket

    async def iter_bytes(self):
        try:
            while True:
                message = await self._websocket.receive()
                if message.get("type") == "websocket.disconnect":
                    return
                audio = message.get("bytes")
                if audio is not None:
                    yield audio
                    continue
                text = message.get("text")
                if text:
                    try:
                        logger.debug("Sautikit stream metadata: {}", json.loads(text))
                    except json.JSONDecodeError:
                        logger.debug("Ignoring Sautikit stream text frame")
        except WebSocketDisconnect:
            return

    def __getattr__(self, name: str):
        return getattr(self._websocket, name)


@router.websocket("/stream/{agent_id}")
async def audio_stream(
    websocket: WebSocket,
    agent_id: str,
    call_id: str,
    expires: int,
    signature: str,
):
    """Bridge Sautikit PCM to the existing Voicera Pipecat pipeline."""
    if not _verify_stream_signature(agent_id, call_id, expires, signature):
        await websocket.close(code=1008)
        return

    offered = {
        item.strip()
        for item in websocket.headers.get("sec-websocket-protocol", "").split(",")
        if item.strip()
    }
    if SAUTIKIT_SUBPROTOCOL not in offered:
        await websocket.close(code=1002)
        return

    await websocket.accept(subprotocol=SAUTIKIT_SUBPROTOCOL)
    agent_config = await fetch_agent_config_from_backend(agent_id)
    if not agent_config:
        logger.error(f"Sautikit agent config not found: {agent_id}")
        await websocket.close(code=1008)
        return

    agent_config.setdefault("agent_id", agent_id)
    agent_type = agent_config.get("agent_type") or agent_id
    logger.info(f"Sautikit stream connected: call={call_id} agent={agent_id}")

    from .bot import sautikit_bot

    try:
        await sautikit_bot(
            MixedFrameWebSocket(websocket),
            call_id,
            agent_type,
            agent_config,
        )
    except Exception as exc:
        logger.error(f"Sautikit stream failed for {call_id}: {exc}")
        if websocket.client_state.name == "CONNECTED":
            await websocket.close(code=1011)


async def _process_call_event(payload: dict[str, Any], agent_id: Optional[str]) -> None:
    payload = _flatten_event(payload)
    call_id = _call_id(payload)
    state = _value(payload, "event", "type", "callSessionState", "status").lower()
    event_time = _value(payload, "eventTime", "created_at") or datetime.now(
        timezone.utc
    ).isoformat()
    resolved_agent_id = agent_id or os.getenv("SAUTIKIT_DEFAULT_AGENT_ID")
    if not resolved_agent_id:
        logger.warning(f"Sautikit event has no agent mapping: call={call_id}")
        return

    if state in {"ringing", "started", "call.started"}:
        agent_config = await fetch_agent_config_from_backend(resolved_agent_id)
        if agent_config:
            meeting = {
                "meeting_id": call_id,
                "agent_type": agent_config.get("agent_type") or resolved_agent_id,
                "org_id": agent_config.get("org_id"),
                "start_time_utc": event_time,
                "end_time_utc": "",
                "inbound": _value(payload, "direction").lower() == "inbound",
                "from_number": _value(payload, "callerNumber", "from", "From"),
                "to_number": _value(payload, "destinationNumber", "to", "To"),
                "created_at": event_time,
                "call_busy": False,
            }
            await create_meeting_in_backend(
                {key: value for key, value in meeting.items() if value is not None}
            )

    if state in {
        "completed",
        "failed",
        "busy",
        "missed",
        "no-answer",
        "call.completed",
        "call.failed",
        "stream-stopped",
        "stream-error",
        "streamstopped",
        "streamerror",
    }:
        await update_meeting_end_time(call_id, event_time)


@router.post("/events")
async def call_events(
    request: Request,
    background_tasks: BackgroundTasks,
    agent_id: Optional[str] = None,
    token: Optional[str] = None,
):
    """Acknowledge number lifecycle and Stream status callbacks immediately."""
    _require_callback_token(token)
    payload = await _request_payload(request)
    call_id = _call_id(_flatten_event(payload))
    state = _value(_flatten_event(payload), "event", "type", "callSessionState", "status")
    logger.info(f"Sautikit event: call={call_id} state={state or 'unknown'}")
    background_tasks.add_task(_process_call_event, payload, agent_id)
    return {"received": True}


def _api_headers(idempotency_key: Optional[str] = None) -> dict[str, str]:
    api_key = os.getenv("SAUTIKIT_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="SAUTIKIT_API_KEY is not configured")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def _require_internal_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> None:
    expected = os.getenv("INTERNAL_API_KEY")
    if not expected:
        raise HTTPException(status_code=503, detail="INTERNAL_API_KEY is not configured")
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid internal API key")


def _decode_api_response(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {"message": response.text}


@router.post("/call", dependencies=[Depends(_require_internal_api_key)])
async def outbound_call(request: SautikitOutboundCallRequest):
    """Place an outbound call through the canonical POST /v1/calls endpoint."""
    from_number = request.caller_id or os.getenv("SAUTIKIT_FROM_NUMBER")
    if not from_number:
        raise HTTPException(status_code=503, detail="SAUTIKIT_FROM_NUMBER is not configured")

    correlation_id = request.client_request_id or f"voicera-{uuid.uuid4()}"
    idempotency_key = "voicera-" + hashlib.sha256(
        correlation_id.encode("utf-8")
    ).hexdigest()[:48]
    payload = {
        "from": from_number,
        "to": [request.customer_number],
        "client_request_id": correlation_id,
        "voice_callback_url": _voice_callback_url(request.agent_id),
    }

    response = await asyncio.to_thread(
        requests.post,
        f"{_sautikit_api_base()}/v1/calls",
        headers=_api_headers(idempotency_key),
        json=payload,
        timeout=30,
    )
    data = _decode_api_response(response)
    if not response.ok:
        raise HTTPException(status_code=response.status_code, detail=data)
    return JSONResponse(status_code=response.status_code, content=data)


@router.get("/calls/{call_id}", dependencies=[Depends(_require_internal_api_key)])
async def get_call(call_id: str):
    """Fetch the latest/final Sautikit call state via GET /v1/calls/{id}."""
    response = await asyncio.to_thread(
        requests.get,
        f"{_sautikit_api_base()}/v1/calls/{quote(call_id, safe='')}",
        headers=_api_headers(),
        timeout=20,
    )
    data = _decode_api_response(response)
    if not response.ok:
        raise HTTPException(status_code=response.status_code, detail=data)
    return data
