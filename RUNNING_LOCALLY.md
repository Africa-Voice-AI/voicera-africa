# Running VoicERA locally

The path below is the one verified end-to-end on 2026-08-31: backend + frontend
on the host, MongoDB + MinIO in Docker, speech served by **Monarch's hosted
Sauti** through the `/msingi` shim (no GPU, no Modal account needed).

```
browser :3000  ──►  Next.js proxy  ──►  FastAPI :8000  ──►  /msingi shim  ──►  Monarch (hosted Sauti)
                                              │
                                     MongoDB :27017 · MinIO :9000
```

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Docker | any recent | for MongoDB + MinIO |
| Python | 3.11+ | backend (`voicera_backend`) |
| Node.js | **≥ 20.9** | frontend is Next 16 and **rejects Node 18**. `nvm use 22` if you have nvm. |
| ffmpeg | any | audio decoding in the web-agent channel |
| A Monarch API key | - | from the Africa Compute Fund platform; drawn against a prepaid balance |

## 1. Infrastructure (Docker)

```bash
docker run -d --name voicera_mongo -p 27017:27017 mongo:7
docker run -d --name voicera_minio -p 9000:9000 -p 9001:9001 \
  -e MINIO_ROOT_USER=minioadmin -e MINIO_ROOT_PASSWORD=minioadmin \
  minio/minio server /data --console-address ":9001"
```

Mongo runs **without authentication** here (simplest for local dev). MinIO
console: <http://localhost:9001> (`minioadmin` / `minioadmin`).

> The repo's `voicera_backend/docker-compose.yml` instead runs Mongo with
> `admin` / `admin123` - if you use that, set `MONGODB_USER` / `MONGODB_PASSWORD`
> in the backend `.env` to match.

## 2. Backend (`voicera_backend`)

```bash
cd voicera_backend
python -m venv .venv && source .venv/bin/activate     # or your env of choice
pip install -r requirements.txt
```

Create `voicera_backend/.env` (gitignored):

```bash
# Mongo - no-auth local container
MONGODB_HOST=localhost
MONGODB_PORT=27017
MONGODB_USER=
MONGODB_PASSWORD=
MONGODB_DATABASE=voicera
MONGODB_AUTH_SOURCE=admin

DEBUG=True
SECRET_KEY=local-dev-only
INTERNAL_API_KEY=local-internal-key

# MinIO
MINIO_ENDPOINT=localhost:9000
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin

# Speech: Monarch hosted Sauti via the built-in /msingi shim (points back here)
MONARCH_API_KEY=mk_your_monarch_key
MSINGI_STT_URL=http://localhost:8000/msingi
MSINGI_TTS_URL=http://localhost:8000/msingi

FRONTEND_URL=http://localhost:3000
```

Run it:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Check:

```bash
curl http://localhost:8000/health          # {"status":"healthy","database":"connected"}
curl http://localhost:8000/msingi/health   # {"status":"healthy","provider":"monarch",...}
curl http://localhost:8000/docs            # Swagger UI
```

> First speech request after Monarch has been idle can take **2–9 minutes**
> (cold start); once warm it's ~1–2 s per hop. The shim retries transient
> `502/503/504/429` while it warms.

## 3. Frontend (`voicera_frontend`)

```bash
cd voicera_frontend
nvm use 22            # or any Node >= 20.9
npm install
```

Create `voicera_frontend/.env.local`:

```bash
NEXT_PUBLIC_API_URL=http://localhost:8000
API_URL=http://localhost:8000
NEXT_PUBLIC_JOHNAIC_SERVER_URL=http://localhost:7860
```

Run it:

```bash
npm run dev        # http://localhost:3000
```

## 4. Create a user and an agent

The dashboard needs a login; the web-agent voice channel it calls is public.

```bash
# sign up (generates a new org_id)
curl -sS http://localhost:8000/api/v1/users/signup \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"Test1234!","name":"You","company_name":"Test Co"}'

# log in -> {access_token, org_id}
curl -sS http://localhost:8000/api/v1/users/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"Test1234!"}'
```

Then either **build an agent in the dashboard** (Agents → Create New Agent), or
seed the **Hello Tractor MVP** agent - that one needs an OpenAI key first:

```bash
# add the org's OpenAI key: dashboard → Integrations → OpenAI
cd voicera_backend
python -m scripts.seed_hello_tractor_mvp --org-id <your_org_id>
```

Without an OpenAI key the agent still runs, in **echo mode** (ASR → repeats you
→ TTS) - enough to exercise the Monarch speech path.

## 5. Use it

Open <http://localhost:3000>, log in, open an agent, click **Talk to Agent**:
type a message or hold the mic. The reply streams back with per-stage latency
chips (`sauti` = the Monarch speech hop).

## Inspect the database

```bash
docker exec -it voicera_mongo mongosh voicera
```

```js
show collections
db.AgentConfig.find().pretty()
db.UserTable.find({}, { email: 1, org_id: 1, _id: 0 })
```

## Stop / reset

```bash
# stop app processes: Ctrl-C the uvicorn and npm terminals
docker rm -f voicera_mongo voicera_minio        # also wipes the DB
```

## Switching speech backend to Modal (contingency)

Point `MSINGI_STT_URL` / `MSINGI_TTS_URL` at the Modal GPU endpoints instead of
`.../msingi` and deploy `modal_speech_to_speech.py` - see
[MODAL_DEPLOYMENT.md](MODAL_DEPLOYMENT.md). Everything else is unchanged.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Node.js version ">=20.9.0" is required` | `nvm use 22` (or install Node 20+) before `npm run dev` |
| `/msingi/*` returns 502 for ~60 s then works | Monarch cold start - the edge times out at 60 s; retry, or hit `/msingi/health` first to warm it |
| `429 Rate exceeded` from `/msingi` | Monarch throttle - wait ~60 s |
| backend won't start, `ModuleNotFoundError` | `pip install -r voicera_backend/requirements.txt` in the active env |
| dashboard loads but no agents | log in first (localStorage token); agents are per-org |
| `pymongo`/auth errors | Mongo container has auth but `.env` doesn't (or vice-versa) - make them match |
