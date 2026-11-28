"""Re-check OmiKhan Whisper-medium on the SAME 40 val clips as the
acceptance eval (first 40 rows of data/cv-bn/val.csv), but via the
faster-whisper CTranslate2 int8 path (beam search) instead of the
transformers fp32 greedy path used in eval-omikhan (23.68% on the
5 sentences, vs 10.53% int8 on the 5 sentences — a big gap, so the
val40 number decides whether OmiKhan is a credible Bengali backup).

Same norm + jiwer WER as final_eval_phase3.py (corpus WER over the
joined normalized refs/hyps). Audio is extracted from the bn_*.tar
archives with ffmpeg, exactly like the eval harness.

Run: ~/workspace/goals/goal/hidden_files/data/cv-bn/ready-models/venv-qwen/bin/python check_omikhan_val40.py
Writes: omikhan-val40-20261128.json next to this script.
"""
import csv
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_DIR))

DATA = Path.home() / "workspace/goals/goal/hidden_files/data/cv-bn"
OMIKHAN_CT2 = APP_DIR / "engine" / "ct2-omikhan-medium"
OUT_JSON = APP_DIR / "engine" / "omikhan-val40-20261128.json"

_PUNCT = re.compile(r'[।,.?!:;\"\'“”‘’—–\-()\[\]]')
_WS = re.compile(r'\s+')


def norm(text):
    return _WS.sub(' ', _PUNCT.sub('', text)).strip()


def main():
    import jiwer

    rows = list(csv.DictReader(open(DATA / 'val.csv', encoding='utf-8')))[:40]
    print(f"val40: {len(rows)} clips, OmiKhan CT2 int8 (language=bn)", flush=True)

    from engine import Engine

    t0 = time.time()
    eng = Engine(model_path=str(OMIKHAN_CT2), language="bn")
    print(f"load: {time.time() - t0:.2f}s", flush=True)

    def tar_for(row):
        return DATA / ('bn_train_0.tar' if 'train' in row['tar_file']
                       else 'bn_dev_0.tar' if 'dev' in row['tar_file']
                       else 'bn_test_0.tar')

    # Extract ALL 40 clips first, one tar pass per archive (opening a
    # 755 MB tar per clip costs ~30-50 s of sequential scan each).
    results, refs, hyps = [], [], []
    with tempfile.TemporaryDirectory() as td:
        wavs = []
        by_tar = {}
        for i, r in enumerate(rows):
            by_tar.setdefault(str(tar_for(r)), []).append((i, r))
        for tar_path, items in by_tar.items():
            with tarfile.open(tar_path) as tf:
                for i, r in items:
                    f = tf.extractfile(r['audio_path'])
                    if f is None:
                        raise FileNotFoundError(r['audio_path'])
                    mp3 = f.read()
                    wav = Path(td) / f"c{i}.wav"
                    p = subprocess.run(
                        ['ffmpeg', '-v', 'error', '-i', 'pipe:0',
                         '-ac', '1', '-ar', '16000', '-y', str(wav)],
                        input=mp3, capture_output=True)
                    if p.returncode != 0:
                        raise RuntimeError(
                            f"ffmpeg failed for {r['audio_path']}: "
                            f"{p.stderr.decode()[:200]}")
                    wavs.append((i, wav))
        print(f"extracted {len(wavs)} clips", flush=True)
        wavs.sort()
        for i, wav in wavs:
            r = rows[i]
            try:
                hyp = eng.transcribe_file(str(wav)).strip()
            except Exception as e:  # noqa: BLE001 - record and continue
                print(f"[{i}] ERROR {r['audio_path']}: {e}", flush=True)
                hyp = ""
            ref = r['sentence'].strip()
            w = jiwer.wer(norm(ref), norm(hyp)) if hyp else 1.0
            results.append({'audio': r['audio_path'], 'ref': ref,
                            'hyp': hyp, 'wer': w})
            refs.append(norm(ref))
            hyps.append(norm(hyp))
            if (i + 1) % 10 == 0:
                print(f"  {i + 1}/40 clips, running WER "
                      f"{jiwer.wer(' '.join(refs), ' '.join(hyps)) * 100:.2f}%",
                      flush=True)

    wer40 = jiwer.wer(' '.join(refs), ' '.join(hyps))
    print(f"VAL40 WER (n=40): {wer40:.4f}  ({wer40 * 100:.2f}%)", flush=True)
    print("baselines: base BanglaASR 10.14% | Phase 2 14.65% | "
          "Phase 3-V5 13.24% | OmiKhan fp32-greedy 5-sent 23.68%", flush=True)
    verdict = ("credible Bengali backup (within ~2 pts of base)"
               if wer40 <= 0.1214 else
               "NOT a credible Bengali backup (worse than base by >2 pts)")
    print(f"verdict: {verdict}", flush=True)

    OUT_JSON.write_text(json.dumps({
        "date": "2026-11-28",
        "model": str(OMIKHAN_CT2),
        "path": "faster-whisper CT2 int8, beam search, language=bn",
        "n_clips": 40,
        "val40_wer": round(wer40, 4),
        "baselines": {"base_banglaasr": 0.1014, "phase2": 0.1465,
                      "phase3_v5": 0.1324},
        "verdict": verdict,
        "clips": results,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT_JSON}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
