import os
import asyncio
from dotenv import load_dotenv

# Ensure the Voicera server modules can be imported
import sys
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "voice_2_voice_server"))

from api.services import create_stt_service
from pipecat.frames.frames import AudioRawFrame

async def main():
    # Load environment variables (such as INDIC_STT_SERVER_URL)
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", "voice_2_voice_server", ".env"))

    # The Voicera SDK abstracts the backend. You can point INDIC_STT_SERVER_URL 
    # to your local docker instance or a remote Modal endpoint.
    stt_endpoint = os.getenv("INDIC_STT_SERVER_URL", "http://localhost:8001")
    print(f"Initializing Voicera STT Service targeting: {stt_endpoint}")

    # 1. Configure Voicera to use the Msingi provider with the Sauti-ASR model
    stt_config = {
        "name": "Msingi",
        "language": "Swahili",
        "args": {
            "model": "sauti-asr"
        }
    }

    # 2. Instantiate the service through the standard Voicera factory
    stt_service = create_stt_service(
        stt_config=stt_config,
        sample_rate=16000
    )

    print(f"Service instantiated. Supported languages: {stt_service.get_supported_languages()}")
    print("This script is a structural example of the SDK integration.")
    print("In a full pipeline, you would pipe AudioRawFrames to this service and receive TranscriptionFrames.")

if __name__ == "__main__":
    asyncio.run(main())
