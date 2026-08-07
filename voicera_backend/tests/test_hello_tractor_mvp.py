from __future__ import annotations

import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from app.routers.web_agent import (
    _iter_tts_pcm,
    _messages_for_turn,
    _stream_completion_with_tools,
)
from app.services.agent_tools import AgentToolError, _execute_hello_tractor_mvp, build_openai_tools
from app.services import agent_service
from rag_system.ingest_pipeline import ingest_text
from scripts.seed_hello_tractor_mvp import GREETING, SYSTEM_PROMPT, tools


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
                "check_request_status",
                "create_tractor_service_request",
            ],
        )
        self.assertTrue(all("request" not in schema for schema in schemas))

    def test_prompt_tells_the_model_to_mirror_the_callers_language(self) -> None:
        prompt = SYSTEM_PROMPT.lower()
        self.assertIn("mirror the caller's language mix", prompt)
        self.assertIn("switch with them", prompt)
        # A prompt that names one output language would defeat the mirroring rule.
        self.assertNotIn("always reply in", prompt)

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

        self.assertEqual(deltas, ["Available."])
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

    def test_turn_carries_a_date_anchor_for_relative_dates(self) -> None:
        # Callers say "Friday"; tools require YYYY-MM-DD and reject past dates.
        # Without today's date the model guesses and burns the tool-round budget.
        messages = _messages_for_turn({"system_prompt": "Be concise."}, [], "Friday please")
        anchors = [m for m in messages if m["role"] == "system" and "Today is" in m["content"]]
        self.assertEqual(len(anchors), 1)
        self.assertIn(date.today().isoformat(), anchors[0]["content"])


if __name__ == "__main__":
    unittest.main()
