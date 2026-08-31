"""
Configuration management for the application.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from .env file
env_path = Path(__file__).parent.parent / ".env"
load_dotenv(dotenv_path=env_path)

class Settings:
    """Application settings loaded from environment variables."""
    
    # MongoDB Configuration
    MONGODB_HOST: str = os.getenv("MONGODB_HOST", "localhost")
    MONGODB_PORT: int = int(os.getenv("MONGODB_PORT", "27017"))
    MONGODB_USER: str = os.getenv("MONGODB_USER", "admin")
    MONGODB_PASSWORD: str = os.getenv("MONGODB_PASSWORD", "admin123")
    MONGODB_DATABASE: str = os.getenv("MONGODB_DATABASE", "voicera")
    MONGODB_AUTH_SOURCE: str = os.getenv("MONGODB_AUTH_SOURCE", "admin")
    
    # Application Configuration
    API_V1_PREFIX: str = "/api/v1"
    PROJECT_NAME: str = "Voicera Backend API"
    VERSION: str = "1.0.0"
    DEBUG: bool = os.getenv("DEBUG", "False").lower() == "true"
    SECRET_KEY: str = os.getenv("SECRET_KEY", "")  # Should be set in .env for production
    
    # Mailtrap Configuration
    MAILTRAP_API_TOKEN: str = os.getenv("MAILTRAP_API_TOKEN", "")
    MAILTRAP_FROM_EMAIL: str = os.getenv("MAILTRAP_FROM_EMAIL", "noreply@voicera.com")
    MAILTRAP_FROM_NAME: str = os.getenv("MAILTRAP_FROM_NAME", "Voicera")
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://localhost:3000")  # For reset password link
    
    # Internal API Key for service-to-service communication (bot -> backend)
    INTERNAL_API_KEY: str = os.getenv("INTERNAL_API_KEY", "")
    
    # RAG / Knowledge base — Chroma persistence (default: voicera_backend/rag_system/chroma_data)
    CHROMA_BASE_DIR: str = os.getenv(
        "CHROMA_BASE_DIR",
        str(Path(__file__).resolve().parent.parent / "rag_system" / "chroma_data"),
    )

    # Msingi speech services (Sauti ASR / TTS on Modal GPUs) - used by the
    # web-agent voice channel so people can talk to agents in the browser.
    # ASR: jackline-mboya/sauti-v2 (sauti-asr-v2.2, bearer-authenticated,
    # /transcribe matches this codebase's existing contract exactly).
    MSINGI_STT_URL: str = os.getenv(
        "MSINGI_STT_URL", "https://jackline-mboya--sauti-v2-sautiasr-web.modal.run"
    )
    # TTS: still korir/voicera-s2s. jackline-mboya/sauti-v2's TTS has no
    # /tts/stream route (confirmed in its own docs — it's non-streaming by
    # design), but _iter_tts_pcm()'s /tts/stream call drives the main /stream
    # chat endpoint's spoken replies — the highest-traffic voice path. Swapping
    # this would 404 every reply until either that route exists or the
    # pipelined-TTS code path is changed to tolerate a non-streaming backend.
    MSINGI_TTS_URL: str = os.getenv(
        "MSINGI_TTS_URL", "https://korir--voicera-s2s-sautitts-web.modal.run"
    )
    # Bearer token jackline-mboya/sauti-v2 requires (korir/voicera-s2s takes
    # no credentials at all, so this is a no-op there).
    MSINGI_SPEECH_API_KEY: str = os.getenv("MSINGI_SPEECH_API_KEY", "")
    # Optional Nano-vLLM VoxCPM service. When an agent selects the
    # NanoVLLMVoxCPM TTS provider, web voice uses its raw PCM stream.
    NANOVLLM_VOXCPM_URL: str = os.getenv("NANOVLLM_VOXCPM_URL", "")

    # Monarch (Africa Compute Fund) — hosts the Sauti ASR/TTS "sauti" model.
    # The /msingi/* shim router (app.routers.monarch_shim) translates the
    # internal Msingi speech contract to Monarch's API, so MSINGI_STT_URL /
    # MSINGI_TTS_URL can be pointed at "https://<this-backend>/msingi".
    MONARCH_API_KEY: str = os.getenv("MONARCH_API_KEY", "")
    MONARCH_BASE_URL: str = os.getenv("MONARCH_BASE_URL", "https://app.africacomputefund.com")
    MONARCH_MODEL: str = os.getenv("MONARCH_MODEL", "sauti")
    MONARCH_DEFAULT_VOICE: str = os.getenv("MONARCH_DEFAULT_VOICE", "voc_sauti_female")
    MONARCH_TTS_LANGUAGE: str = os.getenv("MONARCH_TTS_LANGUAGE", "sw")
    MONARCH_STT_SAMPLE_RATE: int = int(os.getenv("MONARCH_STT_SAMPLE_RATE", "16000"))
    MONARCH_TIMEOUT_S: float = float(os.getenv("MONARCH_TIMEOUT_S", "120"))
    # Monarch's edge cuts connections at ~60 s and Sauti's cold start is longer,
    # so the first calls after a scale-down return 502/timeout while a worker
    # spins up. Retry transient failures: a few times on a live request, more on
    # the background warm ping.
    MONARCH_RETRIES: int = int(os.getenv("MONARCH_RETRIES", "3"))
    MONARCH_WARM_RETRIES: int = int(os.getenv("MONARCH_WARM_RETRIES", "10"))

    # Realtime (streaming) speech-to-speech pipeline — isolated clone of the
    # hf-sts-test s2s-pipeline-voxcpm-sft Modal app, deployed under the app
    # name "s2s-pipeline-voxcpm-sft-voicera" so it never collides with the
    # original. Used by the web-agent voice channel's WebSocket transport.
    REALTIME_WSS_URL: str = os.getenv(
        "REALTIME_WSS_URL",
        "wss://korir--s2s-pipeline-voxcpm-sft-voicera-serve.modal.run/v1/realtime?model=local",
    )

    # Vobiz API Configuration
    VOBIZ_API_BASE_URL: str = os.getenv("VOBIZ_API_BASE_URL", "https://api.vobiz.ai/api/v1")
    VOBIZ_ACCOUNT_ID: str = os.getenv("VOBIZ_ACCOUNT_ID", "")
    VOBIZ_AUTH_ID: str = os.getenv("VOBIZ_AUTH_ID", "")
    VOBIZ_AUTH_TOKEN: str = os.getenv("VOBIZ_AUTH_TOKEN", "")
    
    # Full connection string override (e.g. MongoDB Atlas mongodb+srv:// URI).
    # When set, it takes precedence over the host/port/user/password parts.
    MONGODB_URI: str = os.getenv("MONGODB_URI", "")

    @property
    def mongodb_uri(self) -> str:
        """Build MongoDB connection URI."""
        if self.MONGODB_URI:
            return self.MONGODB_URI
        if self.MONGODB_USER and self.MONGODB_PASSWORD:
            return (
                f"mongodb://{self.MONGODB_USER}:{self.MONGODB_PASSWORD}"
                f"@{self.MONGODB_HOST}:{self.MONGODB_PORT}/{self.MONGODB_DATABASE}"
                f"?authSource={self.MONGODB_AUTH_SOURCE}"
            )
        # No-auth mode for local dev
        return f"mongodb://{self.MONGODB_HOST}:{self.MONGODB_PORT}/{self.MONGODB_DATABASE}"

# Global settings instance
settings = Settings()

