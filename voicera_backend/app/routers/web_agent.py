"""Web voice channel for VoicERA agents.

Lets people talk to any configured agent from a browser (no telephony): the
client sends 16 kHz mono PCM16 audio, we run Sauti ASR -> LLM (the org's
OpenAI key) -> Sauti TTS, and return the spoken reply plus per-stage latency.

Reuses the same agent configs, Msingi speech services, and per-org integration
keys as the phone channel. Public (no auth) so demos can be shared.
"""

import base64
import json
import queue
import re
import time
from datetime import date
from typing import Any, Dict, Iterator, List, Optional
from urllib.parse import urlsplit

import requests
from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.services import agent_service, integration_service, knowledge_service
from app.services.agent_tools import AgentToolError, build_openai_tools, execute_tool

router = APIRouter(prefix="/web-agent", tags=["web-agent"])

DEFAULT_SYSTEM_PROMPT = (
    "Wewe ni msaidizi wa sauti anayezungumza Kiswahili sanifu. "
    "Jibu kwa ufupi, sentensi moja hadi mbili."
)

DEFAULT_LLM_MODEL = "gpt-4o-mini"
DEFAULT_MAX_TOKENS = 220
MAX_TOOL_ROUNDS = 3

# Yielded by the streaming tool loop the instant the model commits to a tool
# call, which is the only moment the channel can know a silence is coming. It
# travels through the same generator as the text deltas because the consumer is
# blocked on that generator and cannot poll anything else.
TOOL_CALL_STARTED = object()

# A tool turn is ASR, then a full LLM round that produces no speakable text,
# then the tool, then a second round before the first word. PILOT_ARCHITECTURE.md
# section 4 item 3: acknowledge immediately so the caller hears the line is
# alive while the pipeline runs. Kept to three words - it has to finish before
# the real answer is ready, or it delays what it was meant to cover.
TOOL_ACK_TEXT = {
    "sw": "Ngoja kidogo nikuangalie.",
    "en": "Let me check that.",
}

# Kiswahili markers common enough to appear in a short spoken turn. The agent's
# language rule is mirroring, so the acknowledgement has to match the caller too
# - an English caller answered in Kiswahili is a failure the docs measured. A
# code-switched turn scores as Kiswahili, which matches the mixed-in-mixed-out
# rule. Latin-script and lowercase, so casefold is enough.
_SWAHILI_MARKERS = frozenset(
    """
    na ya wa kwa ni si za la cha vya kuna nina una ana tuna wana
    nataka unataka anataka tunahitaji nahitaji unahitaji
    habari asante sawa ndio hapana tafadhali samahani karibu pole
    trekta shamba ekari mkulima kulima kupanda kuvuna bei gani lini wapi nani
    leo kesho jana wiki mwezi mwaka sasa bado tena kidogo
    nini vipi mimi wewe yeye sisi ninyi wao hii hiyo hili
    """.split()
)

# Synthesized acknowledgements, keyed by (voice, text). Two phrases per voice,
# so this is bounded by the number of configured voices. Reused across turns
# because paying TTS for the filler would spend the latency it exists to hide.
_ACK_CACHE: Dict[tuple, List[tuple]] = {}


class ConverseRequest(BaseModel):
    audio_b64: str = Field(..., description="audio, base64")
    mime_type: str = Field(
        default="audio/pcm",
        description="audio/pcm = raw 16k mono PCM16; anything else (webm/ogg/mp4/wav) is decoded with ffmpeg",
    )
    history: List[Dict[str, str]] = Field(default_factory=list)
    speak: bool = Field(
        default=True,
        description="False = return transcript+reply fast; client fetches voice via /speak",
    )


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    history: List[Dict[str, str]] = Field(default_factory=list)
    speak: bool = Field(default=False, description="also synthesize the reply")


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)


class ToolExecuteRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    arguments: Dict[str, Any] = Field(default_factory=dict)


# Realtime pipeline voices (VoxCPM ultimate-clone speakers). Agent tts_model.speaker
# values come from the turn-based Chatterbox provider and don't line up with these
# keys, so only pass one through when it happens to match; otherwise default.
REALTIME_VOICE_KEYS = {"male", "female", "female1", "female2"}
DEFAULT_REALTIME_VOICE = "male"

SEARCH_KNOWLEDGE_BASE_TOOL = {
    "type": "function",
    "name": "search_knowledge_base",
    "description": (
        "Search this agent's knowledge base for information relevant to the "
        "caller's question. Use it whenever the answer might be in uploaded "
        "documents rather than general knowledge."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What to search for."},
        },
        "required": ["query"],
    },
}


