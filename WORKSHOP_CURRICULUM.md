# African Voice AI SDK: Technical Workshop Curriculum

This document outlines the curriculum for the technical workshops (Month 3 to Month 6) designed to teach community developers, researchers, and engineers how to build, extend, and deploy components within the open-source African Voice AI SDK.

## Target Audience
Software engineers, AI researchers, and students with basic Python knowledge who want to build localized voice AI applications for African languages.

## Workshop Structure
*   **Format:** Hybrid (In-person sessions + Virtual livestreams)
*   **Duration:** 4 core modules delivered over 8 weeks (2 weeks per module)
*   **Delivery Style:** 30% Theory & Architecture, 70% Hands-on Coding

---

### Module 1: Introduction to Voice AI & The African SDK
**Objective:** Understand the decoupled architecture of Voice AI applications and run the local testing pipeline.

*   **Session 1.1: The State of African Voice AI**
    *   Challenges in low-resource language modeling.
    *   Overview of the VoicERA Africa initiative and SDK architecture.
*   **Session 1.2: Local Setup & The Test Pipeline**
    *   Environment setup and dependency management.
    *   Running the offline `test_voice_pipeline.py` script.
    *   *Hands-on:* Generating Swahili test audio and passing it through the offline ASR -> LLM -> TTS pipeline.

### Module 2: Integrating and Extending ASR & TTS Plugins
**Objective:** Learn how to wrap Hugging Face models into optimized FastAPI REST plugins.

*   **Session 2.1: Building an ASR Plugin**
    *   Working with `transformers` and Whisper models.
    *   Handling audio encodings, sample rates, and streaming chunks.
    *   *Hands-on:* Modifying `swahili_stt_server` to support a new dialect or a custom fine-tuned model.
*   **Session 2.2: Building a Low-Latency TTS Plugin**
    *   TTS architectures: VITS vs. Parler-TTS.
    *   Streaming NDJSON outputs for low-latency voice responses.
    *   *Hands-on:* Testing the `swahili_tts_server` and measuring time-to-first-byte (TTFB).

### Module 3: LLM Integration and Prompt Engineering
**Objective:** Connect local and cloud-based LLMs to the voice pipeline.

*   **Session 3.1: Connecting Cloud APIs**
    *   Integrating OpenAI-compatible endpoints (e.g., DeepSeek, Grok).
    *   Injecting API keys securely.
    *   *Hands-on:* Modifying the server pipeline to route inference to DeepSeek via the Pipecat framework.
*   **Session 3.2: Localized LLMs & Prompting**
    *   Using local models like `CraneAILabs/swahili-gemma-1b`.
    *   Crafting system prompts for spoken conversational agents (handling punctuation, numbers, and slang).

### Module 4: Real-time Streaming & Production Deployment
**Objective:** Move from REST batch processing to real-time WebSockets using Pipecat.

*   **Session 4.1: The Pipecat Framework**
    *   Understanding Frames, Pipelines, and Tasks.
    *   Handling VAD (Voice Activity Detection) and user interruptions.
    *   *Hands-on:* Reviewing `voice_2_voice_server/api/bot.py` and tracking an audio frame's lifecycle.
*   **Session 4.2: Telephony Integration & Deployment**
    *   Connecting the Pipecat server to SIP/telephony providers (Vobiz/Ubona).
    *   Docker containerization and orchestration (`docker-compose.yml`).
    *   *Hands-on:* Deploying the full stack to a cloud VM.

---

## Deliverables & Assessment
To successfully complete the workshop track, participants must:
1.  Fork the SDK repository.
2.  Successfully run a localized test pipeline utilizing at least one custom component (e.g., a new TTS voice or a custom LLM prompt).
3.  Submit a Pull Request or a demo recording of their modified pipeline.
