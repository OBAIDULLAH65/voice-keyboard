"""Translate mode — speak Bengali, type English (and reverse). Feature #2.

INTEGRATION (for the coordinator — this module does NOT wire itself in):
  Config fields to add in ``ui/config.py`` (defaults shown):
      translate_mode: str = "off"        # "off" | "bn-en" | "en-bn"
      translate_model_dir: str = ""      # dir with the NLLB model, e.g.
                                         # app/features/models/nllb-200-distilled-600M
  main.py hook points (``transcribe_audio_file`` is the pipeline point):
      1. After ``transcribe_audio_file(wav_path)`` returns text, and
         before ``on_transcript_ready(text, tray)``:
             if cfg.translate_mode in ("bn-en", "en-bn"):
                 tr = get_translator(cfg)          # lazy, cached
                 text = tr.translate_bn_en(text) if cfg.translate_mode == "bn-en"
                        else tr.translate_en_bn(text)
         The translated text then flows through the existing review
         dialog and Typer unchanged (English output types as-is;
         Bengali output goes through the normal SutonnyMJ/Unicode path).
      2. ``get_translator(cfg)`` helper (lazy singleton, None on failure
         so a missing model never kills the tray — dictation falls back
         to untranslated text with a log line):
             _translator = None
             def get_translator(cfg):
                 global _translator
                 if _translator is None and cfg.translate_model_dir:
                     from features.translate import Translator
                     try:
                         _translator = Translator(cfg.translate_model_dir,
                                                  cfg.translate_model_dir)
                     except Exception as exc:
                         log.warning("Translator unavailable: %s", exc)
                 return _translator
  No changes to engine/, vk_typing/ or the review dialog are needed.

ENGINE: facebook/nllb-200-distilled-600M (one model, both directions).
  Licence: CC-BY-NC — PERSONAL USE ONLY. See TRANSLATE.md and the
  ``LICENCE`` note below. IndicTrans2 (MIT, licence-safe) was checked
  first and is GATED on Hugging Face (HTTP 401 on the weights without
  an HF account + accepted terms), so it cannot be downloaded in this
  zero-budget, no-account setup; NLLB is the documented fallback.
  If IndicTrans2 ever becomes ungated, swap ``MODEL_DIR`` for the two
  IndicTrans2 dirs — the Translator API (translate_bn_en /
  translate_en_bn) stays the same.

LICENCE — READ BEFORE SHIPPING:
  NLLB-200 is released under CC-BY-NC 4.0 (model card, verbatim:
  "License: CC-BY-NC"). That means: free for Mim's own personal use,
  NOT for commercial use, and NOT for distributing/selling the app
  with this model built in. Do not bundle this model in any release
  without replacing it with a licence-safe engine (e.g. IndicTrans2).

Design:
  - Pure offline, CPU only. No network call anywhere in this module.
  - Lazy imports: importing this module never imports torch or
    transformers (they are heavy and live in venv-qwen for testing,
    NOT in the app .venv). The model loads on first translate() call.
  - One model serves both directions (NLLB is multilingual):
    ``model_dir_bn_en`` and ``model_dir_en_bn`` may be the same dir.
  - Sentence splitting: translate per sentence (NLLB degrades past
    ~512 tokens and is a sentence model), then rejoin with the
    original separators preserved.
  - Bengali number-word normalizer (measured 2026-11-28): NLLB mangles
    Bengali number WORDS (poytallish -> "fifty-two" / "$40,000",
    chhiyanobboi -> "twenty-eight", unoponchash-ta -> "over 500
    products") but translates DIGITS exactly (45 -> "$45", 96 -> "96
    percent", "49ta" -> "49 products", "9tay" -> "at 9:00"). So
    bn->en input first has number words 0-100 rewritten as digits
    (classifiers kept: tinta -> "3ta", noytaay -> "9taay"). en->bn
    needs no normalizer — English number words already come out as
    Bengali digits (forty-five -> 45 in Bengali digits).
  - Greedy decoding (num_beams=1, measured): 1-5 s/sentence on this
    4-core CPU; beam 5 took 30-50 s/sentence with no quality gain on
    the test set, so beam search is off.
  - Numbers/brand names: NLLB usually copies digits and Latin-script
    names through; nothing is post-edited here — what the model
    returns is what gets typed (review dialog still lets Mim fix it).
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger("voicekeyboard.translate")

# NLLB language codes (Flores-200 codes used by facebook/nllb-200-*).
LANG_BN = "ben_Beng"
LANG_EN = "eng_Latn"

# Split after these terminators, keeping the terminator with its sentence.
# Includes the Bengali danda (।), Latin . ! ?, and newlines.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[।.!?\n])\s+")

# A chunk is "translatable" if it has at least one letter; pure
# punctuation/whitespace/numbers pass through untouched.
_HAS_LETTER_RE = re.compile(r"[A-Za-z\u0980-\u09FF]")

# Bengali number words 0-100 (standard spellings + common variants).
# Used ONLY for bn->en: NLLB mangles these as words but translates the
# digits exactly (measured 2026-11-28, see module docstring).
BN_NUMBER_WORDS = {
    "শূন্য": 0, "এক": 1, "দুই": 2, "তিন": 3, "চার": 4, "পাঁচ": 5,
    "ছয়": 6, "সাত": 7, "আট": 8, "নয়": 9, "দশ": 10,
    "এগারো": 11, "বারো": 12, "তেরো": 13, "চৌদ্দ": 14, "পনেরো": 15,
    "ষোলো": 16, "ষোল": 16, "সতেরো": 17, "আঠারো": 18, "উনিশ": 19,
    "বিশ": 20, "একুশ": 21, "বাইশ": 22, "তেইশ": 23, "চব্বিশ": 24,
    "পঁচিশ": 25, "পচিশ": 25, "ছাব্বিশ": 26, "সাতাশ": 27, "আঠাশ": 28,
    "ঊনত্রিশ": 29, "ত্রিশ": 30, "একত্রিশ": 31, "বত্রিশ": 32,
    "তেত্রিশ": 33, "চৌত্রিশ": 34, "পঁয়ত্রিশ": 35, "ছত্রিশ": 36,
    "সাঁইত্রিশ": 37, "আটত্রিশ": 38, "ঊনচল্লিশ": 39, "চল্লিশ": 40,
    "একচল্লিশ": 41, "বিয়াল্লিশ": 42, "তেতাল্লিশ": 43, "চুয়াল্লিশ": 44,
    "পয়তাল্লিশ": 45, "ছেচল্লিশ": 46, "সাতচল্লিশ": 47, "আটচল্লিশ": 48,
    "ঊনপঞ্চাশ": 49, "পঞ্চাশ": 50, "একান্ন": 51, "বায়ান্ন": 52,
    "তিপ্পান্ন": 53, "চুয়ান্ন": 54, "পঞ্চান্ন": 55, "ছাপ্পান্ন": 56,
    "সাতান্ন": 57, "আটান্ন": 58, "ঊনষাট": 59, "ষাট": 60,
    "একষট্টি": 61, "বাষট্টি": 62, "তেষট্টি": 63, "চৌষট্টি": 64,
    "পঁয়ষট্টি": 65, "ছেষট্টি": 66, "সাতষট্টি": 67, "আটষট্টি": 68,
    "ঊনসত্তর": 69, "সত্তর": 70, "একাত্তর": 71, "বাহাত্তর": 72,
    "তিয়াত্তর": 73, "চুয়াত্তর": 74, "পঁচাত্তর": 75, "ছিয়াত্তর": 76,
    "সাতাত্তর": 77, "আটাত্তর": 78, "ঊনআশি": 79, "আশি": 80,
    "একাশি": 81, "বিরাশি": 82, "তিরাশি": 83, "চুরাশি": 84,
    "পঁচাশি": 85, "ছিয়াশি": 86, "সাতাশি": 87, "আটাশি": 88,
    "ঊননব্বই": 89, "নব্বই": 90, "একানব্বই": 91, "বিরানব্বই": 92,
    "তিরানব্বই": 93, "চুরানব্বই": 94, "পঁচানব্বই": 95,
    "ছিয়ানব্বই": 96, "সাতানব্বই": 97, "আটানব্বই": 98,
    "নিরানব্বই": 99, "একশত": 100, "একশো": 100, "শত": 100,
    "দুটো": 2, "তিনটে": 3,
}

# Classifier / time suffixes that may follow a number word; kept attached
# to the digit ("তিনটা" -> "3টা", "নয়টায়" -> "9টায়"). Longest first.
_BN_NUMBER_SUFFIXES = ("টায়", "টার", "টা", "টি", "জন", "খানা")
_BN_LETTER = r"\u0980-\u09FF"
_NUMBER_WORD_RE = re.compile(
    "(?<![{L}])({words})(?:({suffixes}))?(?![{L}])".format(
        L=_BN_LETTER,
        words="|".join(sorted(BN_NUMBER_WORDS, key=len, reverse=True)),
        suffixes="|".join(_BN_NUMBER_SUFFIXES)))


def normalize_bn_numbers(text: str) -> str:
    """Rewrite Bengali number words as digits, keeping suffixes.

    "দাম পয়তাল্লিশ ডলার" -> "দাম 45 ডলার"; "তিনটা" -> "3টা".
    The lookarounds keep it from touching words that merely contain a
    number word (e.g. "শতাংশ" is never touched: "শত" + "াংশ" follows).
    """
    def _sub(m: "re.Match[str]") -> str:
        return str(BN_NUMBER_WORDS[m.group(1)]) + (m.group(2) or "")

    return _NUMBER_WORD_RE.sub(_sub, text)

#: Model the code was built and tested against.
ENGINE_NAME = "facebook/nllb-200-distilled-600M"
ENGINE_LICENCE = "CC-BY-NC (personal use only — NOT for distribution/sale)"


class Translator:
    """Bengali<->English translator on one local NLLB model (CPU, offline).

    Args:
        model_dir_bn_en: dir with the NLLB model (bn->en direction).
        model_dir_en_bn: dir with the NLLB model (en->bn direction).
            Same model serves both directions, so both args are usually
            the same path. A separate dir per direction is supported
            for a future engine swap (e.g. two IndicTrans2 dirs).
    """

    def __init__(self, model_dir_bn_en: str, model_dir_en_bn: str):
        self.model_dir_bn_en = model_dir_bn_en or ""
        self.model_dir_en_bn = model_dir_en_bn or ""
        self._model = None          # loaded lazily, shared by both dirs
        self._tokenizer = None
        self._loaded_dir = None

    # -- availability -------------------------------------------------

    def is_available(self) -> bool:
        """True if at least one model dir looks like a usable NLLB dir."""
        import os

        for d in (self.model_dir_bn_en, self.model_dir_en_bn):
            if d and os.path.isdir(d) and os.path.isfile(
                    os.path.join(d, "config.json")):
                return True
        return False

    # -- loading (lazy) ------------------------------------------------

    def _load(self, model_dir: str) -> None:
        """Load model + tokenizer from *model_dir* (once, fp16 on CPU)."""
        if self._model is not None and self._loaded_dir == model_dir:
            return
        # Imports are lazy on purpose: no torch at module import time.
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        log.info("Loading translator %s from %s (fp16, CPU)",
                 ENGINE_NAME, model_dir)
        self._tokenizer = AutoTokenizer.from_pretrained(model_dir)
        try:  # transformers 5.x renamed torch_dtype -> dtype
            self._model = AutoModelForSeq2SeqLM.from_pretrained(
                model_dir, dtype=torch.float16)
        except TypeError:
            self._model = AutoModelForSeq2SeqLM.from_pretrained(
                model_dir, torch_dtype=torch.float16)
        self._model.eval()
        self._loaded_dir = model_dir
        log.info("Translator loaded: %s", ENGINE_NAME)

    # -- translation ---------------------------------------------------

    def translate(self, text: str, src: str, tgt: str) -> str:
        """Translate *text* from language *src* to *tgt* ("bn" | "en").

        Splits into sentences, translates each, rejoins with the
        original separators. Empty / punctuation-only input returns
        unchanged. Raises only if the model cannot load.
        """
        if not text or not text.strip():
            return text
        src_code = LANG_BN if src == "bn" else LANG_EN
        tgt_code = LANG_BN if tgt == "bn" else LANG_EN
        model_dir = (self.model_dir_bn_en if src == "bn"
                     else self.model_dir_en_bn) or self.model_dir_bn_en
        self._load(model_dir)
        if src == "bn":
            # Number words -> digits first (NLLB mangles the words,
            # translates the digits exactly; see module docstring).
            text = normalize_bn_numbers(text)
        return self._translate_sentences(text, src_code, tgt_code)

    def translate_bn_en(self, text: str) -> str:
        """Bengali -> English."""
        return self.translate(text, "bn", "en")

    def translate_en_bn(self, text: str) -> str:
        """English -> Bengali."""
        return self.translate(text, "en", "bn")

    # -- internals ------------------------------------------------------

    @staticmethod
    def _split_sentences(text: str) -> list[str]:
        """Split on । . ! ? and newlines, keeping separators attached."""
        parts = _SENTENCE_SPLIT_RE.split(text.strip())
        return [p for p in parts if p]

    def _translate_sentences(self, text: str, src_code: str,
                             tgt_code: str) -> str:
        import torch

        sentences = self._split_sentences(text)
        out: list[str] = []
        for sent in sentences:
            if not _HAS_LETTER_RE.search(sent):
                out.append(sent)  # numbers/punctuation pass through
                continue
            inputs = self._tokenizer(
                sent, return_tensors="pt", truncation=True, max_length=256)
            # NLLB needs the target language as the decoder start token.
            forced_bos = self._tokenizer.convert_tokens_to_ids(tgt_code)
            with torch.no_grad():
                # Greedy: 1-5 s/sentence on CPU; beam 5 was 30-50 s with
                # no quality gain on the test set (measured 2026-11-28).
                generated = self._model.generate(
                    **inputs, forced_bos_token_id=forced_bos,
                    max_length=256, num_beams=1, do_sample=False)
            decoded = self._tokenizer.batch_decode(
                generated, skip_special_tokens=True)[0]
            out.append(decoded.strip())
        # Rejoin: sentences were split on the separator + whitespace, so
        # a single space is the faithful separator in both scripts.
        return " ".join(out)
