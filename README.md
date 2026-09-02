# VoicERA Africa

For the end-to-end streaming VoxCPM, RAG, and tool-calling demo, see
[HELLO_TRACTOR_MVP.md](HELLO_TRACTOR_MVP.md).

Africa's open voice AI platform: build, configure, and talk to **Swahili voice
agents** — in the browser or over the phone. Real-time Sauti speech models
(Msingi AI) on GPU, LLM-powered personas per agent, and a full management
dashboard.

**Highlights**

- 🎙️ **Talk to Agent** — every agent card in the dashboard opens a hands-free
  voice conversation (browser VAD turn-taking, barge-in, live typing, streamed
  per-sentence speech) plus text chat. No phone number needed.
- 🗣️ **Sauti Swahili speech stack** on Modal GPUs: `msingiai/sauti-asr` (STT)
  and `msingiai/sauti-tts-swahili-voxcpm` — a full supervised fine-tune of
  VoxCPM2 on a ~500-hour Swahili corpus, **trained on the CINECA Leonardo
  supercomputer** (4× A100-64GB; the fine-tuning guide lives in the separate documents repository (`voicera-docs`)) —
  plain-Swahili CER 0.007, zero-shot voice cloning (female/male reference
  voices), and Swahili number/currency normalization.
- ⚡ **Streaming pipeline** like modern voice modes: ASR → LLM token deltas →
  per-sentence TTS, pipelined so the agent starts speaking while it is still
  thinking. See [WEB_AGENT_API.md](WEB_AGENT_API.md).
- 📞 **Kenyan telephony** — Sautikit full-duplex raw-PCM streaming plus an
  Africa's Talking Record/Play conversation loop for real
  Kenyan/Tanzanian/Ugandan numbers (`voice_2_voice_server/api/africastalking.py`),
  alongside the original Vobiz streaming pipeline and a Jambonz bridge.
- ☁️ **One-click cloud deploy**: [render.yaml](render.yaml) blueprint
  (backend + frontend + voice server on Render) + MongoDB Atlas + Modal GPUs.

**Documentation map**

| Doc | Covers |
|---|---|
| [RUNNING_LOCALLY.md](RUNNING_LOCALLY.md) | Verified local dev setup (backend + frontend on host, Mongo/MinIO in Docker, Monarch speech) |
| [WEB_AGENT_API.md](WEB_AGENT_API.md) | HTTP API to converse with agents (streaming NDJSON, chat, voice, TTS) |
| [MONARCH_SETUP.md](MONARCH_SETUP.md) | Primary speech backend: hosted Sauti on Monarch via the `/msingi` shim |
| [MODAL_DEPLOYMENT.md](MODAL_DEPLOYMENT.md) | Contingency speech backend: GPU speech services on Modal |
| [render.yaml](render.yaml) | Render blueprint + the env vars each service needs (comments inside) |
| [TEAM_ACCESS.md](TEAM_ACCESS.md) | Giving teammates scoped MongoDB Atlas access without exposing provider keys |
| [VOIP_SETUP.md](VOIP_SETUP.md) | Legacy VoIP/Vobiz setup |
| [SAUTIKIT_SETUP.md](SAUTIKIT_SETUP.md) | Sautikit number, PCM stream, events, and outbound calls |
| This file | Local development, Docker services, Makefile |

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                         VoicERA_mono_repository                  │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐       │
│  │   Frontend   │    │   Backend    │    │ Voice Server │       │
│  │   (Next.js)  │◄──►│  (FastAPI)   │◄──►│  (Pipecat)   │       │
│  │   :3000      │    │   :8000      │    │   :7860      │       │
│  └──────────────┘    └──────────────┘    └──────────────┘       │
│                             │                   │                │
│                             ▼                   ▼                │
│                      ┌──────────────┐    ┌──────────────┐       │
│                      │   MongoDB    │    │    MinIO     │       │
│                      │   :27017     │    │  :9000/:9001 │       │
│                      └──────────────┘    └──────────────┘       │
│                                                                  │
│  ┌──────────────────────────────────────────────────────┐       │
│  │            Optional: Local Msingi Servers             │       │
│  │  ┌──────────────┐              ┌──────────────┐      │       │
│  │  │  STT Server  │              │  TTS Server  │      │       │
│  │  │   :8001      │              │   :8002      │      │       │
│  │  └──────────────┘              └──────────────┘      │       │
│  └──────────────────────────────────────────────────────┘       │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

## Services

