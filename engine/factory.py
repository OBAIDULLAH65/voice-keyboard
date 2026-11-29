"""Engine factory: pick the speech engine for a language, from config.

Selection (all config-only, no code change to swap):
  Bengali ("bn") -> Qwen3-ASR-0.6B-Bengali (transformers, ``qwen_model_path``)
  English ("en") -> Distil-Whisper distil-small.en, CTranslate2 int8
                    (faster-whisper, ``english_model_path``)

``english_engine="omikhan"`` is a legacy value kept for old config
files: it builds the same generic faster-whisper Engine from
``english_model_path``, but OmiKhan Whisper-medium is VERIFIED broken
as an English engine (2026-11-28: it transliterates English speech
into Bengali script, WER 100% vs the Latin reference, on both the
faster-whisper int8 and transformers fp32 paths) — use ``"distil"``.

The V5 placeholder (``model_path``, faster-whisper, Bengali) stays as the
fallback for both languages until the new engines verify end-to-end:
if the selected engine cannot load (missing path, missing dependency,
bad directory), the factory logs a warning and falls back to it instead
of crashing the tray. It raises only when nothing at all loads.

``language="auto"`` means Bengali-first (v1 is Bengali-first); there is
no auto-detection yet — the user picks bn/en in Settings.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("voicekeyboard.engine_factory")


# Build-9: the full Qwen snapshot (same list as main.py
# _QWEN_REQUIRED_FILES) — a dir missing tokenizer/processor files
# fails at AutoProcessor.from_pretrained, so the build-8 two-file
# check let a partial extraction reach the constructor.
_QWEN_REQUIRED_FILES = (
    "config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "processor_config.json",
    "generation_config.json",
    "chat_template.jinja",
)


def _is_qwen_dir(path: str) -> bool:
    return bool(
        path
        and os.path.isdir(path)
        and all(os.path.isfile(os.path.join(path, name))
                for name in _QWEN_REQUIRED_FILES)
    )


def _is_ct2_dir(path: str) -> bool:
    return bool(
        path
        and os.path.isdir(path)
        and os.path.isfile(os.path.join(path, "model.bin"))
    )


def _apply_dictionary_hotwords(config, eng):
    """Attach dictionary hotwords to a faster-whisper Engine (Wave 4 #1).

    Best-effort only: any failure (no dictionary file yet, import
    problem) leaves the engine without hotwords and only logs — it
    must never break engine load. QwenEngine has no hotwords support,
    so this is only called for faster-whisper Engines; the Bengali
    Qwen path is covered by the main.py ``apply_hotwords``
    post-processing instead.
    """
    try:
        if not getattr(config, "dictionary_hotwords", False):
            return
        if not getattr(config, "dictionary_enabled", False):
            return
        from features.dictionary import Dictionary

        path = getattr(config, "dictionary_path", "") or None
        words = Dictionary(path).hotwords_string()
        if words:
            eng.hotwords = words
            log.info("Dictionary hotwords attached (%d chars)", len(words))
    except Exception as exc:  # noqa: BLE001 - hotwords are optional
        log.debug("Dictionary hotwords unavailable: %s", exc)


def build_engine(config, language: str | None = None):
    """Build the engine for *language* from *config*.

    Args:
        config: A ``ui.config.Config`` (or anything exposing the same
            attributes: ``bengali_engine``, ``english_engine``,
            ``qwen_model_path``, ``english_model_path``, ``model_path``).
        language: ``"bn"`` | ``"en"`` | ``"auto"`` | None. None/"auto"
            resolve to ``"bn"`` (Bengali-first v1).

    Returns:
        An engine with ``transcribe_file(wav_path) -> str`` and
        ``transcribe_bytes(pcm16_bytes, sample_rate=16000) -> str``
        (``Engine`` or ``QwenEngine``).

    Raises:
        RuntimeError: when neither the selected engine nor the V5
            fallback can be built.
    """
    lang = (language or getattr(config, "language", "bn") or "bn").lower()
    if lang == "auto":
        lang = "bn"
    if lang not in ("bn", "en"):
        raise ValueError(f"unsupported language for engine selection: {lang!r}")

    fallback = getattr(config, "model_path", "") or ""

    if lang == "bn":
        if getattr(config, "bengali_engine", "qwen") == "qwen":
            qwen_path = getattr(config, "qwen_model_path", "") or ""
            if _is_qwen_dir(qwen_path):
                try:
                    from engine.qwen_engine import QwenEngine

                    eng = QwenEngine(model_path=qwen_path)
                    log.info("Bengali engine: Qwen3-ASR (%s, %s)",
                             qwen_path, eng._dtype_used)
                    return eng
                except Exception as exc:  # noqa: BLE001 - fall back to V5
                    # Build-9: full traceback, not a one-liner — the
                    # 2026-11-29 failure was unrecoverable because this
                    # line (plus get_engine's) swallowed the exception.
                    log.exception("Qwen engine failed to load (%s); "
                                  "falling back to V5 placeholder", exc)
            else:
                log.warning("qwen_model_path not a Qwen model dir: %r; "
                            "falling back to V5 placeholder", qwen_path)
        # Fallback (also used when bengali_engine == "whisper").
        return _build_v5_fallback(config, fallback, "bn")

    # lang == "en"
    en_name = getattr(config, "english_engine", "distil") or "distil"
    if en_name in ("distil", "omikhan"):
        if en_name == "omikhan":
            log.warning("english_engine 'omikhan' is deprecated: OmiKhan "
                        "transliterates English speech into Bengali script "
                        "(verified 2026-11-28); use 'distil'")
        en_path = getattr(config, "english_model_path", "") or ""
        if _is_ct2_dir(en_path):
            try:
                from engine import Engine

                eng = Engine(model_path=en_path, language="en")
                _apply_dictionary_hotwords(config, eng)
                log.info("English engine: %s CT2 (%s)",
                         "Distil-Whisper" if en_name == "distil"
                         else "OmiKhan Whisper-medium (deprecated)", en_path)
                return eng
            except Exception as exc:  # noqa: BLE001 - fall back to V5
                log.warning("English engine failed to load (%s); "
                            "falling back to V5 placeholder", exc)
        else:
            log.warning("english_model_path not a CTranslate2 dir: %r; "
                        "falling back to V5 placeholder", en_path)
    # Fallback (also used when english_engine == "whisper"). NOTE: the V5
    # model is Bengali — English through it will be poor. It is a
    # last-resort fallback only, never the configured English path.
    log.warning("English falling back to the Bengali V5 placeholder — "
                "configure english_model_path for proper English")
    return _build_v5_fallback(config, fallback, "bn")


def _build_v5_fallback(config, model_path: str, language: str):
    """Build the V5 placeholder Engine, or raise if it cannot load."""
    if not _is_ct2_dir(model_path):
        raise RuntimeError(
            "no usable engine: selected engine unavailable and the V5 "
            f"fallback model_path is not a CTranslate2 dir: {model_path!r}"
        )
    try:
        from engine import Engine

        eng = Engine(model_path=model_path, language=language)
    except Exception as exc:  # noqa: BLE001 - report as a hard failure
        raise RuntimeError(f"V5 fallback engine failed to load: {exc}") from exc
    _apply_dictionary_hotwords(config, eng)
    log.info("Engine: V5 placeholder fallback (%s, lang=%s)", model_path, language)
    return eng
