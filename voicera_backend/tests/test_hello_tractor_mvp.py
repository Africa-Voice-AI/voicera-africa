from __future__ import annotations

import asyncio
import base64
import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi import BackgroundTasks

from app.routers import web_agent
from app.routers.web_agent import (
    TOOL_ACK_TEXT,
    TOOL_CALL_STARTED,
    _ack_language,
    _iter_tts_pcm,
    _messages_for_turn,
    _stream_completion_with_tools,
    _trim_to_sentence,
    warmup,
)
from app.services.agent_tools import AgentToolError, _execute_hello_tractor_mvp, build_openai_tools
from app.services import agent_service, knowledge_service
from rag_system.ingest_pipeline import ingest_text
from scripts.preview_hello_tractor_mock import build_preview
from scripts.seed_hello_tractor_mvp import GREETING, KNOWLEDGE_FILE, SYSTEM_PROMPT, main, tools
from app.services import hello_tractor_mock


def ident(county: str, role: str, staff_name: str = "") -> dict:
    """Build an agent config carrying the resolved session identity.

    Tests name people the way a caller would ("Akinyi"); the directory keys on
    staff_id. Resolving one to the other here keeps the tests readable while the
    tools only ever see an identity they did not get from speech.
    """
    hub = hello_tractor_mock.PILOT_HUBS.get(county.title())
    staff_id = staff_name or "UNKNOWN"
    if hub is not None:
        pool = {
            "booking_agent": hello_tractor_mock._all_booking_agents(hub),
            "champion_agent": hub["champions"],
            "hub_manager": [hub["manager"]],
        }[role]
        match = next(
            (staff for staff in pool if not staff_name or staff["name"].startswith(staff_name)),
            None,
        )
        if match is not None:
            staff_id = match["staff_id"]
    return {"caller_identity": {"role": role, "staff_id": staff_id, "county": county}}