| Service | Port | Description |
|---------|------|-------------|
| `frontend` | 3000 | Next.js web dashboard for agent management |
| `backend` | 8000 | FastAPI REST API for data management |
| `voice_server` | 7860 | Real-time voice processing with Pipecat |
| `mongodb` | 27017 | Primary database |
| `minio` | 9000/9001 | Object storage for recordings & transcripts |
| `swahili_stt_server` | 8001 | Local Swahili ASR (`msingiai/sauti-asr`), Msingi-compatible STT interface |
| `swahili_tts_server` | 8002 | Local Swahili TTS, Msingi-compatible TTS interface |

> In production the STT/TTS run on Modal GPUs instead of these local servers —
> the interfaces are identical, so `MSINGI_STT_URL` / `MSINGI_TTS_URL` simply
> point at the Modal endpoints (see [MODAL_DEPLOYMENT.md](MODAL_DEPLOYMENT.md)).

### Africa's Talking (real phone numbers)

Set `AT_USERNAME`, `AT_API_KEY`, `AT_CALLER_ID` in `voice_2_voice_server/.env`
and point your Africa's Talking number's voice callback at:

```
https://<voice-server-host>/at/answer?agent_id=<agent_id>
```

The call runs as a Record/Play loop through the same agent config, Sauti
speech services, and per-org OpenAI key as every other channel. Outbound calls:
`POST /at/call` with `{"to": "+2547...", "agent_id": "..."}`.

---

## Quick Start

> **No GPU? Demo on Modal:** the Swahili ASR/TTS stack and a complete browser
> speech-to-speech demo (ASR → OpenAI-compatible LLM → TTS) can be deployed to
> Modal GPUs with one command — see [MODAL_DEPLOYMENT.md](MODAL_DEPLOYMENT.md).

### Prerequisites

- Docker & Docker Compose
- Node.js 18+ (for local frontend development)
- Python 3.10+ (for local voice server development)
- CUDA-capable GPU (optional, for local Msingi servers)

### 1. Clone and Setup Environment

```bash
git clone <repository-url>
cd voicera_mono_repository
```

### 2. Configure Environment Variables

Copy the example environment files and configure them:

```bash
# Backend
cp voicera_backend/env.example voicera_backend/.env

# Frontend
cp voicera_frontend/.env.example voicera_frontend/.env.local

# Voice Server
cp voice_2_voice_server/.env.example voice_2_voice_server/.env

# Msingi-compatible voice plugins (optional)
cp swahili_stt_server/.env.example swahili_stt_server/.env
cp swahili_tts_server/.env.example swahili_tts_server/.env
```

