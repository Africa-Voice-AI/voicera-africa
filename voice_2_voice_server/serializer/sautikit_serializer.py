"""Pipecat serializer for Sautikit's bidirectional raw PCM stream."""

import json
from typing import Optional

from loguru import logger
from pydantic import BaseModel

from pipecat.audio.utils import create_stream_resampler
from pipecat.frames.frames import AudioRawFrame, Frame, InputAudioRawFrame, StartFrame
from pipecat.serializers.base_serializer import FrameSerializer, FrameSerializerType


class SautikitFrameSerializer(FrameSerializer):
    """Translate between Pipecat audio frames and Sautikit PCM bytes.

    Sautikit sends and receives signed 16-bit little-endian mono PCM. The
    Stream voice action controls the wire sample rate; 16 kHz is used by the
    Voicera integration.
    """

    class InputParams(BaseModel):
        sautikit_sample_rate: int = 16000
        sample_rate: Optional[int] = None

    def __init__(self, params: Optional[InputParams] = None):
        self._params = params or self.InputParams()
        self._sautikit_sample_rate = self._params.sautikit_sample_rate
        self._sample_rate = 0
        self._input_resampler = create_stream_resampler()
        self._output_resampler = create_stream_resampler()

    @property
    def type(self) -> FrameSerializerType:
        return FrameSerializerType.BINARY

    async def setup(self, frame: StartFrame):
        self._sample_rate = self._params.sample_rate or frame.audio_in_sample_rate

    async def serialize(self, frame: Frame) -> str | bytes | None:
        if not isinstance(frame, AudioRawFrame):
            return None

        audio = frame.audio
        if frame.sample_rate != self._sautikit_sample_rate:
            audio = await self._output_resampler.resample(
                audio,
                frame.sample_rate,
                self._sautikit_sample_rate,
            )
        return audio or None

    async def deserialize(self, data: str | bytes) -> Frame | None:
        # Text frames carry optional Stream metadata/status, not audio.
        if isinstance(data, str):
            try:
                logger.debug("Sautikit stream message: {}", json.loads(data))
            except json.JSONDecodeError:
                logger.debug("Ignoring non-JSON Sautikit stream text frame")
            return None

        if not data:
            return None

        audio = data
        if self._sample_rate != self._sautikit_sample_rate:
            audio = await self._input_resampler.resample(
                audio,
                self._sautikit_sample_rate,
                self._sample_rate,
            )
        if not audio:
            return None

        return InputAudioRawFrame(
            audio=audio,
            num_channels=1,
            sample_rate=self._sample_rate,
        )
