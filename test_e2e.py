"""End-to-end merge test for the VoiceKeyboard skeleton (no GUI needed).

Pipeline: test audio file -> Engine (faster-whisper, placeholder V5 model)
-> transcript -> convert_for_target (desktop = SutonnyMJ, browser = Unicode)
-> type_text (simulated on this Linux VM).

Run with the whisper venv (has faster-whisper + legacy-font-converter):
    ~/whisper-venv/bin/python test_e2e.py
Exits 0 when every stage produces the expected output, 1 otherwise.

NOTE: the placeholder model is known-poor (76-79% WER on the 5 sentences,
stops early mid-sentence-3). This test asserts the PIPELINE works
(non-empty transcript flows through conversion into the typer), not that
the transcript is correct. Model quality is judged by the acceptance
eval, not here.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

TEST_AUDIO = Path.home() / "workspace/goals/goal/hidden_files/test-audio-16k.wav"
CT2_MODEL = APP_DIR / "engine" / "ct2-model"

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def main() -> int:
    print("== merge e2e: audio file -> text -> convert -> type ==")
    print(f"  audio: {TEST_AUDIO} (exists: {TEST_AUDIO.exists()})")
    print(f"  model: {CT2_MODEL} (exists: {CT2_MODEL.exists()})")
    check("test audio present", TEST_AUDIO.exists())
    check("ct2 model present", (CT2_MODEL / "model.bin").exists())

    from engine import Engine

    t0 = time.time()
    engine = Engine(model_path=str(CT2_MODEL), device="cpu", compute_type="int8")
    print(f"  engine load: {time.time() - t0:.2f}s")

    t0 = time.time()
    text = engine.transcribe_file(str(TEST_AUDIO))
    dt = time.time() - t0
    print(f"  transcribe_file: {dt:.2f}s")
    print(f"  transcript: {text!r}")
    check("transcript non-empty", bool(text and text.strip()))
    check("transcribe under 60s (CPU)", dt < 60, f"{dt:.1f}s")

    # bytes path: read PROPER PCM frames via the wave module (the file's
    # header is 78 bytes, not 44 — a fixed 44-byte skip feeds 34 junk
    # bytes and shifts the transcript, which is what the first run did).
    import wave

    with wave.open(str(TEST_AUDIO), "rb") as w:
        pcm = w.readframes(w.getnframes())
    text2 = engine.transcribe_bytes(pcm, sample_rate=16000)
    check("transcribe_bytes matches transcribe_file", text2 == text,
          f"{text2!r} vs {text!r}")

    from vk_typing import convert_for_target, to_sutonny, to_unicode

    desk = convert_for_target(text, "desktop")
    brow = convert_for_target(text, "browser")
    print(f"  desktop (SutonnyMJ): {desk!r}")
    print(f"  browser (Unicode):   {brow!r}")
    check("desktop conversion returns str", isinstance(desk, str) and desk)
    check("browser returns Unicode unchanged", brow == text)
    check("desktop differs from Unicode (conversion happened)",
          desk != text, "identity fallback? converter missing?")
    check("to_unicode(to_sutonny) is not empty",
          bool(to_unicode(to_sutonny(text)).strip()))

    from vk_typing import type_text

    type_text(desk)  # simulated on this VM; prints + logs
    check("type_text runs (simulated)", True)

    # config round-trip with the real model path
    from ui.config import Config
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        cfg = Config(Path(td) / "config.json")
        cfg.update({"model_path": str(CT2_MODEL), "engine": "offline",
                    "font_mode": "auto", "language": "bn"})
        cfg.save()
        loaded = Config(Path(td) / "config.json").load()
        check("config round-trips model_path",
              loaded.model_path == str(CT2_MODEL))

    print(f"\n{PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