See [Environment Configuration](#environment-configuration) below for detailed variable descriptions.

### 3. Start All Services

```bash
# Build all Docker images
make build-all-services

# Start all services
make start-all-services

# Stop all services
make stop-all-services
```

---

## Makefile Commands

The Makefile provides convenient commands for managing the services:

### Primary Commands

| Command | Description |
|---------|-------------|
| `make build-all-services` | Build Docker images for all core services (mongodb, backend, minio, frontend, voice_server) |
| `make start-all-services` | Start all core services in detached mode |
| `make stop-all-services` | Stop all core services |

### Backend-Only Commands

| Command | Description |
|---------|-------------|
| `make build-backend-services` | Build only backend infrastructure (mongodb, backend, minio) |
| `make start-backend-services` | Start backend services without frontend/voice |
| `make stop-backend-services` | Stop backend services |

### Development Commands

| Command | Description |
|---------|-------------|
| `make start-frontend` | Start frontend dev server locally (kills existing :3000 process) |
| `make start-voice-only-services` | Start Msingi STT/TTS and voice server locally (requires venv) |
| `make start-dev` | Start everything for local development |
| `make stop-dev` | Stop all development services |
| `make stop-all-ports` | Force kill all service ports (3000, 27017, 8000, 8001, 8002, 7860) |

---

## Environment Configuration

### Backend (`voicera_backend/.env`)

```bash
# MongoDB Configuration
MONGODB_HOST=localhost          # Use 'mongodb' when running in Docker
MONGODB_PORT=27017
MONGODB_USER=admin
MONGODB_PASSWORD=your-mongodb-password
MONGODB_DATABASE=voicera
MONGODB_AUTH_SOURCE=admin

# Application
DEBUG=False
SECRET_KEY=your-secret-key      # Generate: python -c "import secrets; print(secrets.token_urlsafe(32))"

# Email (Mailtrap)
MAILTRAP_API_TOKEN=your-mailtrap-token
MAILTRAP_FROM_EMAIL=noreply@voicera.com
MAILTRAP_FROM_NAME=VoicERA
FRONTEND_URL=http://localhost:3000

# Internal API (service-to-service auth)
INTERNAL_API_KEY=your-internal-api-key

# MinIO Storage
MINIO_ENDPOINT=minio:9000       # Use 'localhost:9000' for local dev
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin

# Vobiz Telephony API
VOBIZ_API_BASE_URL=https://api.vobiz.in/v1
VOBIZ_ACCOUNT_ID=your-account-id
VOBIZ_AUTH_ID=your-auth-id
VOBIZ_AUTH_TOKEN=your-auth-token
```

### Frontend (`voicera_frontend/.env.local`)

```bash
# API URLs
NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1
API_URL=http://localhost:8000
VOICE_SERVER_URL=http://localhost:7860

# When running in Docker, use service names:
# NEXT_PUBLIC_API_URL=http://nginx:8080/api/v1
# API_URL=http://backend:8000
# VOICE_SERVER_URL=http://voice_server:7860
```

### Voice Server (`voice_2_voice_server/.env`)

```bash
# Vobiz Telephony API
VOBIZ_AUTH_ID=your-vobiz-auth-id
VOBIZ_AUTH_TOKEN=your-vobiz-auth-token
VOBIZ_API_BASE=https://api.vobiz.in/v1
VOBIZ_CALLER_ID=+91XXXXXXXXXX

# Server URLs (your public domain)
JOHNAIC_SERVER_URL=https://your-server-domain.com
JOHNAIC_WEBSOCKET_URL=wss://your-server-domain.com

# Backend API
VOICERA_BACKEND_URL=http://localhost:8000   # Use 'http://backend:8000' in Docker
INTERNAL_API_KEY=your-internal-api-key      # Must match backend's INTERNAL_API_KEY

# MinIO Storage
MINIO_ENDPOINT=localhost:9000               # Use 'minio:9000' in Docker
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin
MINIO_SECURE=false

# Bhashini STT (cloud-based)
BHASHINI_API_KEY=your-bhashini-api-key
BHASHINI_SOCKET_URL=wss://dhruva-api.bhashini.gov.in

# Local Msingi-compatible voice plugins
MSINGI_STT_URL=http://localhost:8001
MSINGI_TTS_URL=http://localhost:8002
```

### Swahili ASR Plugin (`swahili_stt_server/.env`)

```bash
# HuggingFace Token (if model is gated)
HF_TOKEN=your-huggingface-token

# Server port (default: 8001)
PORT=8001
```

### Swahili TTS Plugin (`swahili_tts_server/.env`)

```bash
# HuggingFace Token (if model is gated)
HF_TOKEN=your-huggingface-token

# Server port (default: 8002)
PORT=8002
```

---

## Development Setup

### Local Development (without Docker)

1. **Start infrastructure with Docker:**
   ```bash
   make start-backend-services
   ```

2. **Start frontend locally:**
   ```bash
   cd voicera_frontend
   npm install
   npm run dev
   ```

3. **Start voice server locally:**
   ```bash
   cd voice_2_voice_server
   python -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   python main.py
   ```

4. **Start Msingi-compatible voice plugins (optional):**
   ```bash
   # STT Server
   cd swahili_stt_server
   python -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   python server.py --port 8001

   # Swahili TTS Plugin (in another terminal)
   cd swahili_tts_server
   python -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   python server.py
   ```

### Using the Combined Dev Command

```bash
# Start everything for development
make start-dev

# Stop everything
make stop-dev
```

---

## API Endpoints

### Backend API (`:8000`)
- `GET /api/v1/agents` - List agents
- `POST /api/v1/agents` - Create agent
- `GET /api/v1/meetings` - List call meetings
- `GET /api/v1/call-recordings` - List recordings
- Swagger docs: `http://localhost:8000/docs`

### Voice Server (`:7860`)
- `GET /` - Health check
- `GET /health` - Detailed health
- `POST /outbound/call/` - Initiate outbound call
- `WS /agent/{agent_id}` - WebSocket for audio streaming
- Swagger docs: `http://localhost:7860/docs`

### MinIO Console (`:9001`)
- Web UI for managing object storage
- Default credentials: `minioadmin` / `minioadmin`

---

## Troubleshooting

### Port Already in Use
```bash
make stop-all-ports
```

### Docker Network Issues
```bash
docker compose down -v
docker network prune
make start-all-services
```

### View Service Logs
```bash
docker compose logs -f backend
docker compose logs -f voice_server
docker compose logs -f frontend
```

### Reset Database
```bash
docker compose down -v
docker volume rm voicera_mono_repository_mongodb_data
make start-all-services
```

---

## License

Proprietary - All rights reserved.
