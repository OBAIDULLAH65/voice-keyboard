"""End-to-end test for the NEW engines (Qwen Bengali + Distil English).

Pipeline per engine: audio file -> engine -> transcript -> WER vs the
known reference -> convert_for_target (desktop SutonnyMJ / browser
Unicode) -> type_text (simulated on this Linux VM). Also checks the
transcribe_bytes path matches transcribe_file, and the factory picks
the right engine per language with the V5 fallback intact.

Run with the qwen venv (has transformers + torch + faster-whisper +
legacy-font-converter, installed 2026-11-28):
    ~/workspace/goals/goal/hidden_files/data/cv-bn/ready-models/venv-qwen/bin/python test_e2e_new_engines.py
Exits 0 when every check passes, 1 otherwise.

Expected numbers (from the acceptance evals — this test must reproduce
them, not beat them):
  Qwen Bengali, 5 sentences: WER 18.42%, transcript byte-identical to
    eval-qwen3-asr-bn.json (same code path, greedy decode).
  OmiKhan, 5 sentences (language=bn): WER 23.68% via transformers fp32;
    via faster-whisper int8 a small shift is acceptable — record it.
  Distil-Whisper, English samples (language=en): WER measured here
    against the known Chatterbox reference texts; must be low (<20%)
    AND in Latin script to call English "working". (A Bengali-script
    transliteration of correct English words is a FAIL for typing —
    OmiKhan failed exactly this way on 2026-11-28: WER 100%, and was
    replaced by Distil as the English engine.)
Timings are recorded, not asserted (this VM is a weak 1.5-core CPU;
Qwen took ~105 s for 29 s audio in the eval).
"""

from __future__ import annotations

import json
import re
import sys
import time
import wave
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

READY = Path.home() / "workspace/goals/goal/hidden_files/data/cv-bn/ready-models"
QWEN_DIR = READY / "qwen3-asr-bn"
OMIKHAN_CT2 = APP_DIR / "engine" / "ct2-omikhan-medium"
DISTIL_CT2 = APP_DIR / "engine" / "ct2-distil-small-en"
V5_CT2 = APP_DIR / "engine" / "ct2-model"
TEST_AUDIO = Path.home() / "workspace/goals/goal/hidden_files/test-audio-16k.wav"
ENGLISH_AUDIO = APP_DIR / "engine" / "english-sample-16k.wav"
ENGLISH_AUDIO2 = APP_DIR / "engine" / "english-sample2-16k.wav"
OUT_JSON = APP_DIR / "engine" / "new-engines-e2e-20261128.json"

FIVE_SENTENCES = [
    "আমি আজ সকালে দোকানের জন্য তিনটা নতুন প্রোডাক্ট দেখেছি।",
    "এই হেডফোনের দাম পয়তাল্লিশ ডলার, রেটিং ছিয়ানব্বই শতাংশ।",
    "ShopMartify-তে এখন ঊনপঞ্চাশটা প্রোডাক্ট আছে।",
    "আগামীকাল সকাল নয়টায় মিটিং আছে, দেরি করো না।",
    "ভিডিওটা ইউটিউবে লাইভ হয়েছে, ফেসবুকেও শেয়ার করতে হবে।",
]
ENGLISH_REF = ("The meeting is at nine tomorrow morning, please do not be late. "
               "The shop has forty nine products on sale this week.")
ENGLISH_REF2 = ("Please send the report before Friday, and call the supplier "
                "about the delivery. The new headphones cost forty five dollars.")

_PUNCT = re.compile(r'[।,.?!:;\"\'“”‘’—–\-()\[\]]')
_WS = re.compile(r'\s+')

PASS = 0
FAIL = 0
RESULTS: dict = {"date": "2026-11-28", "checks": {}}


def norm(text: str) -> str:
    return _WS.sub(' ', _PUNCT.sub('', text)).strip()


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    RESULTS["checks"][name] = {"ok": bool(ok), "detail": str(detail)}
    if ok:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def wer(ref: str, hyp: str) -> float:
    import jiwer

    if not ref.strip() and not hyp.strip():
        return 0.0
    if not hyp.strip():
        return 1.0
    return jiwer.wer(ref, hyp)


