# Translate mode — feature #2 (speak Bengali → type English, and reverse)

Date: 2026-11-28. Status: built + tested with the real model (see test log
`features/test_translate.log`).

## Engine chosen: facebook/nllb-200-distilled-600M

One model, both directions (NLLB-200 is multilingual: Bengali `ben_Beng` ↔
English `eng_Latn`). Files live in
`features/models/nllb-200-distilled-600M/` (downloaded with
`features/download_model.py` — 4 parallel Range streams, verified against
Content-Length).

## Why NOT IndicTrans2 (the preferred engine)

IndicTrans2 was checked FIRST, licence-first, before downloading anything:

- **Licence: MIT, Copyright (c) AI4Bharat** — verified from the `LICENSE`
  file on both repos (`ai4bharat/indictrans2-en-indic-dist-200M` and
  `ai4bharat/indictrans2-indic-en-dist-200M`), quoted verbatim:
  > "MIT License / Copyright (c) AI4Bharat. / Permission is hereby
  > granted, free of charge, to any person obtaining a copy of this
  > software and associated documentation files (the "Software"), to deal
  > in the Software without restriction, including without limitation the
  > rights to use, copy, modify, merge, publish, distribute, sublicense,
  > and/or sell copies of the Software..."
  Licence-safe, including commercial use and distribution. It was the
  right first choice.
