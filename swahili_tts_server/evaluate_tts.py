#!/usr/bin/env python3
"""Evaluate the Swahili TTS REST plugin for latency and generated audio artifacts."""

import argparse
import base64
import csv
import json
import time
from pathlib import Path
from statistics import mean
from typing import Any

import numpy as np
import requests
import soundfile as sf


DEFAULT_ENDPOINT = "http://localhost:8002/tts/stream"


def endpoint_from_base(url: str) -> str:
    url = url.rstrip("/")
    return url if url.endswith("/tts/stream") else f"{url}/tts/stream"


def load_prompts(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def synthesize(
    endpoint: str,
    text: str,
    play_steps_in_s: float,
    audio_prompt_path: str | None,
) -> dict[str, Any]:
    payload = {
        "text": text,
        "speaker": "default",
        "description": "A clear, natural Swahili voice.",
        "play_steps_in_s": play_steps_in_s,
    }
    if audio_prompt_path:
        payload["audio_prompt_path"] = audio_prompt_path

    started = time.perf_counter()
    first_chunk_s = None
    audio_chunks: list[bytes] = []
    sample_rate = None

    with requests.post(
        endpoint,
        json=payload,
        headers={"Accept": "application/x-ndjson"},
        stream=True,
        timeout=120,
    ) as response:
        response.raise_for_status()
        for raw_line in response.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            data = json.loads(raw_line)
            if data.get("done"):
                break
            if "audio" not in data:
                continue
            if first_chunk_s is None:
                first_chunk_s = time.perf_counter() - started
            sample_rate = int(data["sample_rate"])
            audio_chunks.append(base64.b64decode(data["audio"]))

    total_latency_s = time.perf_counter() - started
    audio_bytes = b"".join(audio_chunks)
    if not audio_bytes:
        raise RuntimeError("TTS endpoint returned no audio")

    audio = np.frombuffer(audio_bytes, dtype=np.int16)
    audio_duration_s = len(audio) / float(sample_rate)
    return {
        "audio": audio,
        "sample_rate": sample_rate,
        "chunks": len(audio_chunks),
        "first_chunk_latency_s": first_chunk_s,
        "total_latency_s": total_latency_s,
        "audio_duration_s": audio_duration_s,
        "rtf": total_latency_s / audio_duration_s if audio_duration_s else None,
    }


def evaluate(
    prompts: Path,
    endpoint: str,
    output_dir: Path,
    play_steps_in_s: float,
    audio_prompt_path: str | None,
) -> dict[str, Any]:
    rows = load_prompts(prompts)
    if not rows:
        raise ValueError("Prompt file is empty")

    wav_dir = output_dir / "wav"
    wav_dir.mkdir(parents=True, exist_ok=True)

    samples = []
    for row in rows:
        result = synthesize(endpoint, row["text"], play_steps_in_s, audio_prompt_path)
        sample_id = row.get("id") or f"sample_{len(samples) + 1:03d}"
        wav_path = wav_dir / f"{sample_id}.wav"
        sf.write(wav_path, result["audio"], result["sample_rate"])

        samples.append(
            {
                "id": sample_id,
                "dialect": row.get("dialect", ""),
                "use_case": row.get("use_case", ""),
                "text": row["text"],
                "wav_path": str(wav_path),
                "sample_rate": result["sample_rate"],
                "chunks": result["chunks"],
                "first_chunk_latency_s": result["first_chunk_latency_s"],
                "total_latency_s": result["total_latency_s"],
                "audio_duration_s": result["audio_duration_s"],
                "rtf": result["rtf"],
            }
        )

    aggregate = {
        "samples": len(samples),
        "mean_first_chunk_latency_s": mean(s["first_chunk_latency_s"] for s in samples),
        "mean_total_latency_s": mean(s["total_latency_s"] for s in samples),
        "mean_audio_duration_s": mean(s["audio_duration_s"] for s in samples),
        "mean_rtf": mean(s["rtf"] for s in samples),
    }
    return {
        "endpoint": endpoint,
        "model": "msingiai/sauti_tts_v2",
        "audio_prompt_path": audio_prompt_path,
        "play_steps_in_s": play_steps_in_s,
        "aggregate": aggregate,
        "samples": samples,
    }


def write_outputs(report: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "swahili_tts_eval.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    aggregate = report["aggregate"]
    lines = [
        "# Swahili TTS Evaluation Results",
        "",
        f"- Endpoint: `{report['endpoint']}`",
        f"- Model: `{report['model']}`",
        f"- Audio prompt path: `{report.get('audio_prompt_path') or 'server default'}`",
        f"- Samples: {aggregate['samples']}",
        f"- Mean first chunk latency: {aggregate['mean_first_chunk_latency_s']:.3f}s",
        f"- Mean total latency: {aggregate['mean_total_latency_s']:.3f}s",
        f"- Mean audio duration: {aggregate['mean_audio_duration_s']:.3f}s",
        f"- Mean RTF: {aggregate['mean_rtf']:.3f}",
        "",
        "| ID | Dialect | Use case | First chunk | Total latency | Audio duration | RTF | WAV |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ]
    for sample in report["samples"]:
        lines.append(
            f"| {sample['id']} | {sample['dialect']} | {sample['use_case']} | "
            f"{sample['first_chunk_latency_s']:.3f}s | {sample['total_latency_s']:.3f}s | "
            f"{sample['audio_duration_s']:.3f}s | {sample['rtf']:.3f} | `{sample['wav_path']}` |"
        )
    (output_dir / "swahili_tts_eval.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the Swahili TTS REST plugin.")
    parser.add_argument(
        "--prompts",
        type=Path,
        default=Path(__file__).with_name("benchmark_prompts.csv"),
    )
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--output-dir", type=Path, default=Path("output/swahili_tts_eval"))
    parser.add_argument("--play-steps-in-s", type=float, default=0.5)
    parser.add_argument("--audio-prompt-path", default=None)
    args = parser.parse_args()

    endpoint = endpoint_from_base(args.endpoint)
    report = evaluate(
        args.prompts,
        endpoint,
        args.output_dir,
        args.play_steps_in_s,
        args.audio_prompt_path,
    )
    write_outputs(report, args.output_dir)
    print(json.dumps(report["aggregate"], indent=2))


if __name__ == "__main__":
    main()
