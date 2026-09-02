# Sautikit integration

Voicera uses Sautikit as the Kenyan phone-network leg while keeping its own
Msingi speech models, LLM configuration, tools, recordings, and transcripts.
The integration is full-duplex: Sautikit sends 16 kHz signed little-endian PCM
to Voicera and plays PCM returned on the same WebSocket.

## Routes

| Route | Purpose |
|---|---|
| `POST /sautikit/voice` | Sautikit voice callback; returns a `<Stream>` response |
| `WS /sautikit/stream/{agent_id}` | Bidirectional PCM bridge into Pipecat |
| `POST /sautikit/events` | Number lifecycle and Stream status callbacks |
| `POST /sautikit/call` | Voicera wrapper for Sautikit `POST /v1/calls` |
| `GET /sautikit/calls/{call_id}` | Read the current or final call state |

The WebSocket accepts the required `audio.drachtio.org` subprotocol. Stream
URLs are short-lived and HMAC-signed, and public callback routes require a
separate shared token because Sautikit number `events_url` callbacks are not
signed.

## 1. Configure deployment secrets

Create independent callback and Stream secrets locally:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Set these variables on the `voicera-voice-server` deployment. Do not put their
values in Git:

```dotenv
SAUTIKIT_API_KEY=<key with calls.create,calls.read,numbers.read>
SAUTIKIT_FROM_NUMBER=+254XXXXXXXXX
SAUTIKIT_DEFAULT_AGENT_ID=<existing Voicera agent id>
SAUTIKIT_CALLBACK_TOKEN=<first generated value>
SAUTIKIT_STREAM_SECRET=<second generated value>
JOHNAIC_SERVER_URL=https://voice.example.com
JOHNAIC_WEBSOCKET_URL=wss://voice.example.com
```

`SAUTIKIT_STREAM_SECRET` is optional and falls back to
`SAUTIKIT_CALLBACK_TOKEN`, but separate production secrets are recommended.

## 2. Configure the Sautikit number

In Sautikit, open **Numbers → your number → Config**.

Set **Incoming calls** to **Callback url** and enter:

```text
https://voice.example.com/sautikit/voice?agent_id=YOUR_AGENT_ID&token=YOUR_CALLBACK_TOKEN
```

Set **Outgoing calls** to **Callback url**. The `Connect` mode bypasses the
number callback and is not suitable for the Voicera agent stream.

Set **Events endpoint** to:

```text
https://voice.example.com/sautikit/events?agent_id=YOUR_AGENT_ID&token=YOUR_CALLBACK_TOKEN
```

Both URLs must use HTTPS in production.

## 3. Test inbound

Call the Sautikit number. The expected path is:

```text
phone → Sautikit → POST /sautikit/voice
      → WS /sautikit/stream/{agent_id}
      → Msingi STT → Voicera LLM/tools → Msingi TTS
      → Sautikit → phone
```

Voicera saves the audio and transcript through the existing MinIO/backend path
when the WebSocket closes.

## 4. Test outbound

Run this against the deployed voice server:

```bash
curl -X POST "https://voice.example.com/sautikit/call" \
  -H "X-API-Key: $INTERNAL_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "customer_number": "+2547XXXXXXXX",
    "agent_id": "YOUR_AGENT_ID",
    "client_request_id": "voicera-test-001"
  }'
```

The response is Sautikit's immediate call-creation response, normally including
`call_id`, `session_id`, and an initial status such as `ringing`. It returns
before the callee answers.

Read the later/final state with:

```bash
curl "https://voice.example.com/sautikit/calls/CALL_ID" \
  -H "X-API-Key: $INTERNAL_API_KEY"
```

The number's events endpoint also receives ringing, answered, completed, and
failed lifecycle changes.

## Operational notes

- Never expose `SAUTIKIT_API_KEY` in frontend code.
- `/sautikit/call` and `/sautikit/calls/{call_id}` also require Voicera's
  existing `X-API-Key: INTERNAL_API_KEY` service-to-service header.
- Use a distinct `client_request_id` for every logical call. Voicera derives a
  bounded idempotency key from it so retries do not create duplicate live legs.
- Only dial contacts who have consented to receive calls.
- Sautikit inbound calls and outbound calls have different billing rules; check
  the current Sautikit pricing page before production traffic.
- The adapter listens only to `inbound_track`, preventing the agent's own audio
  from being transcribed back into the conversation.
