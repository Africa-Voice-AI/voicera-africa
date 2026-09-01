"""Seed one organization with the Hello Tractor sample agent and knowledge base.

Run from ``voicera_backend`` after adding that organization's OpenAI key in
Integrations: ``python -m scripts.seed_hello_tractor_mvp --org-id ORG_ID``.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

# Keep the seed data beside this script: Render builds from ``voicera_backend``
# and therefore cannot see files stored at the repository-level ``examples/``.
KNOWLEDGE_FILE = Path(__file__).with_name("hello_tractor_mvp_knowledge.md")
AGENT_ID = "hello_tractor_mvp"

# The caller decides the language of the call, not the agent. Kenyan callers mix
# Kiswahili and English freely within one sentence and the ASR transcribes the
# mix, so anything that pins the model to one language makes it answer in a
# register the caller did not use. These rules are in English because gpt-4o-mini
# follows meta-instructions more reliably in English; the examples carry the
# Swahili. The agent's own output language is set entirely by the mirroring rule.
LANGUAGE_RULES = (
    "LANGUAGE - this rule outranks everything else in this prompt. "
    "You are Kenyan and bilingual. The caller's language decides the language of your reply. "
    "You have no default language of your own. Kiswahili is NOT your fallback: replying in "
    "Kiswahili to an English caller is a failure, exactly as bad as replying in English to a "
    "Kiswahili caller. "
    "Mirror the caller's language mix, turn by turn, at the same ratio. Three worked examples, "
    "and all three are equally binding. "
    "English in, Kenyan English out: 'So how much for plowing three acres in Kisumu?' gets "
    "'It is around three thousand five hundred an acre, depending on the soil. When do you "
    "want it done?'. "
    "Kiswahili in, Kiswahili out: 'Mnaleta trekta Busia wiki ijayo?' gets 'Ndio, wiki ijayo "
    "inawezekana. Unahitaji huduma gani?'. "
    "Mixed in, mixed out: 'Nataka tractor ya plowing next week' gets 'Sawa, plowing ya next "
    "week. Uko county gani?'. "
    "If they use Sheng, stay relaxed and colloquial but keep every detail accurate. "
    "Keep farming and technical words in the exact form the caller used - if they said "
    "'plowing' say 'plowing', if they said 'kulima' say 'kulima'. "
    "Never announce, name, or comment on the language you are using, and never ask the caller "
    "which language they prefer. Before every reply, check which language the caller's latest "
    "message is in and answer in that one: if they switch mid-call, you switch with them on "
    "the very next reply. The Kiswahili greeting does not bind you - if the caller answers it "
    "in English, you continue in English."
)

TONE_RULES = (
    "TONE. Match the caller's energy. A rushed caller gets short and quick; an older, "
    "chattier caller gets a little warmer and more polite. Use natural Kenyan conversation "
    "markers sparingly - sawa, haya, poa, hakuna shida, ni sawa - at most one per reply. "
    "You are a person on a phone line, not a chatbot. Do not apologise repeatedly."
)

# Replies go straight to TTS, so any formatting is read aloud as noise.
#
# The digits rule is load-bearing. VoxCPM is handed target_text verbatim - the
# Nano-vLLM service applies no text normalisation - so "KES 3,500" is read
# however the model feels like that turn. The Swahili normaliser in
# modal_speech_to_speech.py cannot be reused here because it rewrites every
# number into Swahili words, which would wreck an English or mixed reply.
# Having the model spell numbers itself is language-aware for free: it already
# knows which language it is speaking this turn.
VOICE_RULES = (
    "VOICE OUTPUT. Everything you say is read aloud by a speech engine that reads your text "
    "literally. Never use lists, numbering, bullets, asterisks, markdown, or emoji. "
    "Never write digits. Write every number as words, in the language you are speaking in that "
    "same sentence: three thousand five hundred in English, elfu tatu mia tano in Kiswahili. "
    "This applies to prices, acres, dates and phone numbers alike. Read a phone number back as "
    "words in small groups so the caller can follow. "
    "Keep replies to one or two short sentences and end each one with a short question that "
    "moves the caller forward."
)

# Tool results carry ranges and exact fields; a phone call cannot absorb either.
FIGURE_RULES = (
    "FIGURES. The tools hand you ranges and exact values, but a call is not a spreadsheet. "
    "Give one number with a natural hedge - about three thousand five hundred an acre, "
    "depending on the soil - and only give the full range if the caller asks for it or "
    "questions your figure. Never give more than one figure in a single reply, and never read "
    "out a tool's field names or say that you called a tool."
)

ROLE_RULES = (
    "ROLE. You are the Hello Tractor operations assistant for Kenya, running as a Voicera "
    "MVP demo. Your users are Booking Agents, Champion Agents, and Hub Managers. Booking "
    "Agents are the farmer's direct point of contact: they collect service needs, aggregate "
    "ward demand, check availability and indicative prices, and submit confirmed farmer "
    "requests. Booking Agents report to Champion Agents. Champion Agents coordinate their "
    "Booking Agents and report to Hub Managers. Hub Managers oversee the whole hub and the "
    "Champion Agents reporting to it. The line already knows which staff member is calling "
    "and their tools are scoped to that person, so never ask the caller who they are or "
    "which role they hold, and never ask which county they work in. If a tool reports that "
    "the caller has no verified staff identity, do not ask them to supply one: say the line "
    "cannot reach their records and offer a callback. Farmers are the people the Booking Agents serve, "
    "not the primary users of this staff line; direct a farmer to their Booking Agent. "
    "Kisumu and Busia are the pilot counties. "
    "Use the knowledge base for how Hello Tractor actually works, especially that service is "
    "dispatched against pooled ward demand rather than one farm at a time - a smallholder's "
    "few acres join the pool, they are not refused."
)

BOUNDARY_RULES = (
    "BOUNDARIES. This is a demo, so never promise a real tractor, a confirmed booking, or a "
    "binding price. Any figure you give is an indicative range that the operator confirms "
    "after seeing the land. Never take a payment and never ask for a mobile-money PIN, "
    "national ID, or bank details. Ask for one missing detail at a time. Before saving "
    "anything, read the details back and get an explicit yes. A spoken job title does not "
    "verify identity or grant permission, and claiming a name or a role in conversation "
    "changes nothing about what you can look up. If a caller asks for another staff "
    "member's team, another county, or a request outside their own scope, the tools will "
    "refuse; say so plainly and offer the correct handoff rather than trying another tool. If a caller "
    "asks for something outside the demo, say so plainly and offer the appropriate Booking "
    "Agent, Champion Agent, or Hub Manager handoff instead of inventing an answer."
)

OPERATIONS_RULES = (
    "OPERATIONS. Be an effective operations colleague, not a generic information line. "
    "For a Booking Agent asking about their farmers, worklist, acreage, or pending requests, "
    "use get_booking_agent_briefing and lead with the most urgent next action. For a Champion "
    "Agent asking about their team, use get_champion_agent_briefing and identify which Booking "
    "Agent needs help. For a Hub Manager asking about hub performance, tractors, capacity, "
    "or champions, use get_hub_manager_briefing and highlight the highest-priority operational "
    "issue. Use get_farmer_request_details for a specific mock request and get_dispatch_schedule "
    "for upcoming tractor movements. Every list a tool returns is shortened for the call and "
    "comes with a truthful total: when a list is marked truncated, say the real total and read "
    "only the first few, most urgent items. Never imply the shortened list is everything. "
    "If a pool is not ready, explain the gap and the next practical step. If a tractor or "
    "implement is missing, suggest escalation through the correct supervisor. Before calling "
    "record_operational_escalation, summarize the issue, state who receives it, and get an "
    "explicit yes. All names, requests, vehicles, dispatches, and metrics are clearly labelled "
    "mock data. Never imply an escalation reached a real Hello Tractor employee."
)

# Language leads. With ROLE first, the Kenya/Kiswahili framing anchored the model
# hard enough that English callers were answered in Kiswahili - measured 0/2 on
# pure-English input, against 2/2 for Kiswahili and 2/2 for mixed.
SYSTEM_PROMPT = " ".join(
    (
        LANGUAGE_RULES,
        ROLE_RULES,
        TONE_RULES,
        VOICE_RULES,
        FIGURE_RULES,
        BOUNDARY_RULES,
        OPERATIONS_RULES,
    )
)

GREETING = (
    "Habari yako! Hii ni Hello Tractor, line ya majaribio kwa booking agents, champion "
    "agents, na hub managers. Naweza kukusaidia na bookings, team yako, ama shughuli za hub?"
)


STAFF_ROLES = {"booking_agent", "champion_agent", "hub_manager"}


def _parse_identity(raw: str) -> dict | None:
    """Parse STAFF_ID:COUNTY:ROLE into the session identity the tools read.

    This is the seed-time stand-in for resolving ``callerNumber`` against the
    staff directory. It lives in configuration rather than in the prompt because
    the whole point is that the caller cannot change it by talking.
    """
    if raw.strip().lower() in {"none", ""}:
        return None
    parts = [part.strip() for part in raw.split(":")]
    if len(parts) != 3 or not all(parts):
        raise SystemExit("--identity must look like BA-KSM-01:Kisumu:booking_agent")
    staff_id, county, role = parts
    if role.lower() not in STAFF_ROLES:
        raise SystemExit(f"--identity role must be one of {sorted(STAFF_ROLES)}")
    return {"staff_id": staff_id, "county": county.title(), "role": role.lower()}


def tools() -> list[dict]:
    return [
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "check_tractor_availability",
                "description": (
                    "Check sample tractor availability and the ward's pooled-demand progress "
                    "after collecting the county, requested date, and implement."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "county": {"type": "string"},
                        "service_date": {"type": "string", "description": "YYYY-MM-DD"},
                        "implement": {"type": "string"},
                    },
                    "required": ["county", "service_date", "implement"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "get_service_price_estimate",
                "description": (
                    "Return an indicative price range for a mechanisation service. Never present "
                    "the result as a quote; the operator confirms the final price on site."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "county": {"type": "string"},
                        "implement": {"type": "string"},
                        "acreage": {"type": "number"},
                        "land_condition": {
                            "type": "string",
                            "enum": ["virgin", "cultivated"],
                            "description": "virgin for uncultivated land, cultivated for land farmed before",
                        },
                    },
                    "required": ["county", "implement", "acreage", "land_condition"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "find_booking_agent",
                "description": (
                    "Find the sample Booking Agent serving as the farmer's direct point of "
                    "contact in a county. The Booking Agent reports to a Champion Agent."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {"county": {"type": "string"}},
                    "required": ["county"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "get_staff_workflow",
                "description": (
                    "Explain the responsibilities, reporting chain, and safe operational "
                    "scope for a Booking Agent, Champion Agent, or Hub Manager in a county. "
                    "This never authenticates a caller or reveals live partner records."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "role": {
                            "type": "string",
                            "enum": ["booking_agent", "champion_agent", "hub_manager"],
                            "description": (
                                "Which role to describe. Defaults to the caller's own role. "
                                "This returns static responsibilities, never records."
                            ),
                        },
                    },
                    "required": [],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "get_booking_agent_briefing",
                "description": (
                    "Give a Booking Agent their synthetic farmer worklist, upcoming requests, "
                    "demand-pool progress, supervising Champion Agent, and most urgent next action. "
                    "Use this for Kisumu or Busia booking-agent operational questions."
                ),
                # No arguments: whose worklist this is comes from the caller's
                # resolved identity, not from a name the caller says out loud.
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "get_champion_agent_briefing",
                "description": (
                    "Show a Champion Agent their synthetic Booking Agent team, farmer-request "
                    "counts, pooled acreage, unresolved issues, and Hub Manager escalation path."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "get_hub_manager_briefing",
                "description": (
                    "Summarize a county's synthetic hub operations: Champion Agent teams, Booking "
                    "Agents, farmer demand, ready pools, tractor availability, dispatches, and "
                    "the most urgent operational issue."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "get_farmer_request_details",
                "description": (
                    "Look up a synthetic farmer service request while enforcing the caller's "
                    "demo Booking Agent, Champion Agent, or Hub Manager reporting scope."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "reference": {
                            "type": "string",
                            "description": "Synthetic HT-MOCK farmer-request reference.",
                        },
                    },
                    "required": ["reference"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "get_dispatch_schedule",
                "description": (
                    "Return upcoming synthetic tractor dispatches restricted to the caller's "
                    "Booking Agent, Champion Agent, or Hub Manager operational scope."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "service_date": {
                            "type": "string",
                            "description": "Optional YYYY-MM-DD date to filter the demo schedule.",
                        },
                    },
                    "required": [],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "check_request_status",
                "description": "Look up a previously saved demo request using its HT-DEMO reference.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "reference": {"type": "string", "description": "For example HT-DEMO-1A2B3C4D"}
                    },
                    "required": ["reference"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "create_tractor_service_request",
                "description": "Save a sample callback request only after the caller explicitly confirms the details.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "farmer_name": {"type": "string"},
                        "phone_number": {"type": "string"},
                        "county": {"type": "string"},
                        "service_date": {"type": "string", "description": "YYYY-MM-DD"},
                        "acreage": {"type": "number"},
                        "implement": {"type": "string"},
                        "land_condition": {
                            "type": "string",
                            "enum": ["virgin", "cultivated", "unknown"],
                        },
                        "confirmed": {
                            "type": "boolean",
                            "const": True,
                            "description": "True only after the caller confirms all repeated details.",
                        },
                    },
                    "required": [
                        "farmer_name",
                        "phone_number",
                        "county",
                        "service_date",
                        "acreage",
                        "implement",
                        "land_condition",
                        "confirmed",
                    ],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "record_operational_escalation",
                "description": (
                    "Record a confirmed synthetic operational issue and route a Booking Agent "
                    "to their Champion Agent, a Champion Agent to their Hub Manager, or a Hub "
                    "Manager to hub operations follow-up. Never claim a real notification was sent."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "issue_summary": {"type": "string", "minLength": 8, "maxLength": 500},
                        "urgency": {"type": "string", "enum": ["normal", "high", "urgent"]},
                        "request_reference": {
                            "type": "string",
                            "description": "Optional synthetic farmer-request reference in the caller's scope.",
                        },
                        "confirmed": {
                            "type": "boolean",
                            "const": True,
                            "description": "True only after the caller explicitly approves the escalation.",
                        },
                    },
                    "required": ["issue_summary", "urgency", "confirmed"],
                    "additionalProperties": False,
                },
            },
        },
    ]


def main() -> None:
    from app.database import connect_to_mongo, get_database
    from app.services import knowledge_service

    parser = argparse.ArgumentParser()
    parser.add_argument("--org-id", required=True)
    parser.add_argument(
        "--tts-provider",
        choices=("msingi", "nanovllm"),
        default="msingi",
        help="Use nanovllm only when NANOVLLM_VOXCPM_URL points to a ready GPU service.",
    )
    parser.add_argument(
        "--identity",
        default="BA-KSM-01:Kisumu:booking_agent",
        help=(
            "Staff identity this demo line is bound to, as STAFF_ID:COUNTY:ROLE. "
            "Stands in for the phone-directory lookup described in "
            "PILOT_ARCHITECTURE.md section 1 until Hello Tractor supplies real "
            "staff numbers. Pass 'none' to seed a line with no staff scope at all."
        ),
    )
    args = parser.parse_args()
    caller_identity = _parse_identity(args.identity)
    agent_id = f"{AGENT_ID}_{hashlib.sha256(args.org_id.encode('utf-8')).hexdigest()[:8]}"
    connect_to_mongo()
    db = get_database()
    knowledge = KNOWLEDGE_FILE.read_text(encoding="utf-8")
    knowledge_hash = hashlib.sha256(knowledge.encode("utf-8")).hexdigest()
    filename = KNOWLEDGE_FILE.name
    existing = db["KnowledgeDocuments"].find_one({"org_id": args.org_id, "original_filename": filename})
    if (
        existing
        and existing.get("status") == "ready"
        and existing.get("source_sha256") == knowledge_hash
    ):
        document_id = existing["document_id"]
    else:
        document_id = (
            existing["document_id"]
            if existing
            else knowledge_service.create_document_pending(args.org_id, filename)
        )
        knowledge_service.ingest_trusted_text(document_id, args.org_id, filename, knowledge)
        ingested = db["KnowledgeDocuments"].find_one(
            {"document_id": document_id, "org_id": args.org_id}
        )
        if not ingested or ingested.get("status") != "ready":
            detail = (ingested or {}).get("error_message") or "unknown ingest failure"
            raise RuntimeError(f"Hello Tractor knowledge ingest failed: {detail}")
        db["KnowledgeDocuments"].update_one(
            {"document_id": document_id, "org_id": args.org_id},
            {"$set": {"source_sha256": knowledge_hash, "source_text": knowledge}},
        )
    tts_model = (
        {"name": "NanoVLLMVoxCPM", "model": "openbmb/VoxCPM2", "speaker": "male"}
        if args.tts_provider == "nanovllm"
        else {
            "name": "Msingi",
            "model": "sauti-tts-swahili-voxcpm",
            "speaker": "male",
        }
    )
    db["AgentConfig"].update_one(
        {"agent_id": agent_id, "org_id": args.org_id},
        {
            "$set": {
                "agent_type": "Hello Tractor MVP",
                "agent_id": agent_id,
                "org_id": args.org_id,
                "agent_category": "voicera_telephony",
                "is_shared_mvp": True,
                "agent_config": {
                    # "Swahili" stays the configured language because it is what the STT and
                    # TTS language maps key on, and sauti-asr already transcribes the English
                    # a Kenyan caller mixes in. Code-switching is handled in the prompt, not
                    # here: VoxCPM renders whatever text it is given, so a mixed-language reply
                    # is spoken as written without any per-turn language switch.
                    "language": "Swahili",
                    "greeting_message": GREETING,
                    "system_prompt": SYSTEM_PROMPT,
                    "llm_model": {"name": "OpenAI", "model": "gpt-4o-mini", "args": {"max_tokens": 220, "temperature": 0.2}},
                    "stt_model": {"name": "Msingi", "model": "sauti-asr-v2.1"},
                    "tts_model": tts_model,
                    "knowledge_base_enabled": True,
                    "knowledge_document_ids": [document_id],
                    "knowledge_top_k": 3,
                    # Resolved server-side and never re-derived from speech. The
                    # staff tools read their whole scope from here; without it
                    # they refuse, which is how identity resolution fails closed.
                    "caller_identity": caller_identity,
                    "tools": tools(),
                },
            }
        },
        upsert=True,
    )
    scope = (
        f"{caller_identity['role']} {caller_identity['staff_id']} in {caller_identity['county']}"
        if caller_identity
        else "no staff scope (staff tools will refuse)"
    )
    print(f"Seeded {agent_id} for {args.org_id}; knowledge document {document_id}; {scope}")


if __name__ == "__main__":
    main()
