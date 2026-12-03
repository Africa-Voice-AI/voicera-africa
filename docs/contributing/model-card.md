# Model contribution card

Copy this template into your contribution and complete each section. Write "not measured", "unknown" or "not applicable" where appropriate, with a reason. Template prompts are questions for the contributor, not claims about an existing model.

## Identity and purpose

- Model name, task and contribution owner.
- Weight repository, immutable revision and checksum where available.
- Base model, adapter revision and required tokenizer/configuration.
- Supported language codes, dialect evidence and intended use cases.
- Unsupported uses and known limitations.

## Access and rights

- Code, base-model and adapter licenses, each with a source link.
- Access gates and steps for an independent contributor to obtain weights.
- Restrictions on commercial use, redistribution and reference voice recordings.

## Data and training

- Training datasets, versions, permitted uses and known evaluation overlap.
- Data preparation recipe, speaker/session split and leakage checks.
- Training recipe, code commit, seeds, hardware and checkpoint selection.
- Adapter/base compatibility and inference dependencies.

## Integration and operation

- Server entry point, installation commands and environment variable names.
- Request/response format, sample rates and supported endpoints.
- Provider, model and language identifiers used in the SDK.
- Supported browser/phone channels and routing behavior.
- CPU/GPU memory, precision, warm-up and concurrency constraints.
- Timeout, empty-output and stream-error behavior.
- Network dependencies and offline behavior actually tested.

## Evaluation

- Link to a completed evaluation record and authorized test manifests.
- Clean versus field/telephone results, with speaker counts and uncertainty.
- Dialect and code-switching evidence, number/date tests and failure counts.
- TTS listening protocol and results, where applicable.
- Unmeasured conditions and intended follow-up, without invented dates.

## Maintenance

- Maintainer contact through the repository.
- Compatibility expectations, version changes and rollback procedure.
