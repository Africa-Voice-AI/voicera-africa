# VoicERA VoIP Setup — 3CX + Jambonz + Msingi AI

## Architecture

```
Phone Number (PSTN/SIP)
         │
    ┌────▼─────┐
    │   3CX    │  PBX: queues, extensions, IVR, call recording
    │   :5060  │  Free tier: 10 users
    └────┬─────┘
         │ SIP Trunk
    ┌────▼─────┐
    │ Jambonz  │  Voice AI orchestrator
    │   :5060  │  Routes audio to custom speech vendors
    └────┬─────┘
         │ WebSocket (STT) + HTTP (TTS)
    ┌────▼─────┐
    │  Bridge  │  Jambonz Custom Speech API adapter
    │   :3456  │  Translates protocols for our models
    └────┬─────┘
         │
    ┌────▼─────────────────────────────────┐
    │       Msingi AI Pipeline             │
    │  sauti-asr (:8001) → LLM → sauti-tts (:8002) │
    └──────────────────────────────────────┘
```

## What You Need

1. **Phone number** — from any SIP provider (Twilio, Telnyx, VoIP.ms, etc.)
2. **3CX license** — free tier supports 10 users, self-hosted on Linux
3. **Jambonz** — open source, self-hosted on same or separate VM
4. **This repo** — Msingi AI pipeline + Jambonz bridge (already built)

## Step 1: Deploy Msingi AI Pipeline + Bridge

Already running on the Voicera VM (135.225.111.180):

```bash
# Pipeline is running:
# STT (sauti-asr):  port 8001
# TTS (sauti-tts):  port 8002
# LLM (Gemma):      port 8080

# Start the Jambonz bridge:
cd ~/voicera/jambonz_bridge
source ~/voicera_env/bin/activate
pip install -r requirements.txt
python server.py --port 3456
```

## Step 2: Install Jambonz (self-hosted)

```bash
# On a VM with Docker:
# Option A: Docker compose (recommended)
git clone https://github.com/jambonz/jambonz-infrastructure.git
cd jambonz-infrastructure
# Follow Azure deployment guide at docs.jambonz.org

# Option B: Bare metal with install script
# See: https://docs.jambonz.org/guides/get-started/deployment-options
```

### Configure Jambonz Custom Speech Vendor

In Jambonz portal → Settings → Speech → Add Custom Vendor:

| Field | Value |
|-------|-------|
| Name | Msingi AI |
| STT WebSocket URL | `ws://135.225.111.180:3456/transcribe` |
| TTS HTTP URL | `http://135.225.111.180:3456/synthesize` |
| API Key | `crane-ai-voicera` |

### Create Jambonz Application

Create an application that uses the "agent" verb:
```json
{
  "verb": "agent",
  "llm": {
    "type": "custom",
    "url": "http://135.225.111.180:8080/v1",
    "model": "CraneAILabs/swahili-gemma-1b",
    "systemPrompt": "Wewe ni msaidizi wa Crane AI Labs. Jibu kwa Kiswahili."
  },
  "stt": {"vendor": "msingi-ai"},
  "tts": {"vendor": "msingi-ai", "language": "sw", "voice": "default"}
}
```

## Step 3: Install 3CX

```bash
# Self-hosted on a separate Linux VM (Debian 12 recommended):
wget -O- https://downloads-global.3cx.com/downloads/debianrepository/install.sh | bash
sudo 3cx --install

# Web admin: https://<3cx-ip>:5001
# SIP: port 5060 (UDP/TCP), 5061 (TLS)
```

### Connect 3CX to Jambonz

1. In 3CX Admin → SIP Trunks → Add SIP Trunk
2. Type: Generic SIP Trunk
3. Registrar/Proxy: `<jambonz-sbc-ip>:5060`
4. Transport: TCP
5. Create outbound rule routing specific extensions to this trunk

### Connect SIP Provider to 3CX

1. Get SIP credentials from your provider (Twilio, Telnyx, etc.)
2. In 3CX → SIP Trunks → Add your provider
3. Assign phone number → route inbound to AI agent queue

## Quick Test (without 3CX/Jambonz)

Test the bridge directly:
```bash
# TTS via bridge
curl -X POST http://localhost:3456/synthesize \
  -H "Authorization: Bearer crane-ai-voicera" \
  -H "Content-Type: application/json" \
  -d '{"text": "Habari, ninaweza kukusaidia?", "language": "sw", "voice": "default"}' \
  -o test.wav

# Play it
aplay test.wav  # or ffplay test.wav

# Health check
curl http://localhost:3456/health
```

## Phone Number Options

| Provider | Cost | Notes |
|----------|------|-------|
| **Twilio** | $1.15/mo + $0.0085/min | Easy SIP trunk setup, many countries |
| **Telnyx** | $1/mo + $0.005/min | Good Africa coverage, SIP trunking |
| **VoIP.ms** | $0.85/mo + $0.01/min | Budget option, SIP trunk compatible |
| **Africa's Talking** | Varies | African phone numbers, API + SIP |

## Security Notes

- Use TLS (port 5061) for SIP connections in production
- Set strong API keys for the bridge
- Firewall: only allow SIP traffic from known IPs
- Consider VPN between 3CX ↔ Jambonz ↔ Pipeline VMs
