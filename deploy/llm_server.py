#!/usr/bin/env python3
"""
VoicERA LLM Deployment Helper

Wraps common LLM serving backends behind a unified CLI.
All backends serve OpenAI-compatible /v1/chat/completions.

Backends:
  ollama   - Ollama (default, easiest)
  vllm     - vLLM (best throughput)
  llamacpp - llama.cpp server (best for GGUF on CPU)

Usage:
  python llm_server.py --backend ollama   --model swahili-gemma-1b --port 8080
  python llm_server.py --backend vllm     --model CraneAILabs/swahili-gemma-1b --port 8080
  python llm_server.py --backend llamacpp --model ./models/gemma-1b.gguf --port 8080
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time


def parse_args():
    parser = argparse.ArgumentParser(
        description="VoicERA LLM Deployment Helper",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python llm_server.py --backend ollama --model swahili-gemma-1b\n"
            "  python llm_server.py --backend vllm --model CraneAILabs/swahili-gemma-1b --port 8080\n"
            "  python llm_server.py --backend llamacpp --model ./models/gemma.gguf --port 8080\n"
        ),
    )
    parser.add_argument(
        "--backend",
        required=True,
        choices=["ollama", "vllm", "llamacpp"],
        help="LLM serving backend",
    )
    parser.add_argument("--model", required=True, help="Model name/path (HF ID, GGUF path, or Ollama model name)")
    parser.add_argument("--port", type=int, default=8080, help="Port to serve on (default: 8080)")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind (default: 0.0.0.0)")
    parser.add_argument("--gpu-memory-utilization", type=float, default=0.9, help="vLLM GPU memory fraction (default: 0.9)")
    parser.add_argument("--n-ctx", type=int, default=4096, help="llama.cpp context size (default: 4096)")
    parser.add_argument("--extra-args", nargs=argparse.REMAINDER, default=[], help="Extra arguments passed to the backend")
    return parser.parse_args()


def check_binary(name: str, install_hint: str):
    if shutil.which(name) is None:
        print(f"Error: '{name}' not found on PATH.", file=sys.stderr)
        print(f"Install: {install_hint}", file=sys.stderr)
        sys.exit(1)


def run_ollama(args):
    check_binary("ollama", "curl -fsSL https://ollama.com/install.sh | sh")

    # Pull model if not already available
    print(f"Pulling model '{args.model}' (skipped if already present) ...")
    pull = subprocess.run(["ollama", "pull", args.model], capture_output=False)
    if pull.returncode != 0:
        print(f"Warning: 'ollama pull {args.model}' returned non-zero. Model may not exist.", file=sys.stderr)

    # Set port via env var
    env = os.environ.copy()
    env["OLLAMA_HOST"] = f"{args.host}:{args.port}"

    print(f"Starting Ollama on {args.host}:{args.port} ...")
    print(f"OpenAI endpoint: http://{args.host}:{args.port}/v1/chat/completions")

    proc = subprocess.Popen(["ollama", "serve"], env=env)
    _wait_for_exit(proc)


def run_vllm(args):
    check_binary("vllm", "pip install vllm")

    cmd = [
        "vllm", "serve", args.model,
        "--host", args.host,
        "--port", str(args.port),
        "--gpu-memory-utilization", str(args.gpu_memory_utilization),
    ] + args.extra_args

    print(f"Starting vLLM: {' '.join(cmd)}")
    print(f"OpenAI endpoint: http://{args.host}:{args.port}/v1/chat/completions")

    proc = subprocess.Popen(cmd)
    _wait_for_exit(proc)


def run_llamacpp(args):
    # Try common binary names
    binary = None
    for name in ["llama-server", "llama-cpp-server", "server"]:
        if shutil.which(name):
            binary = name
            break

    if binary is None:
        print("Error: llama.cpp server binary not found on PATH.", file=sys.stderr)
        print("Build from: https://github.com/ggerganov/llama.cpp", file=sys.stderr)
        sys.exit(1)

    cmd = [
        binary,
        "-m", args.model,
        "--host", args.host,
        "--port", str(args.port),
        "-c", str(args.n_ctx),
    ] + args.extra_args

    print(f"Starting llama.cpp: {' '.join(cmd)}")
    print(f"OpenAI endpoint: http://{args.host}:{args.port}/v1/chat/completions")

    proc = subprocess.Popen(cmd)
    _wait_for_exit(proc)


def _wait_for_exit(proc: subprocess.Popen):
    """Wait for the subprocess, forwarding SIGINT/SIGTERM."""
    def _handler(signum, frame):
        proc.send_signal(signum)

    signal.signal(signal.SIGINT, _handler)
    signal.signal(signal.SIGTERM, _handler)

    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        proc.wait(timeout=10)

    sys.exit(proc.returncode or 0)


BACKENDS = {
    "ollama": run_ollama,
    "vllm": run_vllm,
    "llamacpp": run_llamacpp,
}


if __name__ == "__main__":
    args = parse_args()
    BACKENDS[args.backend](args)
