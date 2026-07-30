"""Pipecat adapter for the Nano-vLLM VoxCPM PCM streaming API."""

import asyncio
import base64
import os
from pathlib import Path
from typing import AsyncGenerator

import aiohttp
from pipecat.frames.frames import ErrorFrame, Frame, TTSAudioRawFrame, TTSStartedFrame, TTSStoppedFrame
from pipecat.services.tts_service import TTSService


class NanoVllmVoxCPMTTSService(TTSService):
    """Streams raw PCM from a self-hosted Nano-vLLM VoxCPM service."""

    def __init__(self, *, sample_rate: int = 16000, **kwargs):
        super().__init__(sample_rate=sample_rate, **kwargs)
        base_url = os.getenv("NANOVLLM_VOXCPM_URL", "").rstrip("/")
        if not base_url:
            raise ValueError("NANOVLLM_VOXCPM_URL is required for NanoVLLMVoxCPM TTS")
        self._generate_url = f"{base_url}/generate"
        self._session: aiohttp.ClientSession | None = None
        self._prompt_audio = self._load_prompt_audio()
        self._prompt_text = os.getenv("NANOVLLM_TTS_PROMPT_TEXT", "")

    @staticmethod
    def _load_prompt_audio() -> str | None:
        path = os.getenv("NANOVLLM_TTS_PROMPT_WAV", "")
        if not path:
            return None
        audio_path = Path(path)
        if not audio_path.is_file():
            raise ValueError(f"NANOVLLM_TTS_PROMPT_WAV does not exist: {audio_path}")
        return base64.b64encode(audio_path.read_bytes()).decode("utf-8")

    async def start(self, frame: Frame):
        self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120, connect=10))
        await super().start(frame)

    async def stop(self, frame: Frame):
        if self._session:
            await self._session.close()
            self._session = None
        await super().stop(frame)

    async def run_tts(self, text: str) -> AsyncGenerator[Frame, None]:
        if not text.strip():
            return
        session = self._session
        if not session or session.closed:
            session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120, connect=10))
        close_session = session is not self._session
        payload = {"target_text": text, "response_format": "pcm"}
        if self._prompt_audio and self._prompt_text:
            payload.update(
                {
                    "prompt_wav_base64": self._prompt_audio,
                    "prompt_wav_format": "wav",
                    "prompt_text": self._prompt_text,
                }
            )
        try:
            yield TTSStartedFrame()
            async with session.post(self._generate_url, json=payload) as response:
                if response.status != 200:
                    detail = (await response.text())[:500]
                    yield ErrorFrame(
                        f"Nano-vLLM VoxCPM server error: {response.status}"
                        + (f" ({detail})" if detail else "")
                    )
                else:
                    sample_rate = int(
                        response.headers.get("X-Audio-Sample-Rate", self.sample_rate)
                    )
                    async for chunk in response.content.iter_chunked(8192):
                        if chunk:
                            yield TTSAudioRawFrame(
                                audio=chunk,
                                sample_rate=sample_rate,
                                num_channels=1,
                            )
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            yield ErrorFrame(f"Nano-vLLM VoxCPM connection error: {exc}")
        except Exception as exc:
            yield ErrorFrame(f"Nano-vLLM VoxCPM TTS error: {exc}")
        finally:
            if close_session:
                await session.close()
        yield TTSStoppedFrame()
