# Voice 2 Voice Server

A FastAPI telephony server for full-duplex voice agents over Sautikit, Vobiz,
Ubona, and a turn-based Africa's Talking integration.

## Project Structure

```
voice_2_voice_server/
├── api/                       # API layer
│   ├── __init__.py            # Module exports
│   ├── server.py              # FastAPI application and shared routes
│   ├── sautikit.py            # Sautikit callbacks, PCM stream, and call API
│   ├── bot.py                 # Voice bot pipeline
│   └── services.py            # Service factories (LLM, STT, TTS)
├── config/                    # Configuration & language mappings
│   ├── __init__.py
│   ├── llm_mappings.py        # LLM provider mappings
│   ├── stt_mappings.py        # STT language code mappings
│   ├── tts_mappings.py        # TTS language code mappings
│   ├── config.yaml            # Server config (gitignored)
│   └── config.example.yaml    # Example configuration
├── services/                  # Custom service implementations
│   ├── msingi/               # Msingi-compatible STT/TTS adapters
│   │   ├── stt.py             # IndicConformer WebSocket STT
│   │   └── tts.py             # Msingi-compatible REST TTS
│   └── kenpath_llm/           # Kenpath LLM service
│       └── llm.py
├── serializer/                # Audio frame serializers
│   ├── vobiz_serializer.py    # Vobiz protocol serializer
│   └── sautikit_serializer.py # Sautikit raw-PCM serializer
├── agent_configs/             # Agent configuration files
│   ├── default_agent.json
│   ├── sales_agent.json
│   └── indic_english.json
├── audio/                     # Audio files
├── main.py                    # Application entry point
├── requirements.txt           # Python dependencies
└── .gitignore
```

## Quick Start

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   ```bash
   # Vobiz credentials
   export VOBIZ_API_BASE="https://api.vobiz.ai/api/v1"
   export VOBIZ_AUTH_ID="your_auth_id"
   export VOBIZ_AUTH_TOKEN="your_auth_token"
   export VOBIZ_CALLER_ID="your_caller_id"

   # Sautikit credentials and routing
   export SAUTIKIT_API_KEY="your_least_privilege_key"
   export SAUTIKIT_FROM_NUMBER="+254XXXXXXXXX"
   export SAUTIKIT_DEFAULT_AGENT_ID="your_agent_id"
   export SAUTIKIT_CALLBACK_TOKEN="your_random_callback_token"
   export SAUTIKIT_STREAM_SECRET="your_random_stream_secret"
   
   # Server URLs
   export JOHNAIC_SERVER_URL="https://your-server.com"
   export JOHNAIC_WEBSOCKET_URL="wss://your-server.com"
   
   # Provider API keys (as needed)
   export OPENAI_API_KEY="sk-..."
   export DEEPGRAM_API_KEY="..."
   export CARTESIA_API_KEY="..."
   
   # Audio settings
   export SAMPLE_RATE=8000
   
   # MinIO Configuration
   export MINIO_ENDPOINT="localhost:9000"
   export MINIO_ACCESS_KEY="minioadmin"
   export MINIO_SECRET_KEY="minioadmin"
   export MINIO_SECURE="false"
   
   # Backend API (optional)
   export VOICERA_BACKEND_URL="http://localhost:8000"
   export INTERNAL_API_KEY="your-internal-api-key"
   ```

3. **Run the server:**
   ```bash
   python main.py
   ```
   
   Or with uvicorn:
   ```bash
   uvicorn api.server:app --host 0.0.0.0 --port 7860
   ```

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Service status |
| `/health` | GET | Health check |
| `/docs` | GET | Swagger API documentation |
| `/redoc` | GET | ReDoc API documentation |
| `/outbound/call/` | POST | Initiate outbound call |
| `/answer` | GET/POST | Vobiz answer webhook |
| `/agent/{agent_type}` | WebSocket | Audio streaming endpoint |
| `/sautikit/voice` | GET/POST | Sautikit callback returning a live PCM Stream |
| `/sautikit/stream/{agent_id}` | WebSocket | Sautikit bidirectional raw-PCM bridge |
| `/sautikit/events` | POST | Sautikit call and Stream events |
| `/sautikit/call` | POST | Protected outbound Sautikit call creation |
| `/sautikit/calls/{call_id}` | GET | Protected Sautikit call status lookup |

### Outbound Call

```bash
curl -X POST "http://localhost:7860/outbound/call/" \
  -H "Content-Type: application/json" \
  -d '{
    "customer_number": "+1234567890",
    "agent_type": "sales_agent",
    "caller_id": "+0987654321"
  }'
```

## Agent Configuration

Agent configs are JSON files in `agent_configs/`. Example:

```json
{
  "system_prompt": "You are a helpful voice assistant.",
  "greeting_message": "Hello, how can I help you?",
  "session_timeout_minutes": 10,
  
  "llm_model": {
    "name": "openai",
    "args": {
      "model": "gpt-4o",
      "temperature": 0.7
    }
  },
  
  "stt_model": {
    "name": "deepgram",
    "language": "English",
    "args": {
      "model": "nova-3"
    }
  },
  
  "tts_model": {
    "name": "cartesia",
    "language": "English",
    "args": {
      "model": "sonic-2",
      "voice_id": "bf0a246a-8642-498a-9950-80c35e9276b5"
    }
  }
}
```