def _realtime_tools(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Flatten build_openai_tools' nested Chat-Completions schema into the
    Realtime API's flat `session.tools` shape, plus a knowledge-base tool
    when the agent has one enabled."""
    tools = [
        {"type": "function", **tool["function"]}
        for tool in build_openai_tools(config)
    ]
    document_ids = [
        str(document_id)
        for document_id in (config.get("knowledge_document_ids") or [])
        if document_id
    ]
    if config.get("knowledge_base_enabled") and document_ids:
        tools.append(SEARCH_KNOWLEDGE_BASE_TOOL)
    return tools


def _search_knowledge_base(config: Dict[str, Any], arguments: Dict[str, Any]) -> Dict[str, Any]:
    query = str(arguments.get("query") or "").strip()
    if not query:
        return {"ok": False, "error": "query is required"}
    org_id = config.get("org_id")
    document_ids = [
        str(document_id)
        for document_id in (config.get("knowledge_document_ids") or [])
        if document_id
    ]
    if not org_id or not document_ids:
        return {"ok": True, "excerpts": []}
    try:
        chunks = knowledge_service.retrieve_chunks_for_query(
            org_id=str(org_id),
            question=query,
            document_ids=document_ids,
            top_k=int(config.get("knowledge_top_k", 3) or 3),
        )
    except (knowledge_service.KnowledgeRetrievalError, TypeError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    excerpts = [
        {
            "text": str(chunk.get("text") or "")[:2000],
            "source": chunk.get("source_filename") or chunk.get("document_id") or "knowledge_base",
        }
        for chunk in chunks
        if str(chunk.get("text") or "").strip()
    ]
    return {"ok": True, "excerpts": excerpts}


def _agent_config(agent_id: str) -> Dict[str, Any]:
    doc = agent_service.fetch_agent_config_by_id(agent_id)
    if not doc:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found")
    config = dict(doc.get("agent_config") or {})
    config["org_id"] = doc.get("org_id")
    config["agent_type"] = doc.get("agent_type")
    return config


def _decode_to_pcm16k_b64(audio_bytes: bytes) -> str:
    """Decode any browser audio container (webm/ogg/mp4/wav) to 16 kHz mono
    PCM16 via ffmpeg, returned base64 for the Sauti ASR."""
    import subprocess
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as handle:
        handle.write(audio_bytes)
        src = handle.name
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", src,
             "-ac", "1", "-ar", "16000", "-f", "s16le", "-acodec", "pcm_s16le", "-"],
            capture_output=True,
            timeout=60,
        )
        if result.returncode != 0:
            raise HTTPException(
                status_code=400,
                detail=f"Could not decode audio: {result.stderr.decode('utf-8', 'ignore')[:200]}",
            )
        return base64.b64encode(result.stdout).decode("utf-8")
    finally:
        import os as _os

        _os.unlink(src)


def _msingi_headers() -> Dict[str, str]:
    if not settings.MSINGI_SPEECH_API_KEY:
        return {}
    return {"Authorization": f"Bearer {settings.MSINGI_SPEECH_API_KEY}"}


def _transcribe(audio_b64: str, language_id: str = "sw") -> str:
    url = settings.MSINGI_STT_URL.rstrip("/") + "/transcribe"
    response = requests.post(
        url,
        json={"audio_b64": audio_b64, "language_id": language_id},
        headers=_msingi_headers(),
        timeout=300,
    )
    response.raise_for_status()
    return (response.json().get("text") or "").strip()


def _llm_settings(config: Dict[str, Any]) -> tuple[str, int, float]:
    """Resolve bounded voice-friendly LLM settings from an agent config."""
    llm_config = config.get("llm_model") or {}
    args = llm_config.get("args") or {}
    model = llm_config.get("model") or DEFAULT_LLM_MODEL
    try:
        max_tokens = int(args.get("max_tokens", DEFAULT_MAX_TOKENS))
    except (TypeError, ValueError):
        max_tokens = DEFAULT_MAX_TOKENS
    try:
        temperature = float(args.get("temperature", 0.2))
    except (TypeError, ValueError):
        temperature = 0.2
    return str(model), max(64, min(max_tokens, 600)), max(0.0, min(temperature, 2.0))


def _messages_for_turn(
    config: Dict[str, Any], history: List[Dict[str, str]], transcript: str
) -> List[Dict[str, str]]:
    messages = [{"role": "system", "content": config.get("system_prompt") or DEFAULT_SYSTEM_PROMPT}]
    # Callers say "Friday" and "next week"; tools want YYYY-MM-DD. Without a date
    # anchor the model guesses, tools reject the past date, and it burns the
    # tool-round budget retrying until the turn collapses.
    today = date.today()
    messages.append(
        {
            "role": "system",
            "content": (
                f"Today is {today:%A, %d %B %Y} ({today:%Y-%m-%d}). Resolve relative dates the "
                f"caller gives you - today, tomorrow, Friday, next week - against this date, and "
                f"pass tools an absolute YYYY-MM-DD date that is not in the past. If a caller "
                f"names a weekday that has already passed this week, take them to mean the next "
                f"one. Never say a date is in the past unless the caller explicitly named one."
            ),
        }
    )
    for turn in history[-12:]:
        if turn.get("role") in ("user", "assistant") and turn.get("content"):
            messages.append({"role": turn["role"], "content": str(turn["content"])[:2000]})
    user_content = transcript
    document_ids = [
        str(document_id)
        for document_id in (config.get("knowledge_document_ids") or [])
        if document_id
    ]
    if config.get("knowledge_base_enabled") and config.get("org_id") and document_ids:
        try:
            chunks = knowledge_service.retrieve_chunks_for_query(
                org_id=str(config["org_id"]),
                question=transcript,
                document_ids=document_ids,
                top_k=int(config.get("knowledge_top_k", 3) or 3),
            )
        except (knowledge_service.KnowledgeRetrievalError, TypeError, ValueError):
            chunks = []
        excerpts = []
        for index, chunk in enumerate(chunks, start=1):
            text = str(chunk.get("text") or "").strip()
            if text:
                source = chunk.get("source_filename") or chunk.get("document_id") or "knowledge_base"
                excerpts.append(f"[Excerpt {index} | {source}]\n{text[:2000]}")
        if excerpts:
            user_content = (
                f"User question:\n{transcript}\n\nKnowledge Base excerpts:\n"
                + "\n\n".join(excerpts)
                + "\n\nUse these excerpts when relevant. Do not invent unavailable operational facts."
            )
    messages.append({"role": "user", "content": user_content})
    return messages


def _trim_to_sentence(text: str) -> str:
    """Drop a trailing half-sentence left behind by the max_tokens cap.

    The cap is easy to hit: the agent prompt requires every number spelled as
    words ("elfu tatu mia tano" rather than 3500), so replies run long. Speaking
    the fragment is worse than stopping early - the caller hears the line die
    mid-word. Keeps the fragment when there is no complete sentence to fall back
    to, since silence would be worse still.
    """
    stripped = text.rstrip()
    cut = max(stripped.rfind(mark) for mark in (".", "!", "?", "\u061f"))
    if cut == -1:
        return text
    return stripped[: cut + 1]


def _prerender_acks(config: Dict[str, Any]) -> None:
    """Fill the acknowledgement cache for this agent's voice.

    Called in the background when the UI opens a session, so the first tool
    turn does not pay synthesis for the clip that exists to hide latency.
    Failures are silent: a cache miss costs a slower first filler, and raising
    here would break opening the agent.
    """
    voice = (config.get("tts_model") or {}).get("speaker") or "default"
    for text in TOOL_ACK_TEXT.values():
        if (voice, text) in _ACK_CACHE:
            continue
        try:
            frames = list(_iter_tts_pcm(config, text))
        except Exception:
            continue
        if frames:
            _ACK_CACHE[(voice, text)] = frames


def _ack_language(transcript: str) -> str:
    """Pick the acknowledgement's language from what the caller just said.

    A heuristic, deliberately: the alternative is another model round, which
    costs the latency this exists to hide. It only ever chooses between two
    fixed phrases, so a wrong guess is one mismatched filler word, not a
    mismatched answer - the reply itself is still the model's own mirroring.
    """
    words = re.findall(r"[a-z']+", transcript.casefold())
    return "sw" if any(word in _SWAHILI_MARKERS for word in words) else "en"


def _tool_call_message(tool_calls: Any, content: Optional[str]) -> Dict[str, Any]:
    return {
        "role": "assistant",
        "content": content,
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                },
            }
            for call in tool_calls
        ],
    }


def _completion_with_tools(
    client: Any,
    config: Dict[str, Any],
    messages: List[Dict[str, Any]],
) -> str:
    """Run an OpenAI tool loop, returning the final spoken response."""
    model, max_tokens, temperature = _llm_settings(config)
    tools = build_openai_tools(config)

    for tool_round in range(MAX_TOOL_ROUNDS + 1):
        completion = client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            **({"tools": tools, "tool_choice": "auto"} if tools else {}),
        )
        choice = completion.choices[0]
        tool_calls = choice.message.tool_calls or []
        if not tool_calls:
            reply = (choice.message.content or "").strip()
            if not reply:
                raise RuntimeError("empty completion")
            if choice.finish_reason == "length":
                reply = _trim_to_sentence(reply) or reply
            return reply

        if tool_round == MAX_TOOL_ROUNDS:
            raise RuntimeError("tool-call limit reached")

        messages.append(_tool_call_message(tool_calls, choice.message.content))
        for tool_call in tool_calls:
            try:
                arguments = json.loads(tool_call.function.arguments or "{}")
                if not isinstance(arguments, dict):
                    raise AgentToolError("Tool arguments must be a JSON object")
                result = execute_tool(config, tool_call.function.name, arguments)
            except (AgentToolError, json.JSONDecodeError) as exc:
                result = {"ok": False, "error": str(exc)}
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
    raise RuntimeError("tool-call limit reached")


def _stream_completion_with_tools(
    client: Any,
    config: Dict[str, Any],
    messages: List[Dict[str, Any]],
    state: Optional[Dict[str, Any]] = None,
) -> Iterator[Any]:
    """Stream text while still supporting one or more OpenAI tool-call rounds.

    Yields text deltas as strings, plus the ``TOOL_CALL_STARTED`` sentinel once
    per turn when the model first commits to calling a tool. Consumers that only
    want text should skip anything that is not a ``str``.

    ``state`` carries out-of-band facts about the stream that cannot travel as
    text deltas - currently only whether the reply hit the token cap, which the
    caller needs before it synthesizes the tail.
    """
    model, max_tokens, temperature = _llm_settings(config)
    tools = build_openai_tools(config)
    announced = False

    for tool_round in range(MAX_TOOL_ROUNDS + 1):
        stream = client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            tools=tools,
            tool_choice="auto",
            stream=True,
        )
        content_parts: List[str] = []
        calls: Dict[int, Dict[str, Any]] = {}
        for chunk in stream:
            if not chunk.choices:
                continue
            if state is not None and getattr(chunk.choices[0], "finish_reason", None) == "length":
                state["truncated"] = True
            delta = chunk.choices[0].delta
            if delta.content:
                content_parts.append(delta.content)
                yield delta.content
            for call in delta.tool_calls or []:
                # Fires on the first fragment, long before the arguments JSON
                # has finished streaming. Once per turn: a second "let me check"
                # in the middle of an answer sounds broken, not attentive.
                if not announced and not content_parts:
                    announced = True
                    yield TOOL_CALL_STARTED
                entry = calls.setdefault(
                    call.index,
                    {
                        "id": "",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                if call.id:
                    entry["id"] += call.id
                if call.function:
                    if call.function.name:
                        entry["function"]["name"] += call.function.name
                    if call.function.arguments:
                        entry["function"]["arguments"] += call.function.arguments

        if not calls:
            if not content_parts:
                raise RuntimeError("empty completion")
            return
        if tool_round == MAX_TOOL_ROUNDS:
            raise RuntimeError("tool-call limit reached")

        ordered_calls = [calls[index] for index in sorted(calls)]
        messages.append(
            {
                "role": "assistant",
                "content": "".join(content_parts) or None,
                "tool_calls": ordered_calls,
            }
        )
        for tool_call in ordered_calls:
            try:
                arguments = json.loads(tool_call["function"]["arguments"] or "{}")
                if not isinstance(arguments, dict):
                    raise AgentToolError("Tool arguments must be a JSON object")
                result = execute_tool(config, tool_call["function"]["name"], arguments)
            except (AgentToolError, json.JSONDecodeError) as exc:
                result = {"ok": False, "error": str(exc)}
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call["id"],
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
    raise RuntimeError("tool-call limit reached")


def _llm_reply(
    config: Dict[str, Any], history: List[Dict[str, str]], transcript: str
) -> tuple[str, bool, Optional[str]]:
    org_id = config.get("org_id")
    api_key = integration_service.get_openai_api_key_for_org(org_id) if org_id else None
    if not api_key:
        return (f"Nimekusikia ukisema: {transcript}", False,
                "OpenAI key haijawekwa kwenye Integrations")
    try:
        from openai import OpenAI

        # Explicit timeout: the SDK default is 600s, which would leave a
        # stalled turn hanging in "Inafikiria..." for ten minutes with the
        # streaming reader never reaching `done` on the frontend.
        client = OpenAI(api_key=api_key, timeout=30.0)
        reply = _completion_with_tools(client, config, _messages_for_turn(config, history, transcript))
        # If the cap was still hit, never speak a half-sentence: trim to the
        # last complete sentence boundary.
        return reply, True, None
    except Exception as exc:  # keep the voice loop alive on any LLM failure
        return f"Nimekusikia ukisema: {transcript}", False, f"LLM error: {exc}"


def _tts_ready_text(text: str) -> str:
    """Make LLM output speakable: drop markdown, list markers, links, emoji.

    Agents whose prompts lack voice rules produce numbered lists and **bold**;
    reading that aloud wastes synthesis time and sounds broken.
    """
    t = text
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"\*([^*\n]+)\*", r"\1", t)
    t = re.sub(r"__([^_]+)__", r"\1", t)
    t = re.sub(r"^#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", t, flags=re.M)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"[\U0001F300-\U0001FAFF☀-➿️]", "", t)
    return re.sub(r"[ \t]+", " ", t).strip()


def _synthesize(config: Dict[str, Any], text: str) -> Optional[str]:
    text = _tts_ready_text(text)
    if not text:
        return None
    url = settings.MSINGI_TTS_URL.rstrip("/") + "/tts"
    tts_config = config.get("tts_model") or {}
    payload = {
        "text": text,
        "speaker": tts_config.get("speaker") or "default",
        "description": tts_config.get("description") or "A clear, natural Swahili voice.",
    }
    response = requests.post(url, json=payload, headers=_msingi_headers(), timeout=600)
    response.raise_for_status()
    if not response.content:
        return None
    return base64.b64encode(response.content).decode("utf-8")


def _uses_nanovllm_tts(config: Dict[str, Any]) -> bool:
    provider = str((config.get("tts_model") or {}).get("name") or "").lower()
    if provider in {"nanovllmvoxcpm", "nano-vllm-voxcpm"}:
        return bool(settings.NANOVLLM_VOXCPM_URL)
    # Existing production agents were created with the Msingi provider before
    # Nano was introduced. Once an operator configures the Nano endpoint, use
    # it for those agents too instead of silently leaving the faster path idle.
    return provider == "msingi" and bool(settings.NANOVLLM_VOXCPM_URL)


def _iter_tts_pcm(config: Dict[str, Any], text: str):
    """Yield PCM16 chunks from the configured streaming TTS service."""
    text = _tts_ready_text(text)
    if not text:
        return
    tts_config = config.get("tts_model") or {}
    if _uses_nanovllm_tts(config):
        base_url = settings.NANOVLLM_VOXCPM_URL.rstrip("/")
        if not base_url:
            raise RuntimeError("NANOVLLM_VOXCPM_URL is not configured")
        response = requests.post(
            f"{base_url}/generate",
            json={"target_text": text, "response_format": "pcm"},
            stream=True,
            timeout=120,
        )
        response.raise_for_status()
        sample_rate = int(response.headers.get("X-Audio-Sample-Rate", "16000"))
        for chunk in response.iter_content(chunk_size=8192):
            if chunk:
                yield chunk, sample_rate
        return

    response = requests.post(
        settings.MSINGI_TTS_URL.rstrip("/") + "/tts/stream",
        json={
            "text": text,
            "speaker": tts_config.get("speaker") or "default",
            "description": tts_config.get("description") or "A clear, natural Swahili voice.",
        },
        headers=_msingi_headers(),
        stream=True,
        timeout=120,
    )
    response.raise_for_status()
    for line in response.iter_lines(decode_unicode=True):
        if not line:
            continue
        event = json.loads(line)
        if event.get("error"):
            raise RuntimeError(str(event["error"]))
        if event.get("audio"):
            yield base64.b64decode(event["audio"]), int(event.get("sample_rate", 16000))


@router.get("/{agent_id}")
def get_web_agent(agent_id: str, background_tasks: BackgroundTasks) -> Dict[str, Any]:
    """Public metadata for initializing the web voice UI."""
    config = _agent_config(agent_id)
    org_id = config.get("org_id")
    if build_openai_tools(config):
        background_tasks.add_task(_prerender_acks, config)
    return {
        "agent_id": agent_id,
        "agent_type": config.get("agent_type"),
        "language": config.get("language"),
        "greeting_message": config.get("greeting_message") or "Habari! Nikusaidieje?",
        "voice": (config.get("tts_model") or {}).get("speaker") or "default",
        "llm_configured": bool(
            org_id and integration_service.get_openai_api_key_for_org(org_id)
        ),
    }


@router.get("/{agent_id}/realtime-session")
def realtime_session(agent_id: str) -> Dict[str, Any]:
    """Bootstrap info for the realtime (streaming) voice transport: where to
    connect and what `session.update` to send right after opening the socket.

    No secrets here — just the wss URL plus this agent's persona/tool schema,
    safe to hand to the browser. Tool *execution* (and any partner secrets)
    stays server-side via /execute-tool.
    """
    config = _agent_config(agent_id)
    voice = (config.get("tts_model") or {}).get("speaker") or ""
    voice = voice.lower() if voice.lower() in REALTIME_VOICE_KEYS else DEFAULT_REALTIME_VOICE
    return {
        "wss_url": settings.REALTIME_WSS_URL,
        "instructions": config.get("system_prompt") or DEFAULT_SYSTEM_PROMPT,
        "voice": voice,
        "greeting": config.get("greeting_message") or "Habari! Nikusaidieje?",
        "tools": _realtime_tools(config),
    }


@router.post("/{agent_id}/execute-tool")
def execute_tool_endpoint(agent_id: str, request: ToolExecuteRequest) -> Dict[str, Any]:
    """Run one function-call requested by the realtime pipeline over the
    browser's WebSocket. Keeps partner secrets and the host allowlist
    server-side even though the audio socket itself is browser-to-Modal."""
    config = _agent_config(agent_id)
    if request.name == "search_knowledge_base":
        return _search_knowledge_base(config, request.arguments)
    try:
        return execute_tool(config, request.name, request.arguments)
    except AgentToolError as exc:
        return {"ok": False, "error": str(exc)}


@router.post("/{agent_id}/chat")
def chat(agent_id: str, request: ChatRequest) -> Dict[str, Any]:
    """Text conversation turn (instant - no audio). Optionally speaks the reply."""
    config = _agent_config(agent_id)
    t0 = time.perf_counter()
    reply, llm_used, error = _llm_reply(config, request.history, request.message)
    llm_s = time.perf_counter() - t0

    audio_b64 = None
    tts_s = None
    if request.speak:
        t1 = time.perf_counter()
        try:
            audio_b64 = _synthesize(config, reply)
        except Exception as exc:
            error = f"{error + ' | ' if error else ''}TTS error: {exc}"
        tts_s = round(time.perf_counter() - t1, 2)

    return {
        "reply": reply,
        "llm_used": llm_used,
        "audio_b64": audio_b64,
        "timings": {"llm_s": round(llm_s, 2), **({"tts_s": tts_s} if tts_s is not None else {})},
        "error": error,
    }


class StreamRequest(BaseModel):
    message: Optional[str] = Field(default=None, max_length=4000)
    audio_b64: Optional[str] = None
    mime_type: str = "audio/wav"
    history: List[Dict[str, str]] = Field(default_factory=list)
    speak: bool = True


@router.post("/{agent_id}/stream")
def stream_turn(agent_id: str, request: StreamRequest):
    """One streaming conversation turn, the way modern voice modes do it:

    NDJSON events - transcript first (voice input), then LLM token deltas as
    they generate, and per-sentence TTS audio pipelined so the first sentence
    is speaking while the rest is still being generated.
    """
    config = _agent_config(agent_id)

    def ev(obj: Dict[str, Any]) -> str:
        return json.dumps(obj, ensure_ascii=False) + "\n"

    def gen():
        import concurrent.futures

        t_start = time.perf_counter()
        transcript = (request.message or "").strip()
        asr_s = None

        if request.audio_b64:
            audio_bytes = base64.b64decode(request.audio_b64)
            if len(audio_bytes) < 2000:
                yield ev({"type": "error", "error": "Sauti fupi mno / audio too short"})
                return
            try:
                pcm_b64 = (
                    request.audio_b64
                    if request.mime_type in ("audio/pcm", "pcm16")
                    else _decode_to_pcm16k_b64(audio_bytes)
                )
                t0 = time.perf_counter()
                transcript = _transcribe(pcm_b64, config.get("language_id", "sw"))
                asr_s = round(time.perf_counter() - t0, 2)
            except HTTPException as exc:
                yield ev({"type": "error", "error": str(exc.detail)})
                return
            except Exception as exc:
                yield ev({"type": "error", "error": f"ASR error: {exc}"})
                return
            if not transcript:
                yield ev({"type": "error", "error": "Sikukusikia / no speech recognized",
                          "asr_s": asr_s})
                return
            yield ev({"type": "transcript", "text": transcript, "asr_s": asr_s})

        if not transcript:
            yield ev({"type": "error", "error": "Empty message"})
            return

        org_id = config.get("org_id")
        api_key = integration_service.get_openai_api_key_for_org(org_id) if org_id else None

        # Serialize synthesis: the GPU processes concurrent requests by sharing
        # capacity, so overlapping sentence 2 with sentence 1 delays the first
        # audio - which is the only latency the user actually feels. Generation
        # runs at ~1x realtime, so later sentences still keep up with playback.
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        audio_jobs: List[queue.Queue] = []
        emitted = 0
        first_audio_s: Optional[float] = None
        tts_error: Optional[str] = None

        def start_synthesis(text: str) -> None:
            events: queue.Queue = queue.Queue()

            def synth() -> None:
                try:
                    for audio, sample_rate in _iter_tts_pcm(config, text):
                        events.put((audio, sample_rate))
                except Exception as exc:
                    events.put(exc)
                finally:
                    events.put(None)

            audio_jobs.append(events)
            executor.submit(synth)

        def acknowledge() -> None:
            """Speak a short filler while a tool round runs.

            Only from cache. Synthesizing here would not help: the tool round
            runs inside the delta generator, so this loop is blocked and cannot
            drain a queue that fills while it waits - the audio would arrive at
            the same moment the real answer does, having delayed it. A cached
            clip goes into the queue whole and is emitted before we block.

            The cache is filled by `_prerender_acks` when the UI opens the
            session, which is seconds before anyone speaks. A miss means that
            failed, so this turn simply goes without.
            """
            if not request.speak or audio_jobs:
                return
            text = TOOL_ACK_TEXT[_ack_language(transcript)]
            voice = (config.get("tts_model") or {}).get("speaker") or "default"
            frames = _ACK_CACHE.get((voice, text))
            if not frames:
                return
            events: queue.Queue = queue.Queue()
            for frame in frames:
                events.put(frame)
            events.put(None)
            audio_jobs.append(events)

        def ready_events(block: bool):
            """Forward TTS PCM as it is generated, preserving sentence order."""
            nonlocal emitted, first_audio_s, tts_error
            while emitted < len(audio_jobs):
                events = audio_jobs[emitted]
                try:
                    item = events.get(timeout=120 if block else 0)
                except queue.Empty:
                    break
                if item is None:
                    emitted += 1
                    continue
                if isinstance(item, Exception):
                    tts_error = f"TTS error: {item}"
                    emitted += 1
                    continue
                audio, sample_rate = item
                if first_audio_s is None:
                    first_audio_s = round(time.perf_counter() - t_start, 2)
                yield ev(
                    {
                        "type": "audio_chunk",
                        "audio_b64": base64.b64encode(audio).decode("utf-8"),
                        "sample_rate": sample_rate,
                    }
                )

        reply = ""
        llm_used = False
        error: Optional[str] = None
        t1 = time.perf_counter()

        if not api_key:
            reply = f"Nimekusikia ukisema: {transcript}"
            error = "OpenAI key haijawekwa kwenye Integrations"
            yield ev({"type": "delta", "text": reply})
            if request.speak:
                start_synthesis(reply)
        else:
            try:
                from openai import OpenAI

                # Explicit timeout: the SDK default is 600s, which would leave a
                # stalled turn hanging in "Inafikiria..." for ten minutes with the
                # streaming reader never reaching `done` on the frontend.
                client = OpenAI(api_key=api_key, timeout=30.0)
                sentence_buf = ""
                tools = build_openai_tools(config)
                stream_state: Dict[str, Any] = {}
                if tools:
                    deltas = _stream_completion_with_tools(
                        client,
                        config,
                        _messages_for_turn(config, request.history, transcript),
                        stream_state,
                    )
                else:
                    model, max_tokens, temperature = _llm_settings(config)
                    completion = client.chat.completions.create(
                        model=model,
                        messages=_messages_for_turn(config, request.history, transcript),
                        max_tokens=max_tokens,
                        temperature=temperature,
                        stream=True,
                    )

                    def plain_deltas() -> Iterator[str]:
                        for chunk in completion:
                            if not chunk.choices:
                                continue
                            if getattr(chunk.choices[0], "finish_reason", None) == "length":
                                stream_state["truncated"] = True
                            delta = (
                                chunk.choices[0].delta.content
                                if chunk.choices[0].delta
                                else None
                            )
                            if delta:
                                yield delta

                    deltas = plain_deltas()
                llm_used = True
                for delta in deltas:
                    if delta is TOOL_CALL_STARTED:
                        # The model has committed to a tool. Nothing speakable
                        # will arrive until the round after next, so fill the
                        # gap now rather than leaving the caller on a dead line.
                        acknowledge()
                        yield from ready_events(block=False)
                        continue
                    reply += delta
                    sentence_buf += delta
                    yield ev({"type": "delta", "text": delta})
                    # Pipeline TTS. First chunk breaks at the first clause
                    # boundary so speech starts on a short phrase (best
                    # time-to-first-audio). Later chunks accumulate to ~90+
                    # chars before synthesis: every TTS call pays a fixed
                    # overhead (the reference clip is re-encoded per call), so
                    # many short sentences cost far more total time than a few
                    # grouped ones.
                    while request.speak:
                        pattern = (
                            r"^(.{12,}?[,;:.!?])(\s+)" if not audio_jobs
                            else r"^(.{90,}?[.!?])(\s+)"
                        )
                        match = re.search(pattern, sentence_buf, flags=re.S)
                        if not match:
                            break
                        sentence = match.group(1).strip()
                        sentence_buf = sentence_buf[match.end():]
                        if sentence:
                            start_synthesis(sentence)
                    yield from ready_events(block=False)
                tail = sentence_buf.strip()
                if stream_state.get("truncated") and tail:
                    # The cap cut the reply mid-sentence. Drop the fragment
                    # rather than speaking it, and correct `reply` so the
                    # bubble and the stored history match what was said.
                    kept = _trim_to_sentence(reply)
                    if kept.strip():
                        tail = ""
                        reply = kept
                if request.speak and tail:
                    start_synthesis(tail)
            except Exception as exc:
                error = f"LLM error: {exc}"
                if not reply:
                    llm_used = False
                    reply = f"Nimekusikia ukisema: {transcript}"
                    yield ev({"type": "delta", "text": reply})
                    if request.speak:
                        start_synthesis(reply)

        llm_s = round(time.perf_counter() - t1, 2)
        yield from ready_events(block=True)
        executor.shutdown(wait=False)
        if tts_error and not error:
            error = tts_error

        timings: Dict[str, Any] = {"llm_s": llm_s,
                                   "total_s": round(time.perf_counter() - t_start, 2)}
        if asr_s is not None:
            timings["asr_s"] = asr_s
        if first_audio_s is not None:
            timings["ttfa_s"] = first_audio_s
        yield ev({"type": "done", "reply": reply, "llm_used": llm_used,
                  "error": error, "timings": timings})

    return StreamingResponse(
        gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{agent_id}/speak")
def speak(agent_id: str, request: SpeakRequest) -> Dict[str, Any]:
    """Synthesize text in the agent's voice. Used by the UI as a background
    fetch so text replies are never blocked by TTS (incl. GPU cold starts)."""
    config = _agent_config(agent_id)
    t0 = time.perf_counter()
    try:
        audio_b64 = _synthesize(config, request.text)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"TTS error: {exc}")
    return {"audio_b64": audio_b64, "tts_s": round(time.perf_counter() - t0, 2)}


@router.post("/{agent_id}/converse")
def converse(agent_id: str, request: ConverseRequest) -> Dict[str, Any]:
    """One conversation turn: audio in -> transcript, spoken reply, timings."""
    config = _agent_config(agent_id)
    audio_bytes = base64.b64decode(request.audio_b64)
    if len(audio_bytes) < 2000:
        return {"transcript": "", "reply": "", "audio_b64": None,
                "llm_used": False, "error": "Sauti fupi mno / audio too short"}

    pcm_b64 = request.audio_b64
    if request.mime_type not in ("audio/pcm", "pcm16"):
        pcm_b64 = _decode_to_pcm16k_b64(audio_bytes)

    t0 = time.perf_counter()
    try:
        transcript = _transcribe(pcm_b64, config.get("language_id", "sw"))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ASR error: {exc}")
    asr_s = time.perf_counter() - t0

    if not transcript:
        return {"transcript": "", "reply": "", "audio_b64": None,
                "llm_used": False, "error": "Sikukusikia / no speech recognized",
                "timings": {"asr_s": round(asr_s, 2)}}

    t1 = time.perf_counter()
    reply, llm_used, error = _llm_reply(config, request.history, transcript)
    llm_s = time.perf_counter() - t1

    audio_b64 = None
    tts_s = 0.0
    if request.speak:
        t2 = time.perf_counter()
        try:
            audio_b64 = _synthesize(config, reply)
        except Exception as exc:
            error = f"{error + ' | ' if error else ''}TTS error: {exc}"
        tts_s = time.perf_counter() - t2

    return {
        "transcript": transcript,
        "reply": reply,
        "llm_used": llm_used,
        "audio_b64": audio_b64,
        "timings": {
            "asr_s": round(asr_s, 2),
            "llm_s": round(llm_s, 2),
            **({"tts_s": round(tts_s, 2)} if request.speak else {}),
            "total_s": round(asr_s + llm_s + tts_s, 2),
        },
        "error": error,
    }


@router.post("/warmup")
def warmup(background_tasks: BackgroundTasks) -> Dict[str, Any]:
    """Fire-and-forget pings that wake the GPU speech containers, so the
    first spoken turn doesn't pay the cold-start. Called when a chat opens."""

    def _ping(url: str, headers: Optional[Dict[str, str]] = None) -> None:
        try:
            requests.get(url.rstrip("/") + "/health", headers=headers or {}, timeout=300)
        except Exception:
            pass

    background_tasks.add_task(_ping, settings.MSINGI_STT_URL, _msingi_headers())
    background_tasks.add_task(_ping, settings.MSINGI_TTS_URL, _msingi_headers())
    if settings.NANOVLLM_VOXCPM_URL:
        background_tasks.add_task(_ping, settings.NANOVLLM_VOXCPM_URL)
    realtime = urlsplit(settings.REALTIME_WSS_URL)
    if realtime.hostname and realtime.scheme in {"ws", "wss"}:
        scheme = "https" if realtime.scheme == "wss" else "http"
        background_tasks.add_task(_ping, f"{scheme}://{realtime.netloc}")
    return {"status": "warming"}
