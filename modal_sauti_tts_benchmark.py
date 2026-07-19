import csv
import io
import json
import random
import re
import time
from pathlib import Path
from statistics import mean

import modal


app = modal.App("sauti-tts-v2-deliverable2-benchmark")

data_volume = modal.Volume.from_name("sauti-asr-data", create_if_missing=False)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git", "libsndfile1")
    .pip_install(
        "chatterbox-tts==0.1.2",
        "ffmpeg-python",
        "huggingface-hub>=0.24,<1",
        "librosa==0.11.0",
        "num2words",
        "numpy>=1.26,<3",
        "omegaconf",
        "pandas",
        "peft==0.17.1",
        "pyloudnorm",
        "safetensors",
        "silero-vad==6.2.0",
        "soundfile==0.13.1",
        "torch==2.6.0",
        "torchaudio==2.6.0",
        "torchvision==0.21.0",
        "tqdm",
        "transformers>=4.41,<5",
    )
    .run_commands(
        "git clone --depth 1 https://github.com/gokhaneraslan/chatterbox-finetuning.git /opt/chatterbox-finetuning",
        "cd /opt/chatterbox-finetuning && python setup.py",
    )
)


MODEL_ID = "msingiai/sauti_tts_v2"
TOOLKIT_DIR = "/opt/chatterbox-finetuning"
BASE_MODEL_DIR = "/opt/chatterbox-finetuning/pretrained_models"
REFERENCE_AUDIO = "/data/swahili_asr/wavs/fleurs/fleurs_test_1.wav"


def _load_engine():
    import sys

    import torch
    from huggingface_hub import snapshot_download
    from peft import PeftModel

    if TOOLKIT_DIR not in sys.path:
        sys.path.insert(0, TOOLKIT_DIR)

    from src.chatterbox_.models.t3.t3 import T3
    from src.chatterbox_.tts import ChatterboxTTS
    from src.config import TrainConfig
    from src.model import resize_and_load_t3_weights

    cfg = TrainConfig()
    if cfg.is_turbo:
        raise RuntimeError("sauti_tts_v2 must run with Chatterbox standard mode, not turbo mode")

    adapter_root = Path(
        snapshot_download(
            repo_id=MODEL_ID,
            allow_patterns=["new_lang_adapter/*"],
        )
    )
    adapter_dir = adapter_root / "new_lang_adapter"
    device = "cuda" if torch.cuda.is_available() else "cpu"

    temp_engine = ChatterboxTTS.from_local(BASE_MODEL_DIR, device="cpu")
    pretrained_state = temp_engine.t3.state_dict()
    t3_config = temp_engine.t3.hp
    t3_config.text_tokens_dict_size = cfg.new_vocab_size
    if hasattr(t3_config, "use_cache"):
        t3_config.use_cache = False

    new_t3 = T3(hp=t3_config)
    new_t3 = resize_and_load_t3_weights(new_t3, pretrained_state)

    del temp_engine
    del pretrained_state

    engine = ChatterboxTTS.from_local(BASE_MODEL_DIR, device="cpu")
    engine.t3 = new_t3
    engine.t3 = PeftModel.from_pretrained(engine.t3, str(adapter_dir), is_trainable=False)
    engine.t3.to(device).eval()
    engine.s3gen.to(device).eval()
    engine.ve.to(device).eval()
    engine.device = device
    return engine, device


def _set_seed(seed: int = 42):
    import numpy as np
    import torch

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _synthesize(engine, text: str):
    import numpy as np

    from src.utils import trim_silence_with_vad

    chunks = []
    pause = np.zeros(int(engine.sr * 0.2), dtype=np.float32)
    for sentence in [s for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s.strip()]:
        wav_tensor = engine.generate(
            text=sentence,
            audio_prompt_path=REFERENCE_AUDIO,
            temperature=0.8,
            repetition_penalty=1.2,
        )
        if isinstance(wav_tensor, tuple):
            wav_tensor = wav_tensor[0]
        wav_np = wav_tensor.squeeze().detach().cpu().numpy()
        wav_np = trim_silence_with_vad(wav_np, engine.sr)
        if len(wav_np):
            chunks.append(wav_np.astype(np.float32))
            chunks.append(pause)
    if not chunks:
        raise RuntimeError("No audio generated")
    return np.concatenate(chunks)