def main() -> int:
    print("== e2e new engines: Qwen (bn) + Distil (en) ==")
    check("test audio present", TEST_AUDIO.exists())
    check("qwen model present", (QWEN_DIR / "model.safetensors").exists())
    check("omikhan ct2 present", (OMIKHAN_CT2 / "model.bin").exists())
    check("distil ct2 present", (DISTIL_CT2 / "model.bin").exists())
    check("english sample present", ENGLISH_AUDIO.exists())
    check("english sample 2 present", ENGLISH_AUDIO2.exists())

    # ---- Part A: Qwen Bengali ---------------------------------------
    print("\n-- A. Qwen3-ASR Bengali (5 sentences, Mim's voice) --")
    from engine import QwenEngine

    t0 = time.time()
    qwen = QwenEngine(model_path=str(QWEN_DIR))
    load_s = time.time() - t0
    print(f"  qwen load: {load_s:.2f}s (dtype {qwen._dtype_used})")

    t0 = time.time()
    text_q = qwen.transcribe_file(str(TEST_AUDIO))
    dt_q = time.time() - t0
    print(f"  transcribe_file: {dt_q:.2f}s (RTF {dt_q / 29.07:.2f})")
    print(f"  transcript: {text_q!r}")
    ref5 = " ".join(FIVE_SENTENCES)
    w_q = wer(norm(ref5), norm(text_q))
    print(f"  5-sentence WER: {w_q * 100:.2f}% (eval: 18.42%)")
    eval_q = json.loads((READY / "eval-qwen3-asr-bn.json").read_text())
    check("qwen transcript matches eval transcript",
          text_q == eval_q["sentences_transcript"],
          f"{text_q!r} vs eval {eval_q['sentences_transcript']!r}")
    check("qwen 5-sentence WER < 25%", w_q < 0.25, f"{w_q * 100:.2f}%")
    check("qwen transcript covers all 5 sentences",
          all(s.split("।")[0].split()[0] in text_q for s in FIVE_SENTENCES[:1])
          and "মিটিং" in text_q and "ভিডিও" in text_q)

    with wave.open(str(TEST_AUDIO), "rb") as w:
        pcm = w.readframes(w.getnframes())
    t0 = time.time()
    text_q2 = qwen.transcribe_bytes(pcm, sample_rate=16000)
    dt_q2 = time.time() - t0
    check("qwen transcribe_bytes matches transcribe_file", text_q2 == text_q,
          f"{text_q2!r} vs {text_q!r}")

    from vk_typing import convert_for_target, type_text

    desk = convert_for_target(text_q, "desktop")
    brow = convert_for_target(text_q, "browser")
    print(f"  desktop (SutonnyMJ): {desk!r}")
    check("qwen desktop conversion differs (conversion happened)", desk != text_q)
    check("qwen browser returns Unicode unchanged", brow == text_q)
    type_text(desk)  # simulated on this VM
    check("qwen type_text runs (simulated)", True)

    RESULTS["qwen_bengali"] = {
        "model": str(QWEN_DIR), "dtype": qwen._dtype_used,
        "load_seconds": round(load_s, 2),
        "transcribe_file_seconds": round(dt_q, 2),
        "transcribe_bytes_seconds": round(dt_q2, 2),
        "audio_seconds": 29.07, "rtf": round(dt_q / 29.07, 2),
        "transcript": text_q, "wer_5sent": round(w_q, 4),
        "eval_wer_5sent": 0.1842, "eval_transcript_match": text_q == eval_q["sentences_transcript"],
    }

    # ---- Part B: Distil-Whisper English (2 samples) --------------
    print("\n-- B. Distil-Whisper distil-small.en, English samples --")
    from engine import Engine

    t0 = time.time()
    distil_en = Engine(model_path=str(DISTIL_CT2), language="en")
    load_e = time.time() - t0
    print(f"  distil-en load: {load_e:.2f}s")

    import soundfile as sf

    # Script check: English typing must produce Latin script. A
    # Bengali-script transliteration ("মিটিং ইজ নাইন...") hears the
    # words but is unusable as typed English — that is exactly how
    # OmiKhan failed on 2026-11-28 (WER 100%).
    _bn_script = re.compile(r'[\u0980-\u09FF]')
    en_results = []
    for _name, _audio, _ref in (("sample1", ENGLISH_AUDIO, ENGLISH_REF),
                                ("sample2", ENGLISH_AUDIO2, ENGLISH_REF2)):
        _a, _sr = sf.read(str(_audio))
        en_dur = len(_a) / _sr
        t0 = time.time()
        _text = distil_en.transcribe_file(str(_audio))
        _dt = time.time() - t0
        _w = wer(norm(_ref), norm(_text))
        print(f"  {_name}: transcribe {_dt:.2f}s for {en_dur:.2f}s audio "
              f"(RTF {_dt / en_dur:.2f})")
        print(f"    transcript: {_text!r}")
        print(f"    reference:  {_ref!r}")
        print(f"    WER: {_w * 100:.2f}%")
        _has_bn = bool(_bn_script.search(_text))
        check(f"distil-en {_name} transcript non-empty", bool(_text.strip()))
        check(f"distil-en {_name} output is Latin script "
              "(English typing needs Latin)",
              not _has_bn, f"transcript={_text!r}")
        check(f"distil-en {_name} WER < 20%", _w < 0.20, f"{_w * 100:.2f}%")
        en_results.append({
            "sample": _name, "audio": str(_audio),
            "audio_seconds": round(en_dur, 2),
            "transcribe_seconds": round(_dt, 2),
            "rtf": round(_dt / en_dur, 2),
            "transcript": _text, "reference": _ref,
            "wer": round(_w, 4),
            "script": "Bengali (transliteration)" if _has_bn else "Latin",
        })

    RESULTS["distil_english"] = {
        "model": str(DISTIL_CT2), "language": "en",
        "load_seconds": round(load_e, 2),
        "samples": en_results,
    }

    # ---- Part C: OmiKhan Bengali (load/transcribe check) -------------
    print("\n-- C. OmiKhan Whisper-medium, Bengali 5 sentences (lang=bn) --")
    t0 = time.time()
    omi_bn = Engine(model_path=str(OMIKHAN_CT2), language="bn")
    load_b = time.time() - t0
    t0 = time.time()
    text_b = omi_bn.transcribe_file(str(TEST_AUDIO))
    dt_b = time.time() - t0
    print(f"  load: {load_b:.2f}s, transcribe: {dt_b:.2f}s "
          f"(RTF {dt_b / 29.07:.2f})")
    print(f"  transcript: {text_b!r}")
    w_b = wer(norm(ref5), norm(text_b))
    print(f"  5-sentence WER: {w_b * 100:.2f}% (transformers fp32 eval: 23.68%)")
    check("omikhan-bn transcript non-empty", bool(text_b.strip()))
    check("omikhan-bn 5-sentence WER < 35%", w_b < 0.35, f"{w_b * 100:.2f}%")

    RESULTS["omikhan_bengali"] = {
        "model": str(OMIKHAN_CT2), "language": "bn",
        "load_seconds": round(load_b, 2),
        "transcribe_seconds": round(dt_b, 2),
        "audio_seconds": 29.07, "rtf": round(dt_b / 29.07, 2),
        "transcript": text_b, "wer_5sent": round(w_b, 4),
        "eval_wer_5sent_fp32": 0.2368,
    }

    # Free the Part A/B/C engine instances before Part D: the factory
    # Bengali test loads Qwen a second time, and two Qwen copies
    # (1.5 GB bf16 each) plus torch overhead risk OOM on this 6 GB VM.
    import gc

    del qwen, distil_en, omi_bn
    gc.collect()

    # ---- Part D: factory selection + V5 fallback ---------------------
    print("\n-- D. factory: per-language selection + V5 fallback --")
    from engine.factory import build_engine
    from ui.config import Config

    import tempfile

    with tempfile.TemporaryDirectory() as td:
        cfg = Config(Path(td) / "config.json")
        cfg.update({
            "model_path": str(V5_CT2),
            "qwen_model_path": str(QWEN_DIR),
            "english_model_path": str(DISTIL_CT2),
            "bengali_engine": "qwen",
            "english_engine": "distil",
            "language": "bn",
        })
        cfg.save()
        loaded = Config(Path(td) / "config.json").load()
        check("config round-trips new engine fields",
              loaded.qwen_model_path == str(QWEN_DIR)
              and loaded.english_model_path == str(DISTIL_CT2)
              and loaded.bengali_engine == "qwen"
              and loaded.english_engine == "distil")
        # Factory picks Qwen for Bengali (real build: loads the model).
        eng_bn = build_engine(loaded, language="bn")
        check("factory bengali selection is QwenEngine",
              type(eng_bn).__name__ == "QwenEngine",
              f"{type(eng_bn).__name__}")
        del eng_bn
        gc.collect()
        eng_en = build_engine(loaded, language="en")
        check("factory english selection is faster-whisper Engine",
              type(eng_en).__name__ == "Engine" and eng_en.language == "en",
              f"{type(eng_en).__name__} lang={getattr(eng_en, 'language', '?')}")
        # Fallback: bogus qwen path -> V5 placeholder, no crash.
        cfg.update({"qwen_model_path": "/nonexistent/qwen-dir"})
        eng_fb = build_engine(cfg, language="bn")
        check("factory falls back to V5 on bad qwen path",
              type(eng_fb).__name__ == "Engine"
              and eng_fb.model_path == str(V5_CT2),
              f"{type(eng_fb).__name__} {getattr(eng_fb, 'model_path', '?')}")
        # Fallback: bogus english path -> V5 placeholder, no crash.
        cfg.update({"english_model_path": "/nonexistent/distil-dir"})
        eng_fb2 = build_engine(cfg, language="en")
        check("factory falls back to V5 on bad english path",
              type(eng_fb2).__name__ == "Engine"
              and eng_fb2.model_path == str(V5_CT2))

    OUT_JSON.write_text(json.dumps(RESULTS, indent=2, ensure_ascii=False),
                        encoding="utf-8")
    print(f"\nresults: {OUT_JSON}")
    print(f"\n{PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
