# Swahili ASR Data Preparation and Fine-Tuning

This document covers the data preparation and model fine-tuning process for the Swahili ASR plugin used in Deliverable 1. The production plugin defaults to `msingiai/sauti-asr` and exposes the SDK-standard `/transcribe` interface.

## Dataset Layout

The benchmark and training data used by the current Modal workflow is stored in the `msingi-ai` Modal workspace:

| Volume | Path | Purpose |
|---|---|---|
| `sauti-asr-data` | `/swahili_asr/train_metadata.csv` | Training manifest |
| `sauti-asr-data` | `/swahili_asr/validation_metadata.csv` | Validation manifest |
| `sauti-asr-data` | `/swahili_asr/test_metadata.csv` | Held-out benchmark manifest |
| `sauti-asr-data` | `/swahili_asr/wavs/` | Audio clips |
| `sauti-inference-models` | `/asr/msingiai-sauti-asr` | Staged inference model |

The metadata files are pipe-delimited CSV files:

```text
audio_path|text|duration|source|speaker_id|gender
/data/swahili_asr/wavs/fleurs/fleurs_test_0.wav|...|18.000|fleurs|1999|0
```

Current held-out test split:

| Source | Samples | Audio hours |
|---|---:|---:|
| FLEURS | 487 | 1.928 |
| OpenSLR | 1,991 | 1.843 |
| Total | 2,478 | 3.771 |

## Data Preparation Requirements

All ASR training, validation, and benchmark data should be normalized into the same manifest shape:

| Field | Required | Description |
|---|---:|---|
| `audio_path` | Yes | Absolute path inside the training/evaluation environment |
| `text` | Yes | Human reference transcript in Swahili |
| `duration` | Yes | Clip duration in seconds |
| `source` | Yes | Dataset source such as `fleurs`, `openslr`, `commonvoice`, or partner dataset name |
| `speaker_id` | Recommended | Stable speaker or clip identifier |
| `gender` | Optional | Speaker metadata where available |

Audio preparation rules:

- Convert all audio to mono 16 kHz WAV before training when possible.
- Keep clips under 30 seconds for Whisper-style sequence-to-sequence training.
- Remove empty, duplicated, clipped, or heavily noisy files.
- Normalize transcripts to lowercase Swahili text.
- Remove markup, timestamps, and non-speech annotations from transcripts.
- Keep numbers either consistently written as words or consistently normalized before training and evaluation.
- Preserve source labels so benchmark results can be reported per dataset and domain.

## Preparing a New Dataset

Example conversion script for partner data:

```python
import csv
from pathlib import Path

import librosa
import soundfile as sf


input_rows = [
    {
        "audio": "raw/clip_001.mp3",
        "text": "mkulima anaweza kutumia trekta kwa gharama nafuu",
        "source": "partner_agriculture",
        "speaker_id": "speaker_001",
        "gender": "",
    }
]

output_root = Path("/data/swahili_asr/wavs/partner_agriculture")
output_root.mkdir(parents=True, exist_ok=True)

with open("/data/swahili_asr/partner_agriculture_metadata.csv", "w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(
        handle,
        fieldnames=["audio_path", "text", "duration", "source", "speaker_id", "gender"],
        delimiter="|",
    )
    writer.writeheader()

    for index, row in enumerate(input_rows):
        audio, _ = librosa.load(row["audio"], sr=16000, mono=True)
        output_path = output_root / f"partner_agriculture_{index:06d}.wav"
        sf.write(output_path, audio, 16000)
        writer.writerow(
            {
                "audio_path": str(output_path),
                "text": row["text"].strip().lower(),
                "duration": f"{len(audio) / 16000:.3f}",
                "source": row["source"],
                "speaker_id": row["speaker_id"],
                "gender": row["gender"],
            }
        )
```

## Fine-Tuning Strategy

The recommended baseline is to fine-tune from `msingiai/sauti-asr` or from the release checkpoint staged in Modal/CINECA. New training runs should preserve the same inference contract:

- Hugging Face speech sequence-to-sequence model layout.
- 16 kHz mono input.
- Swahili language target.
- Output text compatible with the SDK `/transcribe` response.

Recommended training stack:

- `transformers`
- `datasets`
- `accelerate`
- `torch`
- `librosa`
- `soundfile`
- `jiwer`

Recommended starting hyperparameters for A100/A10G-class GPUs:

| Parameter | Starting value |
|---|---:|
| Batch size per GPU | 8-16 |
| Gradient accumulation | 2 |
| Learning rate | `1e-5` |
| Warmup steps | 500 |
| Max steps | dataset dependent |
| Precision | fp16/bf16 |
| Evaluation cadence | every 500-1,000 steps |
| Selection metric | validation WER |

## Fine-Tuning on CINECA Leonardo

Create a Python environment on scratch:

```bash
cd $CINECA_SCRATCH
mkdir -p voicera_swahili_asr && cd voicera_swahili_asr
python -m venv venv
source venv/bin/activate
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu118
pip install transformers datasets accelerate evaluate librosa soundfile jiwer
```

Submit a SLURM job:

```bash
#!/bin/bash
#SBATCH --job-name=swahili_asr_finetune
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=8
#SBATCH --gres=gpu:4
#SBATCH --time=24:00:00
#SBATCH --partition=boost_usr_prod
#SBATCH --account=<PROJECT_ACCOUNT>

module purge
module load profile/deeplrn
module load python/3.10.8--gcc--11.3.0
module load cuda/11.8

source $CINECA_SCRATCH/voicera_swahili_asr/venv/bin/activate
accelerate launch --multi_gpu --num_processes=4 train_sauti_asr.py \
  --train-manifest /path/to/train_metadata.csv \
  --validation-manifest /path/to/validation_metadata.csv \
  --base-model msingiai/sauti-asr \
  --output-dir checkpoints/sauti-asr-swahili-vNext
```

## Fine-Tuning on Modal

Modal is preferred for quick iteration because the ASR data and staged model already live in workspace volumes. A training app should mount:

```python
modal.Volume.from_name("sauti-asr-data", create_if_missing=False)
modal.Volume.from_name("sauti-inference-models", create_if_missing=False)
modal.Volume.from_name("sauti-asr-checkpoints", create_if_missing=False)
```

Use `/data/swahili_asr/train_metadata.csv` and `/data/swahili_asr/validation_metadata.csv` as the first training/validation manifests, then write checkpoints to `/checkpoints/<run_name>`.

## Evaluation After Fine-Tuning

Every candidate model must be evaluated before it becomes the SDK default.

Required evaluation command for the current benchmark set:

```bash
python -m modal run modal_sauti_asr_benchmark.py \
  --sample-limit 0 \
  --output-dir output/modal_sauti_asr_full
```

Acceptance evidence should include:

- WER and CER on the full held-out test split.
- Source-level WER/CER for FLEURS and OpenSLR.
- Latency and RTF on the target GPU endpoint.
- Link to the Modal run or CINECA job ID.
- Generated JSON/CSV/Markdown evaluation artifacts.

## SDK Integration After Fine-Tuning

To test a candidate model without changing the SDK contract:

```bash
python swahili_stt_server/server.py \
  --model your-org/sauti-asr-swahili-vNext \
  --port 8001
```

The SDK configuration remains:

```json
{
  "name": "Msingi",
  "language": "Swahili",
  "model": "sauti-asr"
}
```

If the candidate becomes the new default, update `swahili_stt_server/server.py`, `docker-compose.voice.yml`, and this documentation with the new model ID and benchmark results.
