# Swahili TTS Dialect Coverage Notes

## Overview

The Swahili TTS plugin uses `msingiai/sauti_tts_v2`, a Swahili Chatterbox LoRA adapter trained by MsingiAI. The model is integrated into the Voice AI SDK through the Msingi-compatible `/tts/stream` interface.

Sauti TTS V2 is a language-adapted Swahili synthesis model. It is not currently a dialect-conditioned model with explicit Kenyan, Tanzanian, or Coastal speaker controls. Dialect coverage is therefore assessed through prompt coverage and human listening review.

## Supported Dialect Scope

| Dialect or register | Expected behavior | Notes |
|---|---|---|
| Standard Swahili | Strongest coverage | Suitable for formal assistants, education, public-service messaging, and advisory flows |
| Kenyan Swahili | Expected to be intelligible for formal prompts | Sheng and local code-switching should be reviewed manually |
| Tanzanian Swahili | Expected to perform well for standard phrasing | Formal advisory content is the preferred production register |
| Coastal Swahili | Prompt coverage included | Does not explicitly model coastal speaker identity or prosody |
| Urban/code-switched Swahili | Supported with higher risk | Upstream model card shows weaker ASR-judge intelligibility for code-switching |

## Domain Coverage

The benchmark prompt set includes:

- General assistant prompts
- Health advisory prompts
- Agricultural advisory prompts
- Public service prompts
- Finance prompts
- Code-switching prompts

These prompts verify that the plugin can synthesize responses expected in the Voice AI Pathways in Africa programme, including health and agricultural advisory use cases.

## Known Limitations

- A short reference audio prompt is required for speaker conditioning.
- The model does not currently expose explicit dialect, gender, or speaker controls through the SDK.
- `speaker` and `description` are accepted by the API for SDK compatibility, but the current backend uses Chatterbox reference-audio conditioning as the primary voice control.
- Dialect-specific prosody is not guaranteed.
- Raw numbers, abbreviations, URLs, and mixed English phrases should be normalized before synthesis.
- Code-switching requires additional listening review.

## Text Normalization Guidance

Before sending text to the TTS server, upstream application logic should:

- Expand digits into Swahili words, for example `100` to `mia moja`.
- Expand abbreviations and acronyms when natural pronunciation matters.
- Prefer complete sentences with punctuation.
- Avoid unsupported symbols and markdown.
- Use Standard Swahili for health, agricultural, and public-service advisory flows unless a dialect-specific voice model is available.

## Listening Review Rubric

For each generated sample, reviewers should score:

| Criterion | Scale | Description |
|---|---:|---|
| Intelligibility | 1-5 | Whether the words are understandable |
| Pronunciation | 1-5 | Whether Swahili phonemes and word stress sound acceptable |
| Naturalness | 1-5 | Whether rhythm, pauses, and prosody sound natural |
| Domain fit | 1-5 | Whether the voice is suitable for the target use case |
| Dialect fit | 1-5 | Whether the output is acceptable for the labelled dialect/register |

Scores below 3 should be accompanied by a short note identifying the problematic word, phrase, or prosodic pattern.

## Conclusion

The current plugin provides a Sauti TTS V2 baseline for Swahili synthesis in the Voice AI SDK. It is appropriate for formal health, agricultural, and public-service advisory use cases, while future work should add dialect-conditioned voices or additional fine-tuning datasets for Kenyan, Tanzanian, and Coastal variants.
