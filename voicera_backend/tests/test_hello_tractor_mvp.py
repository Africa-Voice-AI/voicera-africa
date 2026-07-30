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
from scripts.seed_hello_tractor_mvp import tools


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
            ["check_tractor_availability", "create_tractor_service_request"],
        )
        self.assertTrue(all("request" not in schema for schema in schemas))

    def test_request_requires_explicit_confirmation(self) -> None:
        arguments = {
            "farmer_name": "Amina",
            "phone_number": "+254700000000",
            "county": "Nakuru",
            "service_date": (date.today() + timedelta(days=3)).isoformat(),
            "acreage": 4,
            "implement": "plough",
            "confirmed": False,
        }
        with self.assertRaisesRegex(AgentToolError, "must confirm"):
            _execute_hello_tractor_mvp(
                {"org_id": "org-1"},
                "create_tractor_service_request",
                arguments,
            )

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


if __name__ == "__main__":
    unittest.main()
