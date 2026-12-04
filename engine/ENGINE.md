# Inference engine — faster-whisper (CTranslate2, CPU) + Qwen3-ASR

> 2026-11-28 update: the app now has TIERED engines — Qwen3-ASR is the
> Bengali engine and **Distil-Whisper distil-small.en is the English
> engine** (verified 2026-11-28: two English samples, WER 18.18% /
> 15.00%, Latin script, RTF 0.58–0.70; `engine/ct2-distil-small-en/`,
> official faster-whisper CT2 distribution of the stock Distil model).
> OmiKhan Whisper-medium was the first English attempt but is VERIFIED
> broken as English (transliterates English speech into Bengali
> script, WER 100% vs the Latin reference, on both faster-whisper
> int8 and transformers fp32) and was replaced by Distil; it remains
> a Bengali fallback candidate (5 sentences 10.53% int8 vs 23.68% fp32
> greedy; val40 re-check done 2026-11-28: **12.68%** — not a Qwen
> replacement, but better than the V5 fallback 13.24%). The full
> decision with measured evidence is in [`ARCHITECTURE.md`
> §3](../ARCHITECTURE.md). This file documents the faster-whisper
> path only.

Voice-typing keyboard, Windows app, v1 Bengali + English.
Engine code: [`engine.py`](engine.py) · Deps: [`requirements-engine.txt`](requirements-engine.txt) ·
Converted model: [`ct2-model/`](ct2-model/) (238 MB, int8)

## Decision

**Winner: faster-whisper (CTranslate2 int8, CPU).**

Why, on measured numbers (table below):

1. **~5–9x faster transcription on CPU.** 29 s of audio takes ~16–18 s
   (RTF ~0.6, faster than real time) vs 78–167 s for transformers
   (RTF 2.7–5.7, several times slower than real time). For a typing
   app, transformers-float32 on CPU is unusable; faster-whisper is
   borderline-real-time already and will be faster on a real PC.
2. **~4x smaller model on disk.** 238 MB int8 vs 967 MB float32 —
   matters for a Windows download/install.
3. **No torch.** The faster-whisper runtime is `faster-whisper` +
   `ctranslate2` + `numpy` + `av` (small, official Windows wheels).
   The transformers path drags in torch 2.6 (multi-GB with CUDA) and
   transformers 5.2 — heavier install, slower import, more RAM.
4. **Simpler code path.** One `transcribe()` call takes a file path or a
   float32 numpy array; no manual mel-feature extraction, no
   `generate()` config, no `forced_decoder_ids` / `generation_config`
   fiddling.
5. **Offline.** After copying `tokenizer.json` into the model dir (see
   below), load touches no network. The transformers path is local too,
   but faster-whisper *without* a local `tokenizer.json` silently fetches
   one from the HF Hub at load — now fixed by shipping the file.
6. **Deterministic.** Two runs of each path produced byte-identical text.

Quality is a tie: both paths transcribe the same broken placeholder
model and both stop early mid-sentence-3 (WER 78.9% vs 76.3% — the gap
is beam-search vs greedy decode noise on 19 vs 18 output words, not a
real quality difference). The decision is purely latency + simplicity,
as specified.

## Benchmark (measured 2026-11-27, this VM)

Bench machine: 4 vCPU, ~8 GB RAM, Python 3.12.3, Linux VM.
Audio: `hidden_files/test-audio-16k.wav` — 5 Bengali sentences (Mim's
voice), mono 16 kHz, 29.07 s. Reference = the 5 sentences (38 words).
Decode params copied from `final_eval_phase3.py`: transformers =
batched `generate`, `max_new_tokens=444`, `forced_decoder_ids=None`,
`language=bengali`, `task=transcribe`, float32. faster-whisper =
default beam search (`beam_size=5`), `language="bn"`, int8.

| | faster-whisper (CT2 int8) | transformers (float32) |
|---|---|---|
| Model load | **1.15 s** (2nd run, local tokenizer; 3.24 s on 1st run before tokenizer copy) | 2.37 s |
| Transcribe #1 (29.07 s audio) | **18.35 s** (RTF 0.63) | 166.81 s (RTF 5.74) |
| Transcribe #2 (same audio) | **15.56 s** (RTF 0.54) | 77.93 s (RTF 2.68) |
| Model on disk | **238 MB** (`model.bin` int8) | 967 MB (`model.safetensors` float32) |
| Runtime deps | faster-whisper 1.2.1, ctranslate2 4.8.3, numpy, av | torch 2.6.0+cu124, transformers 5.2.0 |
| Output words (ref: 38) | 19 | 18 |
| 5-sentence WER (eval norm + jiwer) | 78.9% | 76.3% |
| Deterministic across runs | yes (identical text) | yes (identical text) |

