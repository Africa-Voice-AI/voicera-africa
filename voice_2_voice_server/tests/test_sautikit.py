import asyncio
import json
import os
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.sautikit import (
    MixedFrameWebSocket,
    SautikitOutboundCallRequest,
    _verify_stream_signature,
    build_stream_xml,
    outbound_call,
    router,
)


TEST_ENV = {
    "SAUTIKIT_API_KEY": "test-api-key",
    "SAUTIKIT_FROM_NUMBER": "+254700000001",
    "SAUTIKIT_CALLBACK_TOKEN": "test-callback-token",
    "SAUTIKIT_STREAM_SECRET": "test-stream-secret",
    "SAUTIKIT_PUBLIC_URL": "https://voice.example.com",
    "SAUTIKIT_WEBSOCKET_URL": "wss://voice.example.com",
    "INTERNAL_API_KEY": "test-internal-key",
}

test_app = FastAPI()
test_app.include_router(router)


class FakeApiResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.ok = 200 <= status_code < 300
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


class FakeWebSocket:
    def __init__(self, messages):
        self.messages = iter(messages)

    async def receive(self):
        return next(self.messages)


class SautikitIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, TEST_ENV, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_stream_xml_uses_signed_bidirectional_pcm_url(self):
        xml = build_stream_xml("agent-123", "HD_call-123")
        root = ElementTree.fromstring(xml)
        stream = root.find("Stream")

        self.assertIsNotNone(stream)
        self.assertEqual(stream.attrib["connect"], "true")
        self.assertEqual(stream.attrib["track"], "inbound_track")
        self.assertEqual(stream.attrib["outputSamplingRate"], "16000")
        self.assertEqual(stream.attrib["bidirectionalSamplingRate"], "16000")

        stream_url = urlparse(stream.attrib["url"])
        query = parse_qs(stream_url.query)
        self.assertEqual(stream_url.scheme, "wss")
        self.assertEqual(stream_url.path, "/sautikit/stream/agent-123")
        self.assertEqual(query["call_id"], ["HD_call-123"])
        expires = int(query["expires"][0])
        self.assertTrue(
            _verify_stream_signature(
                "agent-123",
                "HD_call-123",
                expires,
                query["signature"][0],
            )
        )

    def test_voice_callback_requires_token_and_returns_stream(self):
        client = TestClient(test_app)
        unauthorized = client.post(
            "/sautikit/voice?agent_id=agent-123&token=wrong",
            data={"sessionId": "HD_test"},
        )
        self.assertEqual(unauthorized.status_code, 401)

        response = client.post(
            "/sautikit/voice?agent_id=agent-123&token=test-callback-token",
            data={"sessionId": "HD_test", "isActive": "1"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("application/xml"))
        stream = ElementTree.fromstring(response.text).find("Stream")
        self.assertIn("call_id=HD_test", stream.attrib["url"])

    def test_mixed_websocket_filters_text_metadata(self):
        websocket = FakeWebSocket(
            [
                {"type": "websocket.receive", "text": '{"event":"start"}'},
                {"type": "websocket.receive", "bytes": b"\x01\x02"},
                {"type": "websocket.disconnect", "code": 1000},
            ]
        )

        async def collect():
            return [frame async for frame in MixedFrameWebSocket(websocket).iter_bytes()]

        self.assertEqual(asyncio.run(collect()), [b"\x01\x02"])

    def test_outbound_call_uses_canonical_endpoint_and_callback(self):
        response = FakeApiResponse(
            201,
            {"call_id": "9d2b1f53-8c0e-4f1d-9a6b-5d3a8c47e9f0", "status": "ringing"},
        )
        request = SautikitOutboundCallRequest(
            customer_number="+254712345678",
            agent_id="agent-123",
            client_request_id="test-order-42",
        )

        with patch("api.sautikit.requests.post", return_value=response) as post:
            result = asyncio.run(outbound_call(request))

        self.assertEqual(result.status_code, 201)
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.sautikit.com/v1/calls")
        self.assertEqual(kwargs["json"]["from"], "+254700000001")
        self.assertEqual(kwargs["json"]["to"], ["+254712345678"])
        self.assertEqual(kwargs["json"]["client_request_id"], "test-order-42")
        self.assertIn("/sautikit/voice?", kwargs["json"]["voice_callback_url"])
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-api-key")
        self.assertLessEqual(len(kwargs["headers"]["Idempotency-Key"]), 64)

    def test_outbound_proxy_requires_internal_api_key(self):
        client = TestClient(test_app)
        payload = {
            "customer_number": "+254712345678",
            "agent_id": "agent-123",
        }

        missing = client.post("/sautikit/call", json=payload)
        incorrect = client.post(
            "/sautikit/call",
            headers={"X-API-Key": "wrong"},
            json=payload,
        )

        self.assertEqual(missing.status_code, 401)
        self.assertEqual(incorrect.status_code, 401)


if __name__ == "__main__":
    unittest.main()
