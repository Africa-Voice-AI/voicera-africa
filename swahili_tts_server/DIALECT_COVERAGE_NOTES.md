# Swahili TTS Dialect Coverage Notes

> **Note (July 2026):** production now serves `msingiai/sauti-tts-swahili-voxcpm`
> (VoxCPM2 full SFT, trained on CINECA Leonardo) on Modal GPUs; the local plugin
> in this directory remains the legacy Sauti TTS V2 (Chatterbox LoRA) option.
> These notes apply to both generations; rows and limitations that differ
> between them are marked. See `DELIVERABLE_2_TECHNICAL_REPORT.md` for the
> production model's full evaluation.

## Overview

The Voice AI SDK synthesizes Swahili through the Msingi-compatible
`/tts/stream` interface. Production uses `msingiai/sauti-tts-swahili-voxcpm`,
a full supervised fine-tune of VoxCPM2 on a ~500-hour pooled Swahili corpus
with zero-shot voice cloning; the self-hosted fallback is the
`msingiai/sauti_tts_v2` Chatterbox LoRA.

Both are language-adapted Swahili synthesis models, not dialect-conditioned
models with explicit Kenyan, Tanzanian, or Coastal speaker controls. Dialect
coverage is therefore assessed through prompt coverage and human listening
review.

## Supported Dialect Scope

| Dialect or register | Expected behavior | Notes |
|---|---|---|
| Standard Swahili | Strongest coverage | Suitable for formal assistants, education, public-service messaging, and advisory flows |
| Kenyan Swahili | Expected to be intelligible for formal prompts | Sheng and local code-switching should be reviewed manually |
| Tanzanian Swahili | Expected to perform well for standard phrasing | Formal advisory content is the preferred production register |
| Coastal Swahili | Prompt coverage included | Does not explicitly model coastal speaker identity or prosody |
| Urban/code-switched Swahili | Supported with higher risk | Measured weak spot on the production model: CER 0.090 for code-switch vs ~0.007 for plain Swahili (Swahili-tuned ASR judge) |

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

- A short (~5 s) reference audio clip is required for speaker conditioning. In
  production this is managed server-side: curated reference clips live on the
  Modal assets volume and are selected via the `speaker` field.
- **Voice selection (production):** `speaker` values `female`, `male`, and
  `default` map to cloned reference voices; timbre comes entirely from the
  reference clip. On the legacy local plugin, `speaker`/`description` are
  accepted for SDK compatibility only.
- Neither generation exposes explicit dialect controls; dialect-specific
  prosody is not guaranteed.
- **Text normalization (production):** numbers, currency (KSh/TSh/USh), and
  percentages are expanded to Swahili words automatically before synthesis.
  Abbreviations, URLs, and mixed English phrases should still be normalized
  upstream.
- Code-switching requires additional listening review (see measured gap above).

## Text Normalization Guidance

Before sending text to the TTS server, upstream application logic should:

- Expand digits into Swahili words, for example `100` to `mia moja`.
  (Handled automatically by the production service for numbers, currency, and
  percentages — e.g. `KSh 1,500` → *shilingi elfu moja mia tano*; still
  required upstream when using the legacy local plugin.)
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

Production Swahili synthesis is provided by the CINECA-trained VoxCPM2 full
fine-tune (`msingiai/sauti-tts-swahili-voxcpm`), with Sauti TTS V2 retained as
the self-hosted fallback in this directory. Both are appropriate for formal
health, agricultural, and public-service advisory use cases; future work
should target the measured code-switch gap and add dialect-conditioned voices
or fine-tuning data for Kenyan, Tanzanian, and Coastal variants.
