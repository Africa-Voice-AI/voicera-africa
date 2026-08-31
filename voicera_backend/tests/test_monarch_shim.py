"""Tests for the Monarch speech shim (app.routers.monarch_shim).

Network-free: the Monarch HTTP call (`_monarch_post`) is patched. Covers the
contract-translation helpers and the request handlers' happy/error paths.

Run from voicera_backend:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import base64
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.routers import monarch_shim as shim


def _resp(status_code=200, payload=None, text="", headers=None):
    return SimpleNamespace(
        status_code=status_code, json=lambda: (payload or {}), text=text, headers=headers or {}
    )


class VoiceIdTests(unittest.TestCase):
    def test_aliases_and_defaults(self):
        self.assertEqual(shim.monarch_voice_id("female", "voc_sauti_female"), "voc_sauti_female")
        self.assertEqual(shim.monarch_voice_id("male", "voc_sauti_female"), "voc_sauti_male")
        self.assertEqual(shim.monarch_voice_id("female2", "voc_sauti_female"), "voc_sauti_female2")
        self.assertEqual(shim.monarch_voice_id("FEMALE2", "voc_sauti_female"), "voc_sauti_female2")

    def test_default_for_empty_or_unknown(self):
        for value in (None, "", "default", "narrator", "chatterbox-x"):
            self.assertEqual(shim.monarch_voice_id(value, "voc_sauti_female"), "voc_sauti_female")

    def test_passthrough_explicit_monarch_id(self):
        self.assertEqual(
            shim.monarch_voice_id("voc_sauti_female2", "voc_sauti_female"), "voc_sauti_female2"
        )


class LanguageTests(unittest.TestCase):
    def test_known_codes_pass_through_lowercased(self):
        self.assertEqual(shim.monarch_language("sw"), "sw")
        self.assertEqual(shim.monarch_language("EN"), "en")

    def test_auto_detect_when_absent_or_wildcard(self):
        for value in (None, "", "auto", "any", "mul", "und"):
            self.assertIsNone(shim.monarch_language(value))


class AudioConversionTests(unittest.TestCase):
    def test_pcm_wav_roundtrip_preserves_samples_and_rate(self):
        pcm = bytes(range(256)) * 8  # 1024 samples of s16le
        wav = shim.pcm16_to_wav(pcm, sample_rate=16000)
        self.assertTrue(wav.startswith(b"RIFF"))
        restored, sample_rate = shim.wav_to_pcm16(wav)
        self.assertEqual(sample_rate, 16000)
        self.assertEqual(restored, pcm)

    def test_wav_to_pcm16_rejects_non_16bit(self):
        # 8-bit WAV
        import io
        import wave

        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(1)
            w.setframerate(16000)
            w.writeframes(b"\x00" * 100)
        with self.assertRaises(ValueError):
            shim.wav_to_pcm16(buf.getvalue())


class NdjsonFrameTests(unittest.TestCase):
    def test_frames_chunk_and_terminate_with_done(self):
        sample_rate = 16000
        pcm = b"\x01\x02" * sample_rate  # 1 s of audio
        lines = list(shim.ndjson_pcm_frames(pcm, sample_rate, chunk_ms=500))

        events = [json.loads(line) for line in lines]
        self.assertEqual(events[-1], {"done": True})
        audio_events = events[:-1]
        self.assertEqual(len(audio_events), 2)  # 1 s at 500 ms chunks
        for event in audio_events:
            self.assertEqual(event["sample_rate"], sample_rate)
            decoded = base64.b64decode(event["audio"])
            self.assertEqual(len(decoded) // 2, event["samples"])
        self.assertEqual(sum(e["samples"] for e in audio_events), sample_rate)


class MonarchCallTests(unittest.IsolatedAsyncioTestCase):
    async def test_speech_returns_decoded_audio(self):
        wav = shim.pcm16_to_wav(b"\x00\x00" * 200, 48000)
        payload = {"audio_base64": base64.b64encode(wav).decode("ascii"), "sample_rate": 48000}
        with patch.object(shim, "_monarch_post", AsyncMock(return_value=_resp(200, payload))):
            out = await shim._monarch_speech("Habari", "female")
        self.assertEqual(out, wav)

    async def test_speech_maps_unexpected_5xx_to_502(self):
        with patch.object(shim, "_monarch_post", AsyncMock(return_value=_resp(500, text="boom"))):
            with self.assertRaises(HTTPException) as ctx:
                await shim._monarch_speech("Habari", None)
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertIn("500", ctx.exception.detail)

    async def test_speech_passes_through_billing_and_throttle_codes(self):
        for code in (402, 429):
            with patch.object(shim, "_monarch_post", AsyncMock(return_value=_resp(code, text="nope"))):
                with self.assertRaises(HTTPException) as ctx:
                    await shim._monarch_speech("Habari", None)
            self.assertEqual(ctx.exception.status_code, code)

    async def test_speech_raises_when_no_audio_field(self):
        with patch.object(shim, "_monarch_post", AsyncMock(return_value=_resp(200, {"id": "x"}))):
            with self.assertRaises(HTTPException):
                await shim._monarch_speech("Habari", None)

    async def test_transcribe_extracts_text(self):
        posted = {}

        async def fake_post(path, fields, file=None, **kw):
            posted["path"] = path
            posted["fields"] = fields
            posted["has_file"] = file is not None
            return _resp(200, {"text": "  habari yako  "})

        with patch.object(shim, "_monarch_post", side_effect=fake_post):
            text = await shim._monarch_transcribe(base64.b64encode(b"\x00\x00" * 800).decode(), "sw")

        self.assertEqual(text, "habari yako")
        self.assertEqual(posted["path"], shim.STT_PATH)
        self.assertEqual(posted["fields"]["language"], "sw")
        self.assertTrue(posted["has_file"])

    async def test_transcribe_omits_language_for_autodetect(self):
        async def fake_post(path, fields, file=None, **kw):
            self.assertNotIn("language", fields)
            return _resp(200, {"text": "x"})

        with patch.object(shim, "_monarch_post", side_effect=fake_post):
            await shim._monarch_transcribe(base64.b64encode(b"\x00\x00" * 800).decode(), "auto")


class RetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_502_then_succeeds(self):
        calls = {"n": 0}

        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, *a, **kw):
                calls["n"] += 1
                if calls["n"] < 3:
                    return SimpleNamespace(status_code=502, text="cold", json=dict, headers={})
                return SimpleNamespace(status_code=200, text="", json=lambda: {"text": "ok"}, headers={})

        with patch.object(shim.httpx, "AsyncClient", lambda *a, **kw: FakeClient()), \
             patch.object(shim.asyncio, "sleep", AsyncMock()), \
             patch.object(shim.settings, "MONARCH_RETRIES", 3):
            r = await shim._monarch_post("/x", {"model": "sauti"})

        self.assertEqual(r.status_code, 200)
        self.assertEqual(calls["n"], 3)

    async def test_gives_up_after_budget_and_returns_last_response(self):
        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, *a, **kw):
                return SimpleNamespace(status_code=503, text="still cold", json=dict, headers={})

        with patch.object(shim.httpx, "AsyncClient", lambda *a, **kw: FakeClient()), \
             patch.object(shim.asyncio, "sleep", AsyncMock()), \
             patch.object(shim.settings, "MONARCH_RETRIES", 2):
            r = await shim._monarch_post("/x", {"model": "sauti"})

        self.assertEqual(r.status_code, 503)  # surfaced to the caller, which maps it to 502


class TtsStreamHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def _collect(self, response):
        chunks = []
        async for chunk in response.body_iterator:
            chunks.append(chunk if isinstance(chunk, str) else chunk.decode())
        return "".join(chunks).splitlines()

    async def test_stream_emits_audio_then_done(self):
        wav = shim.pcm16_to_wav(b"\x01\x02" * 24000, 48000)
        with patch.object(shim, "_monarch_speech", AsyncMock(return_value=wav)):
            response = await shim.tts_stream(shim.TTSRequest(text="Habari", speaker="female"))
            lines = await self._collect(response)

        events = [json.loads(line) for line in lines if line]
        self.assertEqual(events[-1], {"done": True})
        self.assertTrue(all("audio" in e for e in events[:-1]))
        self.assertGreaterEqual(len(events), 2)

    async def test_stream_emits_error_line_on_failure(self):
        with patch.object(
            shim, "_monarch_speech", AsyncMock(side_effect=HTTPException(status_code=502, detail="Monarch TTS 500"))
        ):
            response = await shim.tts_stream(shim.TTSRequest(text="Habari"))
            lines = await self._collect(response)

        events = [json.loads(line) for line in lines if line]
        self.assertEqual(len(events), 1)
        self.assertIn("error", events[0])


if __name__ == "__main__":
    unittest.main()