## Supported Providers

### LLM
| Provider | Name | Models |
|----------|------|--------|
| OpenAI | `openai` | gpt-4o, gpt-4o-mini, gpt-3.5-turbo |
| Kenpath | `kenpath` | Custom LLM |

### STT (Speech-to-Text)
| Provider | Name | Models |
|----------|------|--------|
| Deepgram | `deepgram` | nova-3, nova-2, flux-general-en |
| Google | `google` | chirp_3, chirp_2, telephony |
| OpenAI | `openai` | whisper-1 |
| Msingi | `indic-conformer-stt`, `sauti-asr` | Indic languages and Swahili |

### TTS (Text-to-Speech)
| Provider | Name | Models |
|----------|------|--------|
| Deepgram | `deepgram` | Aura voices (e.g. `aura-2-helena-en`); set `args.voice` |
| Cartesia | `cartesia` | sonic-3, sonic-2, sonic-multilingual |
| Google | `google` | Various voices |
| OpenAI | `openai` | alloy, echo, fable, onyx, nova, shimmer |
| Msingi | `indic-parler-tts`, `sauti_tts_v2`, `mms-tts-swh` | Indic languages and Swahili |

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                      Vobiz Telephony                        │
└─────────────────────────┬───────────────────────────────────┘
                          │ WebSocket (audio stream)
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                    FastAPI Server                           │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐  │
│  │   /answer   │  │ /outbound/  │  │ /agent/{type}       │  │
│  │  (webhook)  │  │   call/     │  │   (WebSocket)       │  │
│  └─────────────┘  └─────────────┘  └──────────┬──────────┘  │
└───────────────────────────────────────────────┼─────────────┘
                                                │
                          ┌─────────────────────▼─────────────────────┐
                          │              Voice Bot Pipeline           │
                          │  ┌─────┐  ┌─────┐  ┌─────┐  ┌─────┐      │
                          │  │ STT │→ │ LLM │→ │ TTS │→ │ Out │      │
                          │  └─────┘  └─────┘  └─────┘  └─────┘      │
                          └───────────────────────────────────────────┘
```

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `VOBIZ_API_BASE` | Yes | - | Vobiz API base URL |
| `VOBIZ_AUTH_ID` | Yes | - | Vobiz account auth ID |
| `VOBIZ_AUTH_TOKEN` | Yes | - | Vobiz account auth token |
| `VOBIZ_CALLER_ID` | No | - | Default caller ID for outbound calls |
| `SAUTIKIT_API_KEY` | For Sautikit | - | Server-side Sautikit bearer key |
| `SAUTIKIT_FROM_NUMBER` | For outbound Sautikit | - | Default Sautikit caller ID |
| `SAUTIKIT_DEFAULT_AGENT_ID` | No | - | Agent used when a callback does not specify one |
| `SAUTIKIT_CALLBACK_TOKEN` | For Sautikit | - | Shared secret protecting public callback URLs |
| `SAUTIKIT_STREAM_SECRET` | No | callback token | HMAC secret for short-lived WebSocket URLs |
| `JOHNAIC_SERVER_URL` | Yes | - | Public server URL for webhooks |
| `JOHNAIC_WEBSOCKET_URL` | Yes | - | Public WebSocket URL |
| `SAMPLE_RATE` | No | 8000 | Audio sample rate in Hz |
| `MINIO_ENDPOINT` | Yes | - | MinIO server endpoint (e.g., `localhost:9000`) |
| `MINIO_ACCESS_KEY` | Yes | - | MinIO access key |
| `MINIO_SECRET_KEY` | Yes | - | MinIO secret key |
| `MINIO_SECURE` | No | `false` | Use secure connection (HTTPS) for MinIO |
| `VOICERA_BACKEND_URL` | No | `http://localhost:8000` | Backend API URL |
| `INTERNAL_API_KEY` | No | - | Internal API key for backend communication |
| `OPENAI_API_KEY` | * | - | OpenAI API key |
| `DEEPGRAM_API_KEY` | * | - | Deepgram API key |
| `CARTESIA_API_KEY` | * | - | Cartesia API key |
| `GOOGLE_STT_CREDENTIALS_PATH` | * | credentials/google_stt.json | Google STT credentials |
| `GOOGLE_TTS_CREDENTIALS_PATH` | * | credentials/google_tts.json | Google TTS credentials |
| `MSINGI_STT_URL` | * | - | Msingi-compatible STT REST server URL, for example the Swahili ASR plugin on `http://localhost:8001` |
| `INDIC_STT_SERVER_URL` | No | - | Legacy fallback for older Msingi STT deployments |
| `MSINGI_TTS_URL` | * | - | Msingi-compatible TTS REST server URL |
| `INDIC_TTS_SERVER_URL` | No | - | Legacy fallback for older Msingi TTS deployments |

\* Required based on configured providers

## Development

### Code Structure

- **`api/services.py`** - Factory functions for creating LLM, STT, TTS services
- **`api/bot.py`** - Pipecat pipeline setup and event handlers
- **`api/server.py`** - FastAPI routes and Vobiz integration

### Adding a New Provider

1. Create service implementation in `services/`
2. Add factory function in `api/services.py`
3. Add language mappings in `config/` if needed