- **But it cannot be downloaded here: both repos are GATED on Hugging
  Face** (`"gated": "auto"` in the HF API; every weight/config file
  returns **HTTP 401** — "Access to model … is restricted. You must have
  access to it and be authenticated"). Getting in needs a Hugging Face
  account + accepting the repo terms. This project has no HF account,
  zero budget, and no credential flow for one — so IndicTrans2 FAILS on
  access, not on licence.
- **Fallback taken per the task brief:** NLLB-200-distilled-600M.

If IndicTrans2 ever becomes ungated (or Mim creates an HF account and
accepts the terms), swap the model dir — the `Translator` API
(`translate_bn_en` / `translate_en_bn`) stays the same. Note IndicTrans2
also needs custom code (`trust_remote_code=True` + the IndicTransToolkit
pre/post-processor); NLLB needs neither.

## Licence verdict — NLLB: CC-BY-NC ⚠️ PERSONAL USE ONLY

Model card (`facebook/nllb-200-distilled-600M`), verbatim:

> "License: CC-BY-NC"

and: "NLLB-200 is a research model and is not released for production
deployment."

What that means in plain terms:

- ✅ **Fine for Mim's own personal use** — dictating his own pitches,
  emails and posts on his own PC.
- ❌ **NOT for commercial use, NOT for distributing or selling the app
  with this model built in.** The app must never ship with this model
  bundled, and it must not be used to run a paid translation service.
- The same flag is in the code (`features/translate.py`, `ENGINE_LICENCE`
  + the LICENCE block in the docstring) so nobody ships it by accident.
- To ship translate mode commercially, replace the engine with a
  licence-safe one (IndicTrans2, MIT — see above) first.

## Model sizes (measured)

| file | bytes |
| --- | --- |
| `pytorch_model.bin` | 2,460,457,927 (~2.29 GiB) |
| `tokenizer.json`, `sentencepiece.bpe.model`, configs, README | < 5 MB total |
| **Total on disk** | **~2.46 GB** |

Architecture (from `config.json`): M2M100, 12 encoder + 12 decoder layers,
d_model 1024, ~600M parameters, fp32 weights on disk.

## RAM need (measured)

- Peak process RSS (VmHWM) running the full test suite, fp16 weights on
  CPU: **~3.6 GB** (3,661,056 kB). That includes torch + transformers
  overhead, not just the ~1.2 GB of fp16 weights.
- The app must therefore budget ~4 GB RAM while translate mode is loaded.
  The model loads lazily (first translate call only) and stays resident;
  with translate off, it costs 0 RAM. A PC with 8 GB RAM is fine; 4 GB
  total would be tight alongside the ASR engine — do not load both at
  once on a 4 GB machine (coordinator: load the translator only when
  translate mode is on, and ideally unload the ASR engine first).

## Speed (measured, this VM: 4-core CPU)

- Model load (first translate call): **~29 s**.
- Per sentence after load (greedy decoding): **1–5 s** (7 sentences in
  ~48 s after load; full suite incl. load: 77.4 s).
- Beam 5 was measured first and rejected: 30–50 s/sentence, no quality
  gain on the test set. Greedy is the shipped setting.

## How it works

- `features/translate.py` — `Translator` class. Lazy imports (no torch at
  module import time; the app .venv stays light, torch lives in venv-qwen
  for testing). Model loads fp16 on CPU on first translate call.
- Sentence splitting on `। . ! ?` + newlines; each sentence translated
  separately (NLLB is a sentence model, degrades past ~512 tokens), then
  rejoined. Numbers/punctuation-only chunks pass through untouched.
- Pipeline point: `main.py::transcribe_audio_file` — transcribe first,
  then translate, then the existing review dialog + Typer. Integration
  points (config fields + hook code) are in the docstring at the top of
  `features/translate.py`; the coordinator wires them in.
- Fully offline: no network call anywhere in `translate.py`.

## Test results

Run (pytest is NOT installed in venv-qwen, so the module run is the
verified path — the file is written pytest-style, `test_*` functions
with plain asserts, and runs the same under pytest once installed):
`cd app && venv-qwen/bin/python -m features.test_translate`
(full outputs in `features/test_translate.log`).

**RESULT: 4 test functions passed — 5/5 bn→en + 2/2 en→bn sentences,
total 77.4 s (2026-11-28 03:05).** Real outputs:

| # | input | output |
| --- | --- | --- |
| 1 | আমি আজ সকালে দোকানের জন্য তিনটা নতুন প্রোডাক্ট দেখেছি। | I saw three new products for the store this morning. |
| 2 | এই হেডফোনের দাম পয়তাল্লিশ ডলার, রেটিং ছিয়ানব্বই শতাংশ। | This headphone costs $45, rating 96 percent. |
| 3 | ShopMartify-তে এখন ঊনপঞ্চাশটা প্রোডাক্ট আছে। | There are 49 products in ShopMartify now. |
| 4 | আগামীকাল সকাল নয়টায় মিটিং আছে, দেরি করো না। | There's a meeting tomorrow morning at 9:00, don't delay. |
| 5 | ভিডিওটা ইউটিউবে লাইভ হয়েছে, ফেসবুকেও শেয়ার করতে হবে। | The video is live on YouTube, it needs to be shared on Facebook. |
| 6 | The meeting is tomorrow at nine in the morning, do not be late. | মিটিং কাল সকাল ৯টায়, দেরি করবেন না। |
| 7 | This headphone costs forty-five dollars and the rating is ninety-six percent. | এই হেডফোনের দাম ৪৫ ডলার এবং রেটিং ৯৬ শতাংশ। |

Two real failures found and fixed during testing (not hidden):
1. **Bengali number words mangled** (beam 5): পয়তাল্লিশ → "fifty-two",
   ছিয়ানব্বই → "twenty-eight", ঊনপঞ্চাশটা → "over 500 products".
   Fixed by the number-word → digit normalizer in `translate.py`
   (digits translate exactly). Re-tested: all numbers now correct.
2. **Beam 5 far too slow** (30–50 s/sentence). Fixed by greedy
   decoding (1–5 s/sentence), no quality loss on the test set.

Known limits: normalizer covers number words 0–100 + classifiers
(টা/টি/টায়/টার/জন/খানা); larger compounds (e.g. "দুই হাজার") are not
rewritten and may still mistranslate. NLLB is a sentence model — long
paragraphs are split per sentence, which is fine for dictation.
