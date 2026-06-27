import csv
import json
import time
from pathlib import Path
from statistics import mean

import modal


app = modal.App("sauti-asr-deliverable1-benchmark")

data_volume = modal.Volume.from_name("sauti-asr-data", create_if_missing=False)
model_volume = modal.Volume.from_name("sauti-inference-models", create_if_missing=False)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "libsndfile1")
    .pip_install(
        "accelerate>=0.31,<1",
        "jiwer>=3.0,<4",
        "librosa>=0.10,<1",
        "numpy>=1.26,<3",
        "safetensors>=0.4,<1",
        "soundfile>=0.12,<1",
        "torch>=2.3",
        "transformers>=4.41,<5",
    )
)


def _load_pipe():
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

    model_path = "/models/asr/msingiai-sauti-asr"
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    torch_dtype = torch.float16 if torch.cuda.is_available() else torch.float32

    model = AutoModelForSpeechSeq2Seq.from_pretrained(
        model_path,
        torch_dtype=torch_dtype,
        low_cpu_mem_usage=True,
        use_safetensors=True,
        local_files_only=True,
    )
    model.to(device)
    processor = AutoProcessor.from_pretrained(model_path, local_files_only=True)

    return pipeline(
        "automatic-speech-recognition",
        model=model,
        tokenizer=processor.tokenizer,
        feature_extractor=processor.feature_extractor,
        torch_dtype=torch_dtype,
        device=device,
        chunk_length_s=25,
    ), device


def _load_rows(metadata_csv: str, sample_limit: int | None, sources: set[str] | None):
    rows = []
    with open(metadata_csv, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="|")
        for row in reader:
            if sources and row["source"] not in sources:
                continue
            rows.append(row)
            if sample_limit and len(rows) >= sample_limit:
                break
    return rows


def _normalise(text: str) -> str:
    import jiwer

    transform = jiwer.Compose(
        [
            jiwer.ToLowerCase(),
            jiwer.RemoveMultipleSpaces(),
            jiwer.Strip(),
        ]
    )
    return transform(text or "")


