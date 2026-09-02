"""API module for voice bot server.

This module provides:
- FastAPI application for handling telephony webhooks
- Voice bot pipeline implementation
- Service factories for LLM, STT, and TTS providers
"""

__all__ = [
    # Bot
    "bot",
    "run_bot",
    # Server
    "app",
    # Services
    "create_llm_service",
    "create_stt_service",
    "create_tts_service",
    "ServiceCreationError",
]


def __getattr__(name):
    """Load the heavy Pipecat application lazily.

    Lightweight provider helpers and tests can import ``api.<provider>``
    without importing every speech/LLM dependency first.
    """
    if name in {"bot", "run_bot"}:
        from .bot import bot, run_bot

        return {"bot": bot, "run_bot": run_bot}[name]
    if name == "app":
        from .server import app

        return app
    if name in {
        "create_llm_service",
        "create_stt_service",
        "create_tts_service",
        "ServiceCreationError",
    }:
        from .services import (
            ServiceCreationError,
            create_llm_service,
            create_stt_service,
            create_tts_service,
        )

        return {
            "create_llm_service": create_llm_service,
            "create_stt_service": create_stt_service,
            "create_tts_service": create_tts_service,
            "ServiceCreationError": ServiceCreationError,
        }[name]
    raise AttributeError(name)