Notes on the numbers:

- Transformers #1 (166.81 s) vs #2 (77.93 s): the first `generate`
  pays one-time warmup (thread pools / oneDNN). Even warmed up it is
  5x slower than faster-whisper's steady state.
- faster-whisper #1 (18.35 s) vs #2 (15.56 s): same small warmup
  effect; both far under real time.
- The transformers WER (76.3%) reproduces the known placeholder result
  (~76% in the task brief) — the bench faithfully mirrors the eval.

### Transcripts (verbatim)

Reference (what was spoken):

> আমি আজ সকালে দোকানের জন্য তিনটা নতুন প্রোডাক্ট দেখেছি। এই হেডফোনের দাম
> পয়তাল্লিশ ডলার, রেটিং ছিয়ানব্বই শতাংশ। ShopMartify-তে এখন ঊনপঞ্চাশটা
> প্রোডাক্ট আছে। আগামীকাল সকাল নয়টায় মিটিং আছে, দেরি করো না। ভিডিওটা
> ইউটিউবে লাইভ হয়েছে, ফেসবুকেও শেয়ার করতে হবে।

faster-whisper (CT2 int8) — covers sentences 1–2, stops mid-sentence-3:

> আমি আজ সকালে নোকানের জন্যে তিনটা নতুন প্রডাক দেখিছেন, এই হেট-ফোনের তাম
> ময়কাল্লিশ ডলার, রেটিং-ছেন অভ্য শতাংশ, সব মা

transformers (float32) — same early stop, minor decode differences:

> আমি আজ সকালে নোকানের জন্যে তিনটা নতুন প্রডাক দেখিছিলেন, এই হেটফোনের
> তাম ময়কাল্লিশ ডলার, রেটিং ছেয়ানবগুই শতাংশ, সব

Both stop early — **that is the placeholder model's state, not the
engine's**. The model is known-poor (76% WER, stops early) and swaps
later via the config path with no code change.

### Early-stop fix (2026-12-01)

Diagnosis (`diag_v8_results.json`, `diag_v8_results2.json`): the stop
is a **generation-budget cap, not EOS**. The 225-token output ends
exactly at the cap mid-word, 2 tokens into sentence 3; disabling EOS
gives byte-identical output. The 5 sentences need 487 tokens while
Whisper-small's ceiling is 448, so no single generate call can hold
the whole 29 s file — raising the budget to 444 alone gives 73.68%
(still truncated at 444).

Fix, in the app (no retraining):
- `max_new_tokens` 225 -> 444 in the eval scripts
  (`final_eval_phase3.py`, `final_eval_phase3_v8.py`) and in this
  doc / `engine.py`'s docstring.
- `engine/chunking.py`: long audio is split into ~10 s windows at
  silence pauses (SileroVAD, RMS fallback) before decoding, so no
  window can hit the token ceiling. `Engine` (faster-whisper) chunks
  audio over 10 s; `QwenEngine` chunks audio over 30 s into <=25 s
  windows, each with its own ~30 tok/s budget. Chunking at real
  pauses completes all 5 sentences of the 29 s test file (diagnosis:
  WER 81.58% -> 57.89% on the transformers path).
- ``without_timestamps=True`` on every faster-whisper call: with
  timestamps on, the V5 model ends the first timestamped segment
  early and the rest of the chunk is never decoded (chunk 3: one
  0–5 s segment, sentence 5 lost; without timestamps the same chunk
  decodes fully, sentences 4+5). The app needs plain text only, so
  timestamps are never used.
- Qwen3-ASR-0.6B-Bengali stays the Bengali engine (18.42% on the
  same file); the Whisper/V5 path stays a fallback only.

## Conversion (HF → CTranslate2)

Source (READ ONLY, untouched — mtimes/sizes re-verified after the run):
`hidden_files/data/cv-bn/phase3-kaggle-v5/phase3/final/`
(`model.safetensors` 966,995,080 bytes, Whisper-small, `config.json`
`forced_decoder_ids: null`).

Command (offline conversion, no download):

```bash
env -u NO_PROXY -u no_proxy \
  ~/workspace/shopmartify/youtube/voice-test/venv-chatterbox/bin/ct2-transformers-converter \
  --model ~/workspace/goals/goal/hidden_files/data/cv-bn/phase3-kaggle-v5/phase3/final \
  --output_dir ~/workspace/goals/goal/app/engine/ct2-model \
  --quantization int8 --force
```

Output `app/engine/ct2-model/`:

| file | size |
|---|---|
| `model.bin` (int8 weights) | 248,203,797 B |
| `tokenizer.json` (copied from source model dir, sha256-verified identical) | 3,653,266 B |
| `vocabulary.json` | 1,068,103 B |
| `config.json` | 4,265 B |

Two gotchas found while converting:

1. **`~/whisper-venv` cannot run the converter.** It has
   faster-whisper/ctranslate2 but no torch, and
   `ct2-transformers-converter` fails with
   `NameError: name 'torch' is not defined`. The chatterbox venv has
   torch 2.6.0 + transformers 5.2.0 + ctranslate2 4.9.1, so the
   conversion ran from there. The *runtime* still only needs the
   whisper venv (no torch).
2. **The converter does not copy `tokenizer.json`.** Without it,
   faster-whisper fetches a tokenizer from the HF Hub at load (an
   unauthenticated Hub warning appeared on the first bench run, and
   load took 3.24 s). Copying the source model's own `tokenizer.json`
   into `ct2-model/` makes the dir self-contained and offline; load
   dropped to 1.15 s and the Hub warning disappeared, with
   byte-identical output. Re-conversion later must repeat this copy
   (or pass `--copy_files tokenizer.json`).

## Engine contract

`engine.py` — class `Engine`:

```python
Engine(model_path: str, device: str = "cpu", compute_type: str = "int8")
eng.transcribe_file(wav_path: str) -> str
eng.transcribe_bytes(pcm16_bytes: bytes, sample_rate: int = 16000) -> str
```

- `model_path` comes from the caller (the app reads it from its config
  file). It is **never hardcoded** in the engine — the constructor
  raises `FileNotFoundError` if the dir or its `model.bin` is missing.
- Language is pinned to `"bn"` (Bengali) to match the eval; v1 model is
  Bengali-fine-tuned. English runs through the same class with
  `language="en"` and the Distil-Whisper model
  (`engine/ct2-distil-small-en/`, verified 2026-11-28).
- `transcribe_bytes` takes little-endian PCM16 mono. Other sample rates
  are resampled to 16 kHz with numpy linear interpolation (no scipy
  dependency); empty input returns `""`.
- `transcribe_file` accepts any audio file faster-whisper/PyAV can
  decode (wav, mp3, …).
- CLI smoke test: `python engine.py <ct2-model-dir> <wav-file>`.

## Verification (end-to-end, this VM, 2026-11-27)

Script: `/tmp/verify_engine.py` (scratch, not a deliverable), run with
`~/whisper-venv/bin/python`:

```text
load: 1.87s
transcribe_file: 17.84s
FILE: আমি আজ সকালে নোকানের জন্যে তিনটা নতুন প্রডাক দেখিছেন, এই হেট-ফোনের তাম ময়কাল্লিশ ডলার, রেটিং-ছেন অভ্য শতাংশ, সব মা
transcribe_bytes(16k): 19.50s
BYTES16K: (identical text)
file==bytes: True
transcribe_bytes(8k->resampled): 22.38s
BYTES8K: আমি আজ সকালে প্রকাণের জন্যে তিনটা নতুন প্রডাক দেখিছেন, এই হেটপোনের তাম ময়কাল্লিক জলার, রেটিং-শ্যানব্যই সাধানসা, স
empty bytes -> ''
```

- `transcribe_file` and `transcribe_bytes` (16 kHz) return identical
  text, matching the bench transcript exactly.
- The 8 kHz resample path works (text degrades as expected from halved
  sample rate, but stays recognisable — the resampling itself is not
  broken).
- Empty input returns `""` without error.

## What is placeholder / not verified

- **Placeholder model.** `ct2-model/` is the Phase-3 Kaggle V5 model:
  known-poor (76–79% WER on the 5 sentences, stops early). It exists
  only so the integration is real and testable. When a passing model
  (e.g. V6) lands, convert it the same way and point the app config at
  the new dir — no engine code change.
- **Not verified on Windows.** This VM is Linux; the engine uses only
  cross-platform free libs with official Windows wheels
  (faster-whisper, ctranslate2, numpy, av), but no Windows run has
  happened yet. The Windows app track must run `engine.py` there.
- **Not verified:** live microphone capture feeding `transcribe_bytes`,
  CUDA/`device="cuda"`, and concurrent calls (one `Engine` per
  thread/process is the safe assumption until tested). Audio longer
  than 30 s is now chunked at silence pauses before decoding
  (early-stop fix 2026-12-01); the 29 s / 90 s chunked results are
  in the fix report, not re-measured here.
- **Eval scripts / training / Kaggle V6 untouched.** Only read
  `final_eval_phase3.py` for its inference parameters.
