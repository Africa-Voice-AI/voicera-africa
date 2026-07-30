# Hello Tractor Voice MVP

This MVP is intentionally split into two modes:

- **Demo mode:** local simulated availability and callback requests. It is safe
  to demonstrate without partner API credentials.
- **Partner mode:** the guarded REST tools in `PARTNER_TOOLS.md` call confirmed
  Hello Tractor endpoints after the partner provides their API contract.

## Seed the demo

1. Add an OpenAI key for the target organization in **Integrations**. It is
   needed for both the agent and embeddings.
2. From `voicera_backend`, run:

   ```bash
   python scripts/seed_hello_tractor_mvp.py --org-id YOUR_ORG_ID
   ```

   To select the accelerated VoxCPM service immediately:

   ```bash
   python scripts/seed_hello_tractor_mvp.py --org-id YOUR_ORG_ID --tts-provider nanovllm
   ```

3. In the dashboard, open **Hello Tractor MVP** and use **Talk to Agent**.

The seed creates a Swahili agent, ingests
`examples/hello_tractor_mvp_knowledge.md`, enables RAG, and adds two tool
calls: `check_tractor_availability` and `create_tractor_service_request`.
Requests are stored in MongoDB collection `HelloTractorMvpRequests` with a
`demo_request_received` status. They do not reach Hello Tractor.

## Low-latency speech

The browser channel now forwards PCM chunks from `/tts/stream`, so it can start
playing VoxCPM audio before a whole sentence WAV has finished. The phone server
also supports `NanoVLLMVoxCPM` as a TTS provider using a Nano-vLLM VoxCPM
service's raw PCM `/generate` endpoint.

Nano-vLLM accelerates and batches the **TTS** portion of the S2S pipeline. ASR,
RAG, the response LLM, network time, and end-of-speech detection remain separate
latency contributors. Voicera pipelines the first completed clause into TTS and
plays PCM chunks through one Web Audio timeline so audio begins early without a
new player (and a gap) for every chunk.

Set `NANOVLLM_VOXCPM_URL` in both the backend and voice-server deployment, then
set the agent's `tts_model.name` to `NanoVLLMVoxCPM`. The Modal service
pre-encodes the existing `sauti-demo-assets/reference.wav` once at startup, so
the voice remains consistent without shipping reference audio on every turn.

Deploy Nano-vLLM on the existing Modal GPU platform:

```bash
modal deploy modal_nanovllm_voxcpm.py
```

The Modal service reuses the project's `hf-hub-cache` and `sauti-demo-assets`
volumes. Its default is `openbmb/VoxCPM2`, the upstream multilingual safetensors
checkpoint that supports Swahili. To use the existing Msingi fine-tune instead,
deploy with `NANOVLLM_MODEL_ID=msingiai/sauti-tts-swahili-voxcpm` after confirming
that release has safetensors weights. Nano-vLLM does not load `.pt`-only releases.

Set the deployed Modal web URL as `NANOVLLM_VOXCPM_URL` in **both** Render
services (`voicera-backend` and `voicera-voice-server`), then seed with
`--tts-provider nanovllm`.

Verify the engine before seeding the accelerated agent:

```bash
curl https://YOUR_WORKSPACE--voicera-nanovllm-voxcpm-web.modal.run/health
curl --fail https://YOUR_WORKSPACE--voicera-nanovllm-voxcpm-web.modal.run/ready
curl -N https://YOUR_WORKSPACE--voicera-nanovllm-voxcpm-web.modal.run/generate \
  -H "Content-Type: application/json" \
  -d '{"target_text":"Habari, karibu Hello Tractor.","response_format":"pcm"}' \
  --output hello-tractor.pcm
```

The Modal image pins the reviewed upstream commit
`0ef61b0ba634dbf2fad9e916bc4fb696a3c0f51f`; review upstream changes before
updating it. Nano-vLLM-VoxCPM is MIT-licensed and is built as a separate service,
so no upstream source is copied into this repository.

The Nano-vLLM deployment requires an NVIDIA CUDA GPU and FlashAttention; it is
not a CPU fallback. Keep the current Msingi VoxCPM endpoint configured as the
fallback until you have benchmarked the target GPU.

## MVP acceptance check

In **Talk to Agent**, ask:

1. `Mnaleta trekta Nakuru?`
2. Give a future date and say `plau`.
3. Ask to create a request, then provide name, phone, acreage, and confirm the
   repeated details.

The agent must identify availability as demo-only, consult the sample knowledge
base, ask for missing fields, request explicit confirmation, return an
`HT-DEMO-*` reference, and save the record in `HelloTractorMvpRequests`.

Run the GPU-independent integration tests from `voicera_backend`:

```bash
python -m unittest discover -s tests -v
```
