"""Seed one organization with the Hello Tractor sample agent and knowledge base.

Run from ``voicera_backend`` after adding that organization's OpenAI key in
Integrations: ``python scripts/seed_hello_tractor_mvp.py --org-id ORG_ID``.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

# Keep the seed data beside this script: Render builds from ``voicera_backend``
# and therefore cannot see files stored at the repository-level ``examples/``.
KNOWLEDGE_FILE = Path(__file__).with_name("hello_tractor_mvp_knowledge.md")
AGENT_ID = "hello_tractor_mvp"


def tools() -> list[dict]:
    return [
        {
            "type": "function",
            "handler": "hello_tractor_mvp",
            "function": {
                "name": "check_tractor_availability",
                "description": "Check sample tractor availability after collecting the county, requested date, and implement.",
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
                        "confirmed",
                    ],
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
    args = parser.parse_args()
    agent_id = f"{AGENT_ID}_{hashlib.sha256(args.org_id.encode('utf-8')).hexdigest()[:8]}"
    connect_to_mongo()
    db = get_database()
    knowledge = KNOWLEDGE_FILE.read_text(encoding="utf-8")
    filename = KNOWLEDGE_FILE.name
    existing = db["KnowledgeDocuments"].find_one({"org_id": args.org_id, "original_filename": filename})
    if existing and existing.get("status") == "ready":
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
    tts_model = (
        {"name": "NanoVLLMVoxCPM", "model": "openbmb/VoxCPM2"}
        if args.tts_provider == "nanovllm"
        else {
            "name": "Msingi",
            "model": "sauti-tts-swahili-voxcpm",
            "speaker": "default",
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
                    "language": "Swahili",
                    "greeting_message": "Habari! Mimi ni msaidizi wa Hello Tractor wa majaribio. Naweza kukusaidia kuangalia huduma ya trekta au kuweka ombi la kupigiwa simu.",
                    "system_prompt": (
                        "Wewe ni msaidizi wa sauti wa Hello Tractor MVP unaozungumza Kiswahili. "
                        "Tumia knowledge base. Usiahidi trekta, bei, au booking halisi. "
                        "Kabla ya kuhifadhi ombi, soma maelezo kwa mkulima na upate ridhaa wazi. "
                        "Jibu kwa sentensi fupi moja au mbili. "
                        # Voice-output rules: replies are spoken by TTS, so formatting is noise
                        "Usitumie orodha, nambari za orodha, nyota, alama za maandishi, wala emoji "
                        "- majibu yako yatasomwa kwa sauti. "
                        "Malizia kila jibu kwa swali fupi linalomsogeza mkulima mbele."
                    ),
                    "llm_model": {"name": "OpenAI", "model": "gpt-4o-mini", "args": {"max_tokens": 220, "temperature": 0.2}},
                    "stt_model": {"name": "Msingi", "model": "sauti-asr"},
                    "tts_model": tts_model,
                    "knowledge_base_enabled": True,
                    "knowledge_document_ids": [document_id],
                    "knowledge_top_k": 3,
                    "tools": tools(),
                },
            }
        },
        upsert=True,
    )
    print(f"Seeded {agent_id} for {args.org_id}; knowledge document {document_id}")


if __name__ == "__main__":
    main()
