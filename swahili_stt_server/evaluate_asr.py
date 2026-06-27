#!/usr/bin/env python3
"""Evaluate a Swahili ASR endpoint against a manifest of labelled audio."""

import argparse
import base64
import csv
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from statistics import mean
from typing import Any


DEFAULT_ENDPOINT = "http://localhost:8001/transcribe"


def endpoint_from_base(url: str) -> str:
    url = url.rstrip("/")
    return url if url.endswith("/transcribe") else f"{url}/transcribe"


def load_manifest(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".jsonl":
        rows = []
        with path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, 1):
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                row["_line"] = line_no
                rows.append(row)
        return rows

    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    raise ValueError("Manifest must be .jsonl or .csv")


def load_audio_int16(audio_path: Path) -> tuple[bytes, float]:
    import librosa
    import numpy as np

    audio, sample_rate = librosa.load(str(audio_path), sr=None, mono=True)
    if sample_rate != 16000:
        audio = librosa.resample(audio, orig_sr=sample_rate, target_sr=16000)

    audio = np.clip(audio, -1.0, 1.0)
    audio_int16 = (audio * 32767.0).astype(np.int16)
    duration_s = len(audio_int16) / 16000
    return audio_int16.tobytes(), duration_s


def transcribe(endpoint: str, audio_bytes: bytes, language_id: str) -> str:
    payload = json.dumps(
        {
            "audio_b64": base64.b64encode(audio_bytes).decode("utf-8"),
            "language_id": language_id,
        }
    ).encode("utf-8")

    request = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
        return (result.get("text") or "").strip()


def normalise_text(text: str) -> str:
    import jiwer

    transforms = jiwer.Compose(
        [
            jiwer.ToLowerCase(),
            jiwer.RemoveMultipleSpaces(),
            jiwer.Strip(),
        ]
    )
    return transforms(text)


def evaluate(manifest: Path, endpoint: str, language_id: str) -> dict[str, Any]:
    import jiwer

    rows = load_manifest(manifest)
    if not rows:
        raise ValueError("Manifest is empty")

    results = []
    for index, row in enumerate(rows, 1):
        audio_field = row.get("audio") or row.get("audio_path") or row.get("path")
        reference = row.get("text") or row.get("reference") or row.get("transcript")
        if not audio_field or not reference:
            raise ValueError(
                f"Manifest row {row.get('_line', index)} must include audio/audio_path/path and text/reference/transcript"
            )

        audio_path = Path(audio_field)
        if not audio_path.is_absolute():
            audio_path = manifest.parent / audio_path

        audio_bytes, duration_s = load_audio_int16(audio_path)
        started = time.perf_counter()
        try:
            prediction = transcribe(endpoint, audio_bytes, language_id)
            error = None
        except (urllib.error.URLError, TimeoutError) as exc:
            prediction = ""
            error = str(exc)
        latency_s = time.perf_counter() - started

        ref_norm = normalise_text(reference)
        pred_norm = normalise_text(prediction)
        results.append(
            {
                "audio": str(audio_path),
                "dialect": row.get("dialect", ""),
                "use_case": row.get("use_case", ""),
                "reference": reference,
                "prediction": prediction,
                "wer": jiwer.wer(ref_norm, pred_norm),
                "cer": jiwer.cer(ref_norm, pred_norm),
                "duration_s": duration_s,
                "latency_s": latency_s,
                "rtf": latency_s / duration_s if duration_s else None,
                "error": error,
            }
        )

    aggregate = {
        "samples": len(results),
        "wer": mean(item["wer"] for item in results),
        "cer": mean(item["cer"] for item in results),
        "latency_s": mean(item["latency_s"] for item in results),
        "rtf": mean(item["rtf"] for item in results if item["rtf"] is not None),
    }
    return {"endpoint": endpoint, "language_id": language_id, "aggregate": aggregate, "samples": results}


def write_markdown(report: dict[str, Any], output: Path) -> None:
    aggregate = report["aggregate"]
    lines = [
        "# Swahili ASR Evaluation Results",
        "",
        f"- Endpoint: `{report['endpoint']}`",
        f"- Language: `{report['language_id']}`",
        f"- Samples: {aggregate['samples']}",
        f"- Mean WER: {aggregate['wer']:.4f}",
        f"- Mean CER: {aggregate['cer']:.4f}",
        f"- Mean latency: {aggregate['latency_s']:.3f}s",
        f"- Mean RTF: {aggregate['rtf']:.3f}",
        "",
        "| Audio | Dialect | Use case | WER | CER | Latency | RTF |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for sample in report["samples"]:
        lines.append(
            "| {audio} | {dialect} | {use_case} | {wer:.4f} | {cer:.4f} | {latency_s:.3f}s | {rtf:.3f} |".format(
                **sample
            )
        )
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the Swahili ASR REST plugin.")
    parser.add_argument("manifest", type=Path, help="CSV or JSONL with audio and reference text columns")
    parser.add_argument(
        "--endpoint",
        default=DEFAULT_ENDPOINT,
        help="ASR endpoint base URL or /transcribe URL",
    )
    parser.add_argument("--language-id", default="sw")
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--md-output", type=Path)
    args = parser.parse_args()

    endpoint = endpoint_from_base(args.endpoint)
    report = evaluate(args.manifest, endpoint, args.language_id)

    print(json.dumps(report["aggregate"], indent=2))
    if args.json_output:
        args.json_output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if args.md_output:
        write_markdown(report, args.md_output)


if __name__ == "__main__":
    main()