class HelloTractorMvpTests(unittest.TestCase):
    def test_shared_mvp_is_visible_alongside_org_agents(self) -> None:
        collection = unittest.mock.Mock()
        collection.find.return_value = []
        database = {"AgentConfig": collection}
        with patch("app.services.agent_service.get_database", return_value=database):
            agent_service.fetch_agents_visible_to_org("another-org")

        self.assertEqual(
            collection.find.call_args.args[0],
            {
                "$or": [
                    {"org_id": "another-org"},
                    {"is_shared_mvp": True},
                    {"agent_id": {"$in": ["hello_tractor_mvp_a4dfa14e"]}},
                ]
            },
        )

    def test_bundled_text_is_chunked_and_embedded(self) -> None:
        embeddings = np.ones((2, 3), dtype=np.float32)
        with (
            patch("rag_system.ingest_pipeline.embed_openai", return_value=embeddings) as embed,
            patch("rag_system.ingest_pipeline.upsert_chroma") as upsert,
        ):
            result = ingest_text(
                text="a" * 1200,
                filename="hello.md",
                chunk_id_prefix="document",
                chroma_dir=Path("unused"),
                openai_api_key="test-key",
            )

        self.assertEqual(result.num_chunks, 2)
        self.assertEqual(embed.call_args.kwargs["batch_size"], 100)
        self.assertIsNone(embed.call_args.kwargs["dimensions"])
        self.assertEqual(upsert.call_args.kwargs["ids"], ["document_0", "document_1"])

    def test_bundled_knowledge_uses_mongo_fallback_when_chroma_is_missing(self) -> None:
        collection = unittest.mock.Mock()
        collection.find.return_value = [
            {
                "document_id": "document-1",
                "original_filename": "hello.md",
                "source_text": (
                    "# Overview\nHello Tractor operates pilot hubs.\n\n"
                    "## Kisumu booking agents\nAkinyi follows up farmer requests in Kisumu.\n\n"
                    "## Busia hub managers\nNanjala oversees the Busia hub."
                ),
            }
        ]
        missing_directory = unittest.mock.Mock()
        missing_directory.is_dir.return_value = False

        with (
            patch("app.services.knowledge_service.get_database", return_value={"KnowledgeDocuments": collection}),
            patch("app.services.knowledge_service.resolve_openai_key_for_org", return_value="test-key"),
            patch("app.services.knowledge_service.chroma_dir_for_org", return_value=missing_directory),
        ):
            chunks = knowledge_service.retrieve_chunks_for_query(
                org_id="org-1",
                question="Which booking agent handles Kisumu farmer requests?",
                document_ids=["document-1"],
                top_k=1,
            )

        self.assertEqual(len(chunks), 1)
        self.assertIn("Akinyi", chunks[0]["text"])
        self.assertEqual(
            collection.find.call_args.args[0],
            {
                "org_id": "org-1",
                "status": "ready",
                "source_text": {"$exists": True},
                "document_id": {"$in": ["document-1"]},
            },
        )

    def test_trusted_text_stays_available_when_vector_ingest_fails(self) -> None:
        collection = unittest.mock.Mock()
        text = "# Hello Tractor\n\n## Kisumu\nAkinyi supports booking agents."

        with (
            patch("app.services.knowledge_service.get_database", return_value={"KnowledgeDocuments": collection}),
            patch("app.services.knowledge_service.resolve_openai_key_for_org", return_value="test-key"),
            patch("app.services.knowledge_service.update_document") as update_document,
            patch("rag_system.ingest_pipeline.ingest_text", side_effect=ImportError("Chroma unavailable")),
        ):
            knowledge_service.ingest_trusted_text("document-1", "org-1", "hello.md", text)

        self.assertEqual(collection.update_one.call_args.args[1], {"$set": {"source_text": text}})
        self.assertEqual(update_document.call_args.kwargs["status"], "ready")
        self.assertEqual(update_document.call_args.kwargs["embedding_model"], "mongo-text-fallback")

    def test_web_turn_includes_scoped_knowledge(self) -> None:
        config = {
            "org_id": "org-1",
            "system_prompt": "Be concise.",
            "knowledge_base_enabled": True,
            "knowledge_document_ids": ["document-1"],
            "knowledge_top_k": 2,
        }
        chunks = [
            {
                "document_id": "document-1",
                "source_filename": "hello.md",
                "text": "Availability in this MVP is simulated.",
            }
        ]
        with patch(
            "app.routers.web_agent.knowledge_service.retrieve_chunks_for_query",
            return_value=chunks,
        ) as retrieve:
            messages = _messages_for_turn(config, [], "Is a tractor available?")

        self.assertIn("Availability in this MVP is simulated.", messages[-1]["content"])
        self.assertEqual(retrieve.call_args.kwargs["document_ids"], ["document-1"])

    def test_demo_tools_are_exposed_without_request_secrets(self) -> None:
        schemas = build_openai_tools({"tools": tools()})
        self.assertEqual(
            [schema["function"]["name"] for schema in schemas],
            [
                "check_tractor_availability",
                "get_service_price_estimate",
                "find_booking_agent",
                "get_staff_workflow",
                "get_booking_agent_briefing",
                "get_champion_agent_briefing",
                "get_hub_manager_briefing",
                "get_farmer_request_details",
                "get_dispatch_schedule",
                "check_request_status",
                "create_tractor_service_request",
                "record_operational_escalation",
            ],
        )
        self.assertTrue(all("request" not in schema for schema in schemas))

    def test_prompt_tells_the_model_to_mirror_the_callers_language(self) -> None:
        prompt = SYSTEM_PROMPT.lower()
        self.assertIn("mirror the caller's language mix", prompt)
        self.assertIn("switch with them", prompt)
        # A prompt that names one output language would defeat the mirroring rule.
        self.assertNotIn("always reply in", prompt)

    def test_prompt_targets_staff_and_preserves_the_reporting_hierarchy(self) -> None:
        prompt = SYSTEM_PROMPT.lower()

        self.assertIn("your users are booking agents, champion agents, and hub managers", prompt)
        self.assertIn("booking agents report to champion agents", prompt)
        self.assertIn("booking agents and report to hub managers", prompt)
        self.assertIn("farmers are the people the booking agents serve", prompt)
        self.assertIn("kisumu and busia are the pilot counties", prompt)
        self.assertIn("a spoken job title does not verify identity", prompt)

    def test_greeting_addresses_all_three_staff_roles(self) -> None:
        greeting = GREETING.lower()

        self.assertIn("booking agents", greeting)
        self.assertIn("champion agents", greeting)
        self.assertIn("hub managers", greeting)

    def test_prompt_routes_operational_questions_to_role_specific_tools(self) -> None:
        prompt = SYSTEM_PROMPT.lower()

        self.assertIn("get_booking_agent_briefing", prompt)
        self.assertIn("get_champion_agent_briefing", prompt)
        self.assertIn("get_hub_manager_briefing", prompt)
        self.assertIn("get_farmer_request_details", prompt)
        self.assertIn("get_dispatch_schedule", prompt)
        self.assertIn("record_operational_escalation", prompt)
        self.assertIn("never imply an escalation reached a real hello tractor employee", prompt)

    def test_bundled_knowledge_describes_the_staff_hierarchy_and_pilot_counties(self) -> None:
        knowledge = KNOWLEDGE_FILE.read_text(encoding="utf-8").lower()

        self.assertIn("booking agents report to", knowledge)
        self.assertIn("champion agents report to hub managers", knowledge)
        self.assertIn("hub managers", knowledge)
        self.assertIn("kisumu and busia pilot", knowledge)
        self.assertIn("booking agent operational playbook", knowledge)
        self.assertIn("champion agent operational playbook", knowledge)
        self.assertIn("hub manager operational playbook", knowledge)
        self.assertIn("phone numbers are masked", knowledge)

    def test_prompt_makes_the_model_spell_numbers_itself(self) -> None:
        # Nano-vLLM VoxCPM applies no text normalisation, so digits reaching TTS
        # are read unpredictably. The model has to spell them, in the language it
        # is speaking that turn.
        prompt = SYSTEM_PROMPT.lower()
        self.assertIn("never write digits", prompt)
        self.assertIn("in the language you are speaking", prompt)
        self.assertIn("elfu tatu mia tano", prompt)

    def test_seeded_speech_contains_no_digits(self) -> None:
        # Anything shipped as spoken text has to follow the rule it sets.
        for label, spoken in (("greeting", GREETING), ("prompt examples", SYSTEM_PROMPT)):
            with self.subTest(label):
                self.assertFalse(
                    any(character.isdigit() for character in spoken),
                    f"{label} contains a digit the TTS would read literally",
                )

    def test_request_requires_explicit_confirmation(self) -> None:
        arguments = {
            "farmer_name": "Amina",
            "phone_number": "+254700000000",
            "county": "Nakuru",
            "service_date": (date.today() + timedelta(days=3)).isoformat(),
            "acreage": 4,
            "implement": "plough",
            "land_condition": "cultivated",
            "confirmed": False,
        }
        with self.assertRaisesRegex(AgentToolError, "must confirm"):
            _execute_hello_tractor_mvp(
                {"org_id": "org-1"},
                "create_tractor_service_request",
                arguments,
            )

    def test_availability_reports_ward_pooling_and_repeats_itself(self) -> None:
        arguments = {
            "county": "nakuru",
            "service_date": (date.today() + timedelta(days=5)).isoformat(),
            "implement": "plowing",
        }
        first = _execute_hello_tractor_mvp({}, "check_tractor_availability", arguments)
        second = _execute_hello_tractor_mvp({}, "check_tractor_availability", arguments)

        self.assertTrue(first["available"])
        self.assertEqual(first["service"], "ploughing")
        self.assertEqual(first["pool_threshold_acres"], 61.8)
        self.assertEqual(first["pool_ready"], first["pooled_acres"] >= 61.8)
        # A demo that answers differently on a retry reads as broken to a partner.
        self.assertEqual(first, second)

    def test_uncovered_county_is_reported_rather_than_invented(self) -> None:
        result = _execute_hello_tractor_mvp(
            {},
            "check_tractor_availability",
            {
                "county": "Turkana",
                "service_date": (date.today() + timedelta(days=5)).isoformat(),
                "implement": "plough",
            },
        )

        self.assertFalse(result["available"])
        self.assertEqual(result["reason"], "county_not_covered_in_demo")

    def test_pilot_counties_have_demo_availability_and_booking_agents(self) -> None:
        for county in ("Kisumu", "Busia"):
            with self.subTest(county=county):
                availability = _execute_hello_tractor_mvp(
                    {},
                    "check_tractor_availability",
                    {
                        "county": county.lower(),
                        "service_date": (date.today() + timedelta(days=5)).isoformat(),
                        "implement": "plough",
                    },
                )
                booking_agent = _execute_hello_tractor_mvp(
                    {}, "find_booking_agent", {"county": county}
                )

                self.assertTrue(availability["available"])
                self.assertEqual(availability["county"], county)
                self.assertTrue(booking_agent["found"])
                self.assertIn("reports to a Champion Agent", booking_agent["role"])

    def test_staff_workflows_follow_the_reporting_hierarchy(self) -> None:
        expected = (
            ("booking_agent", "Booking Agent", "Champion Agent", []),
            ("champion_agent", "Champion Agent", "Hub Manager", ["Booking Agents"]),
            ("hub_manager", "Hub Manager", None, ["Champion Agents"]),
        )

        for county in ("Kisumu", "Busia"):
            for role, display_name, reports_to, direct_reports in expected:
                with self.subTest(county=county, role=role):
                    result = _execute_hello_tractor_mvp(
                        ident(county, "hub_manager", ""), "get_staff_workflow", {'role': role}
                    )

                    self.assertTrue(result["supported"])
                    self.assertTrue(result["demo"])
                    self.assertEqual(result["county"], county)
                    self.assertEqual(result["role"], display_name)
                    self.assertEqual(result["reports_to"], reports_to)
                    self.assertEqual(result["direct_reports"], direct_reports)
                    self.assertTrue(result["responsibilities"])
                    self.assertIn("authenticated Hello Tractor identity", result["access_note"])

    def test_staff_workflow_rejects_unknown_roles(self) -> None:
        with self.assertRaisesRegex(AgentToolError, "role must be"):
            _execute_hello_tractor_mvp(
                ident('Kisumu', "hub_manager", ""), "get_staff_workflow", {'role': 'farmer'}
            )

    def test_staff_workflow_does_not_invent_uncovered_county_operations(self) -> None:
        result = _execute_hello_tractor_mvp(
            ident('Turkana', "hub_manager", ""), "get_staff_workflow", {'role': 'hub_manager'}
        )

        self.assertFalse(result["supported"])
        self.assertEqual(result["reason"], "county_not_covered_in_demo")

    def test_booking_agent_briefings_provide_scoped_farmer_worklists(self) -> None:
        examples = (
            ("Kisumu", "Akinyi", "Otieno (demo)", 3, 62.0),
            ("Busia", "Wanjala", "Wekesa (demo)", 2, 62.5),
        )

        for county, booking_agent, champion, request_count, pooled_acres in examples:
            with self.subTest(county=county, booking_agent=booking_agent):
                result = _execute_hello_tractor_mvp(
                    ident(county, "booking_agent", booking_agent),
                    "get_booking_agent_briefing",
                    {},
                )

                self.assertTrue(result["found"])
                self.assertTrue(result["demo"])
                self.assertEqual(result["champion_agent"], champion)
                self.assertEqual(result["farmer_requests"], request_count)
                self.assertEqual(len(result["farmer_worklist"]), request_count)
                self.assertEqual(result["pooled_acres"], pooled_acres)
                self.assertTrue(result["pool_ready"])
                self.assertTrue(result["priority_action"])
                self.assertTrue(
                    all("XXX" in request["phone_number"] for request in result["farmer_worklist"])
                )

    def test_booking_agent_briefing_rejects_unknown_staff_without_inventing_data(self) -> None:
        result = _execute_hello_tractor_mvp(
            ident('Kisumu', "booking_agent", 'Unknown Person'),
            "get_booking_agent_briefing",
            {},
        )

        self.assertFalse(result["found"])
        self.assertEqual(result["reason"], "booking_agent_not_found_in_county")
        self.assertNotIn("farmer_worklist", result)

    def test_champion_briefings_include_only_their_booking_agent_team(self) -> None:
        first = _execute_hello_tractor_mvp(
            ident('Kisumu', "champion_agent", 'Otieno'),
            "get_champion_agent_briefing",
            {},
        )
        second = _execute_hello_tractor_mvp(
            ident('Kisumu', "champion_agent", 'Adhiambo'),
            "get_champion_agent_briefing",
            {},
        )

        self.assertEqual(first["reports_to"], "Achieng (demo)")
        self.assertEqual(first["booking_agent_count"], 2)
        self.assertEqual(first["farmer_request_count"], 5)
        self.assertEqual(
            {agent["booking_agent"] for agent in first["booking_agents"]},
            {"Akinyi (demo)", "Omondi (demo)"},
        )
        self.assertEqual(second["booking_agent_count"], 1)
        self.assertEqual(second["booking_agents"][0]["booking_agent"], "Odhiambo (demo)")

    def test_hub_manager_briefings_aggregate_county_operations(self) -> None:
        expected = (
            ("Kisumu", "Achieng (demo)", 7, 1, 1, 2),
            ("Busia", "Nanjala (demo)", 6, 2, 0, 3),
        )

        for county, manager, requests, available, maintenance, dispatches in expected:
            with self.subTest(county=county):
                result = _execute_hello_tractor_mvp(
                    ident(county, "hub_manager", ""), "get_hub_manager_briefing", {}
                )

                self.assertTrue(result["found"])
                self.assertEqual(result["hub_manager"], manager)
                self.assertEqual(result["champion_agent_count"], 2)
                self.assertEqual(result["booking_agent_count"], 3)
                self.assertEqual(result["farmer_request_count"], requests)
                self.assertEqual(result["tractor_count"], 3)
                self.assertEqual(result["available_tractors"], available)
                self.assertEqual(result["tractors_in_maintenance"], maintenance)
                self.assertEqual(result["scheduled_dispatches"], dispatches)
                self.assertTrue(result["outstanding_issues"])
                self.assertTrue(result["priority_action"])

    def test_operational_briefings_do_not_invent_hubs_for_other_counties(self) -> None:
        for tool_name, role in (
            ("get_booking_agent_briefing", "booking_agent"),
            ("get_champion_agent_briefing", "champion_agent"),
            ("get_hub_manager_briefing", "hub_manager"),
        ):
            with self.subTest(tool_name=tool_name):
                # A caller whose identity resolves to a county with no hub gets
                # an honest miss, not a hub invented for them.
                result = _execute_hello_tractor_mvp(
                    ident("Nakuru", role, ""), tool_name, {}
                )

                self.assertFalse(result["found"])
                self.assertEqual(result["reason"], "no_mock_hub_for_county")

    def test_farmer_request_lookup_enforces_booking_agent_reporting_scope(self) -> None:
        allowed = _execute_hello_tractor_mvp(
            ident('Kisumu', 'booking_agent', 'Akinyi'),
            "get_farmer_request_details",
            {'reference': 'HT-MOCK-KSM-001'},
        )
        denied = _execute_hello_tractor_mvp(
            ident('Kisumu', 'booking_agent', 'Akinyi'),
            "get_farmer_request_details",
            {'reference': 'HT-MOCK-KSM-004'},
        )

        self.assertTrue(allowed["found"])
        self.assertEqual(allowed["farmer_name"], "Amina (demo)")
        self.assertIn("XXX", allowed["phone_number"])
        self.assertFalse(denied["found"])
        self.assertEqual(denied["reason"], "outside_staff_operational_scope")
        self.assertNotIn("farmer_name", denied)

    def test_farmer_request_lookup_enforces_champion_and_hub_manager_scopes(self) -> None:
        champion_allowed = _execute_hello_tractor_mvp(
            ident('Kisumu', 'champion_agent', 'Otieno'),
            "get_farmer_request_details",
            {'reference': 'HT-MOCK-KSM-004'},
        )
        champion_denied = _execute_hello_tractor_mvp(
            ident('Kisumu', 'champion_agent', 'Otieno'),
            "get_farmer_request_details",
            {'reference': 'HT-MOCK-KSM-006'},
        )
        manager_allowed = _execute_hello_tractor_mvp(
            ident('Kisumu', 'hub_manager', 'Achieng'),
            "get_farmer_request_details",
            {'reference': 'HT-MOCK-KSM-006'},
        )
        cross_county = _execute_hello_tractor_mvp(
            ident('Busia', 'hub_manager', ""),
            "get_farmer_request_details",
            {'reference': 'HT-MOCK-KSM-006'},
        )

        self.assertTrue(champion_allowed["found"])
        self.assertFalse(champion_denied["found"])
        self.assertEqual(champion_denied["reason"], "outside_staff_operational_scope")
        self.assertTrue(manager_allowed["found"])
        self.assertFalse(cross_county["found"])

    def test_dispatch_schedule_is_scoped_to_the_callers_reporting_chain(self) -> None:
        booking_agent = _execute_hello_tractor_mvp(
            ident('Kisumu', 'booking_agent', 'Akinyi'),
            "get_dispatch_schedule",
            {},
        )
        champion = _execute_hello_tractor_mvp(
            ident('Busia', 'champion_agent', 'Wekesa'),
            "get_dispatch_schedule",
            {},
        )
        manager = _execute_hello_tractor_mvp(
            ident('Busia', 'hub_manager', ""), "get_dispatch_schedule", {}
        )

        self.assertEqual(booking_agent["dispatches_total"], 1)
        self.assertEqual(booking_agent["dispatches"][0]["booking_agent"], "Akinyi (demo)")
        self.assertEqual(champion["dispatches_total"], 2)
        self.assertEqual(
            {dispatch["booking_agent"] for dispatch in champion["dispatches"]},
            {"Wanjala (demo)", "Atieno (demo)"},
        )
        self.assertEqual(manager["dispatches_total"], 3)

    def test_dispatch_schedule_can_filter_by_service_date(self) -> None:
        requested_date = (date.today() + timedelta(days=1)).isoformat()
        result = _execute_hello_tractor_mvp(
            ident('Busia', 'hub_manager', ""),
            "get_dispatch_schedule",
            {'service_date': requested_date},
        )

        self.assertEqual(result["dispatches_total"], 1)
        self.assertEqual(result["dispatches"][0]["service_date"], requested_date)

    def test_dispatch_schedule_rejects_past_dates(self) -> None:
        with self.assertRaisesRegex(AgentToolError, "cannot be in the past"):
            _execute_hello_tractor_mvp(
                ident('Busia', 'hub_manager', ""),
                "get_dispatch_schedule",
                {'service_date': (date.today() - timedelta(days=1)).isoformat()},
            )

    def test_mock_operational_briefings_are_repeatable(self) -> None:
        config = ident("Kisumu", "booking_agent", "Akinyi")

        first = _execute_hello_tractor_mvp(config, "get_booking_agent_briefing", {})
        second = _execute_hello_tractor_mvp(config, "get_booking_agent_briefing", {})

        self.assertEqual(first, second)

    def test_offline_preview_combines_briefing_dispatch_and_scoped_request(self) -> None:
        preview = build_preview(
            county="Kisumu",
            role="booking_agent",
            staff_name="Akinyi",
            request_reference="HT-MOCK-KSM-001",
        )

        self.assertEqual(preview["mode"], "synthetic_demo")
        self.assertEqual(preview["briefing"]["booking_agent"], "Akinyi (demo)")
        self.assertEqual(preview["dispatch_schedule"]["dispatches_total"], 1)
        self.assertEqual(preview["farmer_request"]["farmer_name"], "Amina (demo)")

    def test_offline_preview_supports_hub_managers_without_partner_credentials(self) -> None:
        preview = build_preview(county="Busia", role="hub_manager")

        self.assertEqual(preview["briefing"]["hub_manager"], "Nanjala (demo)")
        self.assertEqual(preview["dispatch_schedule"]["dispatches_total"], 3)

    def test_virgin_land_is_priced_above_cultivated_land(self) -> None:
        base = {"county": "Narok", "implement": "kulima", "acreage": 4}
        cultivated = _execute_hello_tractor_mvp(
            {}, "get_service_price_estimate", {**base, "land_condition": "cultivated"}
        )
        virgin = _execute_hello_tractor_mvp(
            {}, "get_service_price_estimate", {**base, "land_condition": "virgin"}
        )

        self.assertEqual(cultivated["service"], "ploughing")
        self.assertGreater(virgin["per_acre_low"], cultivated["per_acre_low"])
        self.assertEqual(cultivated["total_high"], cultivated["per_acre_high"] * 4)

    def test_unknown_service_is_not_given_a_made_up_price(self) -> None:
        result = _execute_hello_tractor_mvp(
            {},
            "get_service_price_estimate",
            {
                "county": "Kiambu",
                "implement": "kusafirisha mahindi",
                "acreage": 2,
                "land_condition": "cultivated",
            },
        )

        self.assertFalse(result["priced"])
        self.assertEqual(result["reason"], "no_indicative_band_for_this_service")

    def test_status_lookup_reports_a_missing_reference(self) -> None:
        collection = unittest.mock.Mock()
        collection.find_one.return_value = None
        with patch(
            "app.database.get_database",
            return_value={"HelloTractorMvpRequests": collection},
        ):
            result = _execute_hello_tractor_mvp(
                {}, "check_request_status", {"reference": "ht-demo-12345678"}
            )

        self.assertFalse(result["found"])
        self.assertEqual(collection.find_one.call_args.args[0]["reference"], "HT-DEMO-12345678")

    def test_tool_round_streams_the_final_answer(self) -> None:
        first_round = [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(
                            content=None,
                            tool_calls=[
                                SimpleNamespace(
                                    index=0,
                                    id="call-1",
                                    function=SimpleNamespace(
                                        name="check_",
                                        arguments='{"county":"Nakuru",',
                                    ),
                                )
                            ],
                        )
                    )
                ]
            ),
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(
                            content=None,
                            tool_calls=[
                                SimpleNamespace(
                                    index=0,
                                    id=None,
                                    function=SimpleNamespace(
                                        name="tractor_availability",
                                        arguments='"service_date":"2030-01-01","implement":"plough"}',
                                    ),
                                )
                            ],
                        )
                    )
                ]
            ),
        ]
        second_round = [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content="Available.", tool_calls=None)
                    )
                ]
            )
        ]
        create = unittest.mock.Mock(side_effect=[first_round, second_round])
        client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        messages = [{"role": "user", "content": "Check Nakuru"}]
        config = {"tools": tools(), "llm_model": {"model": "gpt-4o-mini"}}

        with patch(
            "app.routers.web_agent.execute_tool",
            return_value={"ok": True, "available": True},
        ) as execute:
            deltas = list(_stream_completion_with_tools(client, config, messages))

        # The sentinel comes first and only once: the channel needs to know a
        # silence is starting before the arguments have finished streaming.
        self.assertEqual(deltas, [TOOL_CALL_STARTED, "Available."])
        self.assertEqual(execute.call_args.args[1], "check_tractor_availability")
        self.assertEqual(execute.call_args.args[2]["county"], "Nakuru")
        self.assertEqual(messages[-1]["role"], "tool")

    def test_confirmed_request_is_saved_as_demo(self) -> None:
        collection = unittest.mock.Mock()
        database = {"HelloTractorMvpRequests": collection}
        arguments = {
            "farmer_name": "Amina",
            "phone_number": "+254700000000",
            "county": "Nakuru",
            "service_date": (date.today() + timedelta(days=3)).isoformat(),
            "acreage": 4,
            "implement": "plough",
            "land_condition": "cultivated",
            "confirmed": True,
        }
        with patch("app.database.get_database", return_value=database):
            result = _execute_hello_tractor_mvp(
                {"org_id": "org-1", "agent_type": "Hello Tractor MVP"},
                "create_tractor_service_request",
                arguments,
            )

        self.assertTrue(result["ok"])
        self.assertTrue(result["reference"].startswith("HT-DEMO-"))
        saved = collection.insert_one.call_args.args[0]
        self.assertEqual(saved["status"], "demo_request_received")
        self.assertEqual(saved["org_id"], "org-1")

    def test_operational_escalation_requires_explicit_confirmation(self) -> None:
        with self.assertRaisesRegex(AgentToolError, "must confirm"):
            _execute_hello_tractor_mvp(
                {**ident('Kisumu', 'booking_agent', 'Omondi'), **{'org_id': 'org-1'}},
                "record_operational_escalation",
                {'issue_summary': 'A planting tractor is not available.', 'urgency': 'high', 'confirmed': False},
            )

    def test_operational_escalations_follow_the_staff_reporting_chain(self) -> None:
        expected = (
            ("Kisumu", "booking_agent", "Omondi", "Otieno (demo)", "Champion Agent"),
            ("Busia", "champion_agent", "Wekesa", "Nanjala (demo)", "Hub Manager"),
            (
                "Kisumu",
                "hub_manager",
                "Achieng",
                "Hub operations follow-up (demo)",
                "Hub operations",
            ),
        )

        for county, role, staff_name, assigned_to, assigned_role in expected:
            with self.subTest(county=county, role=role):
                collection = unittest.mock.Mock()
                with patch(
                    "app.database.get_database",
                    return_value={"HelloTractorMvpEscalations": collection},
                ):
                    result = _execute_hello_tractor_mvp(
                        {**ident(county, role, staff_name), **{'org_id': 'org-1', 'agent_type': 'Hello Tractor MVP'}},
                        "record_operational_escalation",
                        {'issue_summary': 'A compatible tractor is needed for the group.', 'urgency': 'high', 'confirmed': True},
                    )

                self.assertTrue(result["reference"].startswith("HT-ESC-DEMO-"))
                self.assertEqual(result["assigned_to"], assigned_to)
                self.assertEqual(result["assigned_role"], assigned_role)
                self.assertEqual(result["status"], "demo_escalation_recorded")
                saved = collection.insert_one.call_args.args[0]
                self.assertEqual(saved["org_id"], "org-1")
                self.assertEqual(saved["county"], county)
                self.assertEqual(saved["assigned_role"], assigned_role)

    def test_operational_escalation_rejects_requests_outside_the_callers_scope(self) -> None:
        collection = unittest.mock.Mock()
        with (
            patch(
                "app.database.get_database",
                return_value={"HelloTractorMvpEscalations": collection},
            ),
            self.assertRaisesRegex(AgentToolError, "outside the caller's demo operational scope"),
        ):
            _execute_hello_tractor_mvp(
                {**ident('Kisumu', 'booking_agent', 'Akinyi'), **{'org_id': 'org-1'}},
                "record_operational_escalation",
                {'issue_summary': 'A compatible tractor is needed for the group.', 'request_reference': 'HT-MOCK-KSM-004', 'urgency': 'high', 'confirmed': True},
            )

        collection.insert_one.assert_not_called()

    def test_operational_escalation_accepts_a_request_within_the_callers_scope(self) -> None:
        collection = unittest.mock.Mock()
        with patch(
            "app.database.get_database",
            return_value={"HelloTractorMvpEscalations": collection},
        ):
            result = _execute_hello_tractor_mvp(
                {**ident('Kisumu', 'booking_agent', 'Akinyi'), **{'org_id': 'org-1'}},
                "record_operational_escalation",
                {'issue_summary': 'The farmer needs help confirming the tractor booking.', 'request_reference': 'HT-MOCK-KSM-001', 'urgency': 'normal', 'confirmed': True},
            )

        self.assertEqual(result["request_reference"], "HT-MOCK-KSM-001")
        self.assertEqual(collection.insert_one.call_args.args[0]["caller_name"], "Akinyi (demo)")

    def test_operational_escalation_rejects_invalid_urgency(self) -> None:
        with self.assertRaisesRegex(AgentToolError, "urgency must be"):
            _execute_hello_tractor_mvp(
                {**ident('Kisumu', 'booking_agent', 'Akinyi'), **{'org_id': 'org-1'}},
                "record_operational_escalation",
                {'issue_summary': 'A compatible tractor is needed for the group.', 'urgency': 'critical', 'confirmed': True},
            )

    def test_seed_refreshes_an_existing_ready_knowledge_document_when_changed(self) -> None:
        documents = unittest.mock.Mock()
        documents.find_one.side_effect = [
            {
                "document_id": "document-1",
                "org_id": "org-1",
                "status": "ready",
                "source_sha256": "outdated",
            },
            {"document_id": "document-1", "org_id": "org-1", "status": "ready"},
        ]
        agents = unittest.mock.Mock()
        database = {"KnowledgeDocuments": documents, "AgentConfig": agents}

        with (
            patch("sys.argv", ["seed_hello_tractor_mvp.py", "--org-id", "org-1"]),
            patch("app.database.connect_to_mongo"),
            patch("app.database.get_database", return_value=database),
            patch("app.services.knowledge_service.ingest_trusted_text") as ingest,
            patch("builtins.print"),
        ):
            main()

        self.assertEqual(ingest.call_args.args[:2], ("document-1", "org-1"))
        self.assertIn("source_sha256", documents.update_one.call_args.args[1]["$set"])
        self.assertTrue(agents.update_one.called)
        seeded_config = agents.update_one.call_args.args[1]["$set"]["agent_config"]
        self.assertEqual(seeded_config["tts_model"]["speaker"], "male")

    def test_nanovllm_pcm_is_forwarded_chunk_by_chunk(self) -> None:
        response = unittest.mock.Mock()
        response.headers = {"X-Audio-Sample-Rate": "48000"}
        response.iter_content.return_value = [b"\x00\x00", b"\x01\x00"]
        with (
            patch("app.routers.web_agent.settings.NANOVLLM_VOXCPM_URL", "https://tts.test"),
            patch("app.routers.web_agent.requests.post", return_value=response) as post,
        ):
            chunks = list(
                _iter_tts_pcm(
                    {"tts_model": {"name": "NanoVLLMVoxCPM"}},
                    "Habari",
                )
            )

        self.assertEqual(chunks, [(b"\x00\x00", 48000), (b"\x01\x00", 48000)])
        self.assertEqual(post.call_args.args[0], "https://tts.test/generate")
        self.assertEqual(post.call_args.kwargs["json"]["response_format"], "pcm")

    def test_nanovllm_agent_falls_back_to_msingi_when_endpoint_is_missing(self) -> None:
        response = unittest.mock.Mock()
        response.iter_lines.return_value = [
            json.dumps({"audio": base64.b64encode(b"\x00\x00").decode(), "sample_rate": 24000})
        ]

        with (
            patch("app.routers.web_agent.settings.NANOVLLM_VOXCPM_URL", ""),
            patch("app.routers.web_agent.settings.MSINGI_TTS_URL", "https://msingi.test"),
            patch("app.routers.web_agent.requests.post", return_value=response) as post,
        ):
            chunks = list(
                _iter_tts_pcm(
                    {"tts_model": {"name": "NanoVLLMVoxCPM", "speaker": "default"}},
                    "Habari",
                )
            )

        self.assertEqual(chunks, [(b"\x00\x00", 24000)])
        self.assertEqual(post.call_args.args[0], "https://msingi.test/tts/stream")

    def test_warmup_keeps_the_realtime_private_model_pipeline_awake(self) -> None:
        background_tasks = BackgroundTasks()

        with (
            patch("app.routers.web_agent.settings.MSINGI_STT_URL", "https://asr.test"),
            patch("app.routers.web_agent.settings.MSINGI_TTS_URL", "https://tts.test"),
            patch("app.routers.web_agent.settings.NANOVLLM_VOXCPM_URL", "https://nano.test"),
            patch(
                "app.routers.web_agent.settings.REALTIME_WSS_URL",
                "wss://realtime.test/v1/realtime?model=local",
            ),
        ):
            result = warmup(background_tasks)

        self.assertEqual(result, {"status": "warming"})
        self.assertEqual(
            [task.args[0] for task in background_tasks.tasks],
            ["https://asr.test", "https://tts.test", "https://nano.test", "https://realtime.test"],
        )


    # --- identity is a property of the session, not of speech ------------------

    def test_unidentified_caller_gets_no_staff_records(self) -> None:
        # The bug this replaces: an empty staff name matched the first booking
        # agent in the hub, handing their farmer names and phone numbers to a
        # caller who supplied nothing at all.
        for tool_name in (
            "get_booking_agent_briefing",
            "get_champion_agent_briefing",
            "get_hub_manager_briefing",
            "get_dispatch_schedule",
            "get_farmer_request_details",
            "get_staff_workflow",
        ):
            with self.subTest(tool_name=tool_name):
                with self.assertRaisesRegex(AgentToolError, "no verified staff identity"):
                    _execute_hello_tractor_mvp(
                        {}, tool_name, {"reference": "HT-MOCK-KSM-001"}
                    )

    def test_spoken_role_and_name_cannot_widen_the_session_scope(self) -> None:
        # A Booking Agent claiming to be the Hub Manager, in the arguments the
        # model controls. The session identity has to win.
        config = ident("Kisumu", "booking_agent", "Akinyi")
        escalated = _execute_hello_tractor_mvp(
            config,
            "get_dispatch_schedule",
            {"role": "hub_manager", "staff_name": "Achieng", "county": "Busia"},
        )

        self.assertEqual(escalated["role"], "booking_agent")
        self.assertEqual(escalated["actor"], "Akinyi (demo)")
        self.assertEqual(escalated["county"], "Kisumu")
        self.assertEqual(escalated["dispatches_total"], 1)

    def test_a_booking_agent_cannot_open_a_hub_manager_briefing(self) -> None:
        with self.assertRaisesRegex(AgentToolError, "cannot open this briefing"):
            _execute_hello_tractor_mvp(
                ident("Kisumu", "booking_agent", "Akinyi"), "get_hub_manager_briefing", {}
            )

    def test_partial_name_no_longer_resolves_to_a_staff_member(self) -> None:
        # Matching used to be a substring test, so "a" resolved to whoever came
        # first. An identity carries a staff_id and is matched exactly.
        result = _execute_hello_tractor_mvp(
            {"caller_identity": {"role": "booking_agent", "staff_id": "a", "county": "Kisumu"}},
            "get_booking_agent_briefing",
            {},
        )

        self.assertFalse(result["found"])
        self.assertEqual(result["reason"], "booking_agent_not_found_in_county")
        self.assertNotIn("farmer_worklist", result)

    def test_a_missed_lookup_does_not_leak_the_staff_roster(self) -> None:
        result = _execute_hello_tractor_mvp(
            {"caller_identity": {"role": "champion_agent", "staff_id": "nope", "county": "Kisumu"}},
            "get_champion_agent_briefing",
            {},
        )

        self.assertFalse(result["found"])
        self.assertNotIn("available_champion_agents", result)

    # --- briefings stay small enough to speak ----------------------------------

    def test_briefing_lists_are_capped_with_a_truthful_total(self) -> None:
        briefing = _execute_hello_tractor_mvp(
            ident("Kisumu", "booking_agent", "Akinyi"), "get_booking_agent_briefing", {}
        )

        self.assertLessEqual(
            len(briefing["farmer_worklist"]), hello_tractor_mock.MAX_WORKLIST_ROWS
        )
        self.assertEqual(briefing["farmer_worklist_total"], briefing["farmer_requests"])
        self.assertEqual(
            briefing["farmer_worklist_shown"], len(briefing["farmer_worklist"])
        )
        self.assertFalse(briefing["farmer_worklist_truncated"])

    def test_hub_manager_briefing_caps_every_list_it_returns(self) -> None:
        briefing = _execute_hello_tractor_mvp(
            ident("Kisumu", "hub_manager", "Achieng"), "get_hub_manager_briefing", {}
        )

        for key, cap in (
            ("champion_agents", hello_tractor_mock.MAX_TEAM_ROWS),
            ("fleet", hello_tractor_mock.MAX_FLEET_ROWS),
            ("outstanding_issues", hello_tractor_mock.MAX_ISSUE_ROWS),
        ):
            with self.subTest(key=key):
                self.assertLessEqual(len(briefing[key]), cap)
                self.assertEqual(briefing[f"{key}_shown"], len(briefing[key]))
                self.assertGreaterEqual(briefing[f"{key}_total"], len(briefing[key]))


    def test_a_capped_reply_is_trimmed_to_the_last_whole_sentence(self) -> None:
        # max_tokens is easy to hit because the prompt requires numbers spelled
        # as words. Speaking the fragment is worse than stopping a beat early.
        self.assertEqual(
            _trim_to_sentence("Ni elfu tatu kwa ekari. Unahitaji lini huduma hi"),
            "Ni elfu tatu kwa ekari.",
        )

    def test_trimming_keeps_a_fragment_when_there_is_no_whole_sentence(self) -> None:
        # Silence would be worse than a clipped phrase.
        self.assertEqual(_trim_to_sentence("Ni elfu tatu kwa"), "Ni elfu tatu kwa")

    def test_a_capped_stream_reports_truncation_to_the_caller(self) -> None:
        def chunk(text, finish_reason=None):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=text, tool_calls=None),
                        finish_reason=finish_reason,
                    )
                ]
            )

        client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: iter(
                        [chunk("Ni elfu tatu. "), chunk("Unahitaji", "length")]
                    )
                )
            )
        )
        state = {}
        deltas = list(
            _stream_completion_with_tools(client, {"system_prompt": "x"}, [], state)
        )

        self.assertTrue(state["truncated"])
        self.assertEqual("".join(deltas), "Ni elfu tatu. Unahitaji")


    # --- the tool-turn acknowledgement -----------------------------------------

    def test_acknowledgement_mirrors_the_callers_language(self) -> None:
        # The agent's language rule is mirroring, and answering an English
        # caller in Kiswahili is a measured failure. The filler has to follow it.
        for transcript, expected in (
            ("So how much for plowing three acres in Kisumu?", "en"),
            ("Mnaleta trekta Busia wiki ijayo?", "sw"),
            ("Nataka tractor ya plowing next week", "sw"),
            ("What is my worklist today", "en"),
            ("Habari, my name is Akinyi", "sw"),
        ):
            with self.subTest(transcript=transcript):
                self.assertEqual(_ack_language(transcript), expected)

    def test_acknowledgement_is_short_enough_to_finish_first(self) -> None:
        # It has to be over before the real answer arrives, or it delays the
        # thing it was meant to cover.
        for language, text in TOOL_ACK_TEXT.items():
            with self.subTest(language=language):
                self.assertLessEqual(len(text.split()), 4)

    def test_the_stream_announces_a_tool_call_only_once_per_turn(self) -> None:
        def tool_chunk(name, arguments, index=0, call_id=None):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(
                            content=None,
                            tool_calls=[
                                SimpleNamespace(
                                    index=index,
                                    id=call_id,
                                    function=SimpleNamespace(
                                        name=name, arguments=arguments
                                    ),
                                )
                            ],
                        ),
                        finish_reason=None,
                    )
                ]
            )

        def text_chunk(text):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=text, tool_calls=None),
                        finish_reason=None,
                    )
                ]
            )

        rounds = iter(
            [
                # Two tool calls, streamed across several fragments each.
                [
                    tool_chunk("get_dispatch_", '{"service_', call_id="call-1"),
                    tool_chunk("schedule", 'date":"2026-09-02"}'),
                    tool_chunk("check_request_", '{"refer', index=1, call_id="call-2"),
                    tool_chunk("status", 'ence":"HT-DEMO-1"}', index=1),
                ],
                [text_chunk("Uko na kazi mbili.")],
            ]
        )
        client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=lambda **kwargs: iter(next(rounds)))
            )
        )
        config = {"system_prompt": "x", "tools": tools()}

        with patch(
            "app.routers.web_agent.execute_tool", return_value={"ok": True}
        ):
            deltas = list(_stream_completion_with_tools(client, config, []))

        self.assertEqual(deltas.count(TOOL_CALL_STARTED), 1)
        self.assertIs(deltas[0], TOOL_CALL_STARTED)
        self.assertEqual("".join(d for d in deltas if isinstance(d, str)), "Uko na kazi mbili.")

    def test_no_acknowledgement_when_the_model_answers_without_a_tool(self) -> None:
        client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: iter(
                        [
                            SimpleNamespace(
                                choices=[
                                    SimpleNamespace(
                                        delta=SimpleNamespace(
                                            content="Karibu.", tool_calls=None
                                        ),
                                        finish_reason="stop",
                                    )
                                ]
                            )
                        ]
                    )
                )
            )
        )
        deltas = list(_stream_completion_with_tools(client, {"system_prompt": "x"}, []))

        self.assertEqual(deltas, ["Karibu."])


    def test_session_open_prerenders_both_acknowledgements(self) -> None:
        config = {"tts_model": {"speaker": "male"}}
        rendered = []

        def fake_tts(_config, text):
            rendered.append(text)
            yield b"\x00\x00" * 16, 16000

        with patch.dict(web_agent._ACK_CACHE, {}, clear=True), patch.object(
            web_agent, "_iter_tts_pcm", fake_tts
        ):
            web_agent._prerender_acks(config)
            cached = dict(web_agent._ACK_CACHE)

        self.assertEqual(sorted(rendered), sorted(TOOL_ACK_TEXT.values()))
        self.assertEqual(
            sorted(cached), sorted(("male", text) for text in TOOL_ACK_TEXT.values())
        )

    def test_prerender_failure_leaves_the_cache_empty_rather_than_raising(self) -> None:
        # TTS being down must not stop the agent opening.
        def failing_tts(_config, _text):
            raise RuntimeError("tts down")
            yield  # pragma: no cover

        with patch.dict(web_agent._ACK_CACHE, {}, clear=True), patch.object(
            web_agent, "_iter_tts_pcm", failing_tts
        ):
            web_agent._prerender_acks({"tts_model": {"speaker": "male"}})

            self.assertEqual(dict(web_agent._ACK_CACHE), {})

    def test_a_tool_turn_speaks_the_cached_acknowledgement_first(self) -> None:
        events = self._run_tool_turn(prerender=True)
        audio = [e for e in events if e["type"] == "audio_chunk"]

        # The acknowledgement is job zero, so its audio precedes every delta.
        first_audio_index = next(
            i for i, e in enumerate(events) if e["type"] == "audio_chunk"
        )
        first_delta_index = next(
            i for i, e in enumerate(events) if e["type"] == "delta"
        )
        self.assertLess(first_audio_index, first_delta_index)
        self.assertTrue(audio)

    def test_a_cold_cache_costs_nothing_rather_than_delaying_the_answer(self) -> None:
        # Synthesizing the filler mid-turn cannot help: the tool round runs
        # inside the delta generator, so the queue could not be drained until
        # the real answer was already arriving.
        events = self._run_tool_turn(prerender=False)

        first_audio_index = next(
            i for i, e in enumerate(events) if e["type"] == "audio_chunk"
        )
        first_delta_index = next(
            i for i, e in enumerate(events) if e["type"] == "delta"
        )
        self.assertGreater(first_audio_index, first_delta_index)
        self.assertEqual(
            "".join(e["text"] for e in events if e["type"] == "delta"),
            "Uko na dispatch mbili.",
        )

    def _run_tool_turn(self, prerender: bool) -> list:
        """Drive one tool-using turn through /stream and return its events."""

        def fake_tts(_config, text):
            yield b"\x00\x00" * 16, 16000

        def create(**kwargs):
            if any(m.get("role") == "tool" for m in kwargs["messages"]):
                return iter([
                    SimpleNamespace(choices=[SimpleNamespace(
                        delta=SimpleNamespace(content="Uko na dispatch mbili.", tool_calls=None),
                        finish_reason="stop")]),
                ])
            return iter([
                SimpleNamespace(choices=[SimpleNamespace(
                    delta=SimpleNamespace(content=None, tool_calls=[SimpleNamespace(
                        index=0, id="call-1",
                        function=SimpleNamespace(
                            name="get_dispatch_schedule", arguments="{}"))]),
                    finish_reason="tool_calls")]),
            ])

        config = {
            "system_prompt": "x",
            "tools": tools(),
            "org_id": "org-1",
            "tts_model": {"speaker": "male"},
            "caller_identity": {
                "role": "hub_manager", "staff_id": "HM-KSM-DEMO", "county": "Kisumu",
            },
        }
        client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        request = web_agent.StreamRequest(message="Nionyeshe dispatch za wiki hii", speak=True)

        with patch.dict(web_agent._ACK_CACHE, {}, clear=True), patch.object(
            web_agent, "_iter_tts_pcm", fake_tts
        ), patch.object(
            web_agent, "_agent_config", return_value=config
        ), patch.object(
            web_agent.integration_service, "get_openai_api_key_for_org", return_value="k"
        ), patch(
            "openai.OpenAI", return_value=client
        ), patch.object(
            web_agent, "execute_tool", return_value={"ok": True, "dispatches_total": 2}
        ):
            if prerender:
                web_agent._prerender_acks(config)
            response = web_agent.stream_turn("agent-1", request)

            async def consume():
                return [json.loads(raw) async for raw in response.body_iterator]

            return asyncio.run(consume())

    def test_turn_carries_a_date_anchor_for_relative_dates(self) -> None:
        # Callers say "Friday"; tools require YYYY-MM-DD and reject past dates.
        # Without today's date the model guesses and burns the tool-round budget.
        messages = _messages_for_turn({"system_prompt": "Be concise."}, [], "Friday please")
        anchors = [m for m in messages if m["role"] == "system" and "Today is" in m["content"]]
        self.assertEqual(len(anchors), 1)
        self.assertIn(date.today().isoformat(), anchors[0]["content"])


if __name__ == "__main__":
    unittest.main()