@app.function(image=image, gpu="A10G", timeout=60 * 60 * 2, volumes={"/data": data_volume})
def run_benchmark(prompt_rows: list[dict], sample_limit: int = 0):
    import numpy as np
    import soundfile as sf

    rows = prompt_rows[: sample_limit or None]
    if not rows:
        raise ValueError("No prompts supplied")

    engine, device = _load_engine()
    _set_seed()
    samples = []
    started_at = time.time()

    for index, row in enumerate(rows, 1):
        t0 = time.perf_counter()
        waveform = _synthesize(engine, row["text"])
        latency_s = time.perf_counter() - t0
        audio_duration_s = len(waveform) / float(engine.sr)

        audio_int16 = (np.clip(waveform, -1.0, 1.0) * 32767).astype(np.int16)
        wav_buffer = io.BytesIO()
        sf.write(wav_buffer, audio_int16, engine.sr, format="WAV", subtype="PCM_16")

        samples.append(
            {
                "index": index,
                "id": row.get("id") or f"sample_{index:03d}",
                "dialect": row.get("dialect", ""),
                "use_case": row.get("use_case", ""),
                "text": row["text"],
                "sample_rate": engine.sr,
                "latency_s": latency_s,
                "audio_duration_s": audio_duration_s,
                "rtf": latency_s / audio_duration_s if audio_duration_s else None,
                "wav_bytes": wav_buffer.getvalue(),
            }
        )
        print(f"Synthesized {index}/{len(rows)}: {samples[-1]['id']}")

    summary = {
        "model": MODEL_ID,
        "base_model": "ResembleAI/chatterbox",
        "reference_audio": REFERENCE_AUDIO,
        "device": device,
        "samples": len(samples),
        "wall_time_s": time.time() - started_at,
        "mean_latency_s": mean(sample["latency_s"] for sample in samples),
        "mean_audio_duration_s": mean(sample["audio_duration_s"] for sample in samples),
        "mean_rtf": mean(sample["rtf"] for sample in samples if sample["rtf"] is not None),
    }
    return {"summary": summary, "samples": samples}


def _load_prompts(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _write_outputs(report: dict, output_dir: str) -> None:
    output = Path(output_dir)
    wav_dir = output / "wav"
    wav_dir.mkdir(parents=True, exist_ok=True)

    serializable_samples = []
    for sample in report["samples"]:
        wav_path = wav_dir / f"{sample['id']}.wav"
        wav_path.write_bytes(sample.pop("wav_bytes"))
        sample["wav_path"] = str(wav_path)
        serializable_samples.append(sample)

    report_for_json = {"summary": report["summary"], "samples": serializable_samples}
    (output / "sauti_tts_modal_benchmark.json").write_text(
        json.dumps(report_for_json, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    summary = report["summary"]
    lines = [
        "# Sauti TTS V2 Modal Benchmark",
        "",
        f"- Model: `{summary['model']}`",
        f"- Base model: `{summary['base_model']}`",
        f"- Reference audio: `{summary['reference_audio']}`",
        f"- Device: `{summary['device']}`",
        f"- Samples: {summary['samples']}",
        f"- Mean latency: {summary['mean_latency_s']:.3f}s",
        f"- Mean audio duration: {summary['mean_audio_duration_s']:.3f}s",
        f"- Mean RTF: {summary['mean_rtf']:.3f}",
        "",
        "| ID | Dialect | Use case | Latency | Audio duration | RTF | WAV |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for sample in serializable_samples:
        lines.append(
            f"| {sample['id']} | {sample['dialect']} | {sample['use_case']} | "
            f"{sample['latency_s']:.3f}s | {sample['audio_duration_s']:.3f}s | "
            f"{sample['rtf']:.3f} | `{sample['wav_path']}` |"
        )
    (output / "sauti_tts_modal_benchmark.md").write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )

    with (output / "sauti_tts_modal_benchmark_details.csv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        fieldnames = [
            "index",
            "id",
            "dialect",
            "use_case",
            "sample_rate",
            "latency_s",
            "audio_duration_s",
            "rtf",
            "wav_path",
            "text",
        ]
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for sample in serializable_samples:
            writer.writerow({field: sample.get(field, "") for field in fieldnames})


@app.local_entrypoint()
def main(
    sample_limit: int = 0,
    prompts: str = "swahili_tts_server/benchmark_prompts.csv",
    output_dir: str = "output/modal_sauti_tts_benchmark",
):
    prompt_rows = _load_prompts(Path(prompts))
    report = run_benchmark.remote(prompt_rows=prompt_rows, sample_limit=sample_limit)
    _write_outputs(report, output_dir)
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