@app.function(
    image=image,
    gpu="A10G",
    timeout=60 * 60 * 4,
    volumes={"/data": data_volume, "/models": model_volume},
)
def run_benchmark(sample_limit: int = 0, sources_csv: str = ""):
    import jiwer
    import librosa

    metadata_csv = "/data/swahili_asr/test_metadata.csv"
    sources = {item.strip() for item in sources_csv.split(",") if item.strip()} or None
    rows = _load_rows(metadata_csv, sample_limit or None, sources)
    if not rows:
        raise ValueError("No benchmark rows selected")

    pipe, device = _load_pipe()
    started_at = time.time()
    samples = []

    for index, row in enumerate(rows, 1):
        audio_path = row["audio_path"]
        reference = row["text"]
        duration_s = float(row["duration"])

        audio_np, sample_rate = librosa.load(audio_path, sr=16000, mono=True)
        t0 = time.perf_counter()
        result = pipe(
            {"raw": audio_np, "sampling_rate": sample_rate},
            chunk_length_s=25,
            return_timestamps=False,
        )
        latency_s = time.perf_counter() - t0
        prediction = (result.get("text") or "").strip()

        ref_norm = _normalise(reference)
        pred_norm = _normalise(prediction)
        samples.append(
            {
                "index": index,
                "audio_path": audio_path,
                "source": row["source"],
                "speaker_id": row.get("speaker_id"),
                "gender": row.get("gender"),
                "reference": reference,
                "prediction": prediction,
                "duration_s": duration_s,
                "latency_s": latency_s,
                "rtf": latency_s / duration_s if duration_s else None,
                "wer": jiwer.wer(ref_norm, pred_norm),
                "cer": jiwer.cer(ref_norm, pred_norm),
            }
        )
        if index % 100 == 0:
            print(f"Processed {index}/{len(rows)} samples")

    refs = [_normalise(sample["reference"]) for sample in samples]
    hyps = [_normalise(sample["prediction"]) for sample in samples]
    process = jiwer.process_words(refs, hyps)
    char_process = jiwer.process_characters(refs, hyps)
    source_summary = {}
    for source in sorted({sample["source"] for sample in samples}):
        source_samples = [sample for sample in samples if sample["source"] == source]
        source_summary[source] = {
            "samples": len(source_samples),
            "audio_hours": sum(sample["duration_s"] for sample in source_samples) / 3600,
            "mean_latency_s": mean(sample["latency_s"] for sample in source_samples),
            "mean_rtf": mean(sample["rtf"] for sample in source_samples if sample["rtf"] is not None),
            "wer": jiwer.wer(
                [_normalise(sample["reference"]) for sample in source_samples],
                [_normalise(sample["prediction"]) for sample in source_samples],
            ),
            "cer": jiwer.cer(
                [_normalise(sample["reference"]) for sample in source_samples],
                [_normalise(sample["prediction"]) for sample in source_samples],
            ),
        }

    summary = {
        "model": "msingiai/sauti-asr",
        "model_path": "/models/asr/msingiai-sauti-asr",
        "metadata_csv": metadata_csv,
        "device": device,
        "sample_limit": sample_limit or None,
        "sources": sorted(sources) if sources else "all",
        "samples": len(samples),
        "audio_hours": sum(sample["duration_s"] for sample in samples) / 3600,
        "wall_time_s": time.time() - started_at,
        "mean_latency_s": mean(sample["latency_s"] for sample in samples),
        "mean_rtf": mean(sample["rtf"] for sample in samples if sample["rtf"] is not None),
        "wer": process.wer,
        "cer": char_process.cer,
        "insertions": process.insertions,
        "deletions": process.deletions,
        "substitutions": process.substitutions,
        "hits": process.hits,
        "source_summary": source_summary,
    }
    return {"summary": summary, "samples": samples}


def _write_outputs(report: dict, output_dir: str) -> None:
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    (output / "sauti_asr_modal_benchmark.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    summary = report["summary"]
    lines = [
        "# Sauti ASR Modal Benchmark",
        "",
        f"- Model: `{summary['model']}`",
        f"- Model path: `{summary['model_path']}`",
        f"- Metadata: `{summary['metadata_csv']}`",
        f"- Device: `{summary['device']}`",
        f"- Samples: {summary['samples']}",
        f"- Audio hours: {summary['audio_hours']:.3f}",
        f"- WER: {summary['wer']:.4f}",
        f"- CER: {summary['cer']:.4f}",
        f"- Mean latency: {summary['mean_latency_s']:.3f}s",
        f"- Mean RTF: {summary['mean_rtf']:.3f}",
        "",
        "## Source Breakdown",
        "",
        "| Source | Samples | Audio hours | WER | CER | Mean latency | Mean RTF |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for source, row in summary["source_summary"].items():
        lines.append(
            f"| {source} | {row['samples']} | {row['audio_hours']:.3f} | "
            f"{row['wer']:.4f} | {row['cer']:.4f} | "
            f"{row['mean_latency_s']:.3f}s | {row['mean_rtf']:.3f} |"
        )
    (output / "sauti_asr_modal_benchmark.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    with (output / "sauti_asr_modal_benchmark_details.csv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        fieldnames = [
            "index",
            "audio_path",
            "source",
            "speaker_id",
            "gender",
            "duration_s",
            "latency_s",
            "rtf",
            "wer",
            "cer",
            "reference",
            "prediction",
        ]
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for sample in report["samples"]:
            writer.writerow({field: sample.get(field, "") for field in fieldnames})


@app.local_entrypoint()
def main(sample_limit: int = 20, sources: str = "", output_dir: str = "output/modal_sauti_asr_benchmark"):
    report = run_benchmark.remote(sample_limit=sample_limit, sources_csv=sources)
    _write_outputs(report, output_dir)
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
