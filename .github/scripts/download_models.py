"""Download the speech models for the Windows .exe build (CI only).

Used by .github/workflows/build-windows.yml. The models are data, not
code: they are NEVER committed to git (see .gitignore). They come from
public Hugging Face repos, no token needed:

  Qwen3-ASR Bengali  SayedShaun/Qwen3-ASR-0.6B-Bengali   -> models/qwen3-asr-bn
  Distil-Whisper CT2  Systran/faster-distil-whisper-small.en -> models/distil-small-en
  Silero VAD onnx     onnx-community/silero-vad          -> capture/models/silero_vad.onnx

Deliberately NOT downloaded here:
  V5 fallback CT2 (local-only model, no public host) — the app logs the
  fallback as unavailable and still runs on Qwen + Distil.
  NLLB-200 translate model (CC-BY-NC, personal use only; the translate
  module says "Do not bundle this model in any release") — translate
  mode stays off unless the user supplies the model later.
"""
from __future__ import annotations

import sys
from pathlib import Path

from huggingface_hub import hf_hub_download, snapshot_download

APP_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = APP_ROOT / "models"


def main() -> int:
    MODELS_DIR.mkdir(exist_ok=True)

    print("Downloading Qwen3-ASR Bengali (~1.5 GB) ...", flush=True)
    snapshot_download(
        "SayedShaun/Qwen3-ASR-0.6B-Bengali",
        local_dir=str(MODELS_DIR / "qwen3-asr-bn"),
    )
    print("Downloading Distil-Whisper CT2 (~332 MB) ...", flush=True)
    snapshot_download(
        "Systran/faster-distil-whisper-small.en",
        local_dir=str(MODELS_DIR / "distil-small-en"),
    )
    print("Downloading Silero VAD onnx (~2.2 MB) ...", flush=True)
    vad_dir = APP_ROOT / "capture" / "models"
    vad_dir.mkdir(parents=True, exist_ok=True)
    # The repo has no silero_vad.onnx at its root; the model lives at
    # onnx/model.onnx (verified: sha256 a4a068cd... matches the local
    # capture/models/silero_vad.onnx). hf_hub_download keeps the repo
    # layout, so rename it to where the app looks for it.
    vad_file = Path(
        hf_hub_download(
            "onnx-community/silero-vad",
            "onnx/model.onnx",
            local_dir=str(vad_dir),
        )
    )
    vad_file.replace(vad_dir / "silero_vad.onnx")

    # Fail loudly if a download came back empty — a build without the
    # models would ship an app that cannot transcribe.
    for rel, marker in (
        ("models/qwen3-asr-bn/model.safetensors", "Qwen"),
        ("models/distil-small-en/model.bin", "Distil"),
        ("capture/models/silero_vad.onnx", "Silero VAD"),
    ):
        p = APP_ROOT / rel
        if not p.is_file() or p.stat().st_size == 0:
            print(f"ERROR: {marker} model missing after download: {p}", file=sys.stderr)
            return 1
        print(f"OK {marker}: {p} ({p.stat().st_size / 1e6:.1f} MB)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
