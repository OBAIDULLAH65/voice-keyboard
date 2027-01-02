"""Configuration for the Talkvia tray app.

Pure-Python module (no Qt dependency) so it can be imported and tested
anywhere, including headless CI.

Config file locations:
  Windows: %APPDATA%/VoiceKeyboard/config.json
  Linux:   ~/.config/voice-keyboard/config.json
  (override for tests with the VOICE_KEYBOARD_CONFIG_PATH env var)

Fields:
  model_path         str   path to the V5 placeholder Whisper model dir
                          (CTranslate2; fallback when a selected engine
                          cannot load; "" = default)
  qwen_model_path    str   path to the Qwen3-ASR Bengali model dir
                          ("" = not configured -> V5 fallback)
  english_model_path str   path to the Distil-Whisper English model dir
                          (CTranslate2; "" = not configured -> V5 fallback)
  bengali_engine     str   "qwen" | "whisper"  (which engine for Bengali)
  english_engine     str   "distil" | "omikhan" (legacy) | "whisper"
                          (which engine for English; "distil" is the
                          verified English engine — Distil-Whisper
                          distil-small.en via faster-whisper)
  language           str   "bn" | "en" | "auto"  (Bengali / English / Auto)
  font_mode          str   legacy output-font mode (see FONT_MODES);
                           "sutonnymj"/"sonar_bangla" = Bijoy output
  fonts              dict  per-language font family choice, generic
                           for every language: {"bn": "Hind Siliguri",
                           "en": "Calibri", "hi": ...}. ""/missing =
                           per-language default (features/fonts.py).
                           Any font installed on the PC is allowed.
  output_encoding    str   "unicode" (default) | "bijoy" -- encoding
                           used ONLY when inserting into the target
                           app; internal text/spell check stay
                           Unicode always (features/bijoy.py)
  engine             str   "offline" | "online"
  hotkey             str   e.g. "Ctrl+Alt+V"
  vad_auto_stop      bool  stop recording automatically on silence
  phone_mic_enabled  bool  accept audio from the phone-as-mic channel
  password_guard     bool  refuse to type/paste into a password field
                          (native apps; web password fields inside a
                          browser cannot be detected — the review
                          dialog is the guard there)
  paste_long_text    bool  paste (instead of typing) long transcripts
  long_text_threshold int  chars above which paste is used (default 500)
  app_profiles       dict  per-app overrides: exe name (lowercase) ->
                          {"font": "auto"|"unicode"|"sutonnymj",
                           "method": "auto"|"type"|"paste"}
                          e.g. {"telegram.exe": {"font": "unicode"}}
                          (unknown exes / bad values are ignored)
  dictionary_path    str   path to dictionary.json ("" = default)
  dictionary_enabled bool  master switch for hotwords + post-processing
  dictionary_hotwords bool feed dictionary hotwords to faster-whisper
  spelling_enabled   bool  master switch for the "spell ..." command
  bn_check_enabled   bool  Bengali+English spell check (bubble menu)
  bn_check_strict    bool  spell check trusts dictionary+affix only
  bn_check_auto      bool  auto-open check panel after dictation
                           (only when issues found; default OFF,
                           owner decides)
  bn_check_inplace   bool  Grammarly-style underline + card in the
                           app being written in (Word/Excel/...)
                           via UI Automation; panel fallback when
                           the app exposes no geometry
  bn_check_hotkey    str   global hotkey opening the check panel
                           ("" = off; never registered silently)
  bn_check_idle_sleep bool unload checker dictionaries after
                           5 idle minutes; wake by itself when a
                           writing field gains focus (Windows
                           focus hook, no keyboard hook, no text
                           read). Default ON (light app rule)
  bn_check_long_sentence_words int  long-sentence warning threshold
  learning_enabled   bool  learned corrections (offline, personal)
  online_check_enabled bool AI second opinion via owner VPS gateway
                           (default OFF; only uncertain sentences)
  online_gateway_url str   gateway base URL ("" = none)
  online_api_key     str   gateway key ("" = none; never provider key)
  vocab_import_sources list last-used vocabulary import file paths
  translate_mode     str   "off" | "bn-en" | "en-bn"
  translate_model_dir str  dir with the NLLB translation model ("" = none)
  quiet_mode         bool  whisper/quiet mode: boost soft speech
  quiet_gain_db      float input gain in quiet mode (default 18.0)
  quiet_vad_threshold_dbfs float VAD threshold in quiet mode (-50.0)
  quiet_noise_suppression bool extra noise gate in quiet mode (off)
  dictation_mode     str   "push_to_talk" | "continuous"
  silence_gap_s      float pause (s) ending a segment in continuous mode
  notes_dir          str   meeting-notes dir ("" = ~/VoiceKeyboard/notes)
  notes_summary_sentences int sentences in a meeting-notes summary
  screen_context_enabled bool opt-in: read the foreground window's text
                          to fix names (local only, default off)
  spreadsheet_mode   str   "auto" | "off"
  modes_file         str   path to modes.json ("" = default)
  active_mode        str   default custom-prompt mode name
  vad_model_path     str   Silero VAD .onnx path ("" = bundled
                          capture/models/silero_vad.onnx)
  vad_threshold      float VAD speech probability 0..1 (default 0.5)
  vad_auto_stop_silence_s float silence (s) ending a push-to-talk
                          recording when vad_auto_stop is on (1.5)
  mic_device         str|int  microphone: "" = system default, int =
                          device index, str = name substring
"""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path

# Product identity (owner, 2026-12-23; formerly Lingvox/Bolun). Display name
# only: on-disk paths below keep the legacy VoiceKeyboard /
# voice-keyboard names so existing users' settings and models are
# found unchanged after the rename -- no migration.
APP_NAME = "Talkvia"
STORE_TITLE = "Talkvia: Voice Typing & Grammar Checker"

ENV_OVERRIDE = "VOICE_KEYBOARD_CONFIG_PATH"

DEFAULTS = {
    "model_path": "",
    "qwen_model_path": "",
    "english_model_path": "",
    "bengali_engine": "qwen",
    "english_engine": "distil",
    "language": "auto",
    "font_mode": "auto",
    "fonts": {},
    "output_encoding": "unicode",
    "engine": "offline",
    "hotkey": "Ctrl+Alt+V",
    "vad_auto_stop": True,
    "phone_mic_enabled": False,
    "password_guard": True,
    "paste_long_text": True,
    "long_text_threshold": 500,
    "app_profiles": {},
    # Wave 4 — 10 extra features (2026-11-28, Mim: "all").
    "dictionary_path": "",
    "dictionary_enabled": True,
    "dictionary_hotwords": True,
    "spelling_enabled": True,
    "bn_check_enabled": True,
    "bn_check_strict": False,
    "bn_check_auto": False,
    "bn_check_inplace": True,
    "bn_check_hotkey": "",
    "bn_check_idle_sleep": True,
    "bn_check_long_sentence_words": 30,
    "learning_enabled": True,
    "online_check_enabled": False,
    "online_gateway_url": "",
    "online_api_key": "",
    "vocab_import_sources": [],
    "translate_mode": "off",
    "translate_model_dir": "",
    "quiet_mode": False,
    "quiet_gain_db": 18.0,
    "quiet_vad_threshold_dbfs": -50.0,
    "quiet_noise_suppression": False,
    "dictation_mode": "continuous",
    "review_before_type": False,
    "widget_x": -1,
    "widget_y": -1,
    "silence_gap_s": 0.8,
    "notes_dir": "",
    "notes_summary_sentences": 5,
    "screen_context_enabled": False,
    "spreadsheet_mode": "auto",
    "modes_file": "",
    "active_mode": "ShopMartify",
    # Milestone 1 — live mic capture + Silero VAD (2026-11-28).
    "vad_model_path": "",
    "vad_threshold": 0.5,
    "vad_auto_stop_silence_s": 1.5,
    "mic_device": "",
}

LANGUAGES = ("bn", "en", "auto")
FONT_MODES = ("auto", "sutonnymj", "unicode", "nikosh", "solaimanlipi", "noto_sans_bengali", "sonar_bangla", "calibri", "arial", "times_new_roman", "cambria", "georgia")
ENGINES = ("offline", "online")
BENGALI_ENGINES = ("qwen", "whisper")
ENGLISH_ENGINES = ("distil", "omikhan", "whisper")
TRANSLATE_MODES = ("off", "bn-en", "en-bn")
OUTPUT_ENCODINGS = ("unicode", "bijoy")
DICTATION_MODES = ("push_to_talk", "continuous")
SPREADSHEET_MODES = ("auto", "off")


def default_config_path() -> Path:
    """Return the platform config path (honours the test override env var)."""
    override = os.environ.get(ENV_OVERRIDE)
    if override:
        return Path(override).expanduser()
    if platform.system() == "Windows":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "VoiceKeyboard" / "config.json"
    return Path.home() / ".config" / "voice-keyboard" / "config.json"


class Config:
    """JSON-backed settings object with validation and safe defaults."""

    def __init__(self, path: Path | str | None = None, data: dict | None = None):
        self.path = Path(path) if path is not None else default_config_path()
        self._data: dict = dict(DEFAULTS)
        if data is not None:
            self.update(data)

    # -- accessors ------------------------------------------------------
    @property
    def model_path(self) -> str:
        return str(self._data["model_path"])

    @property
    def qwen_model_path(self) -> str:
        return str(self._data["qwen_model_path"])

    @property
    def english_model_path(self) -> str:
        return str(self._data["english_model_path"])

    @property
    def bengali_engine(self) -> str:
        return str(self._data["bengali_engine"])

    @property
    def english_engine(self) -> str:
        return str(self._data["english_engine"])

    @property
    def language(self) -> str:
        return str(self._data["language"])

    @property
    def font_mode(self) -> str:
        return str(self._data["font_mode"])

    @property
    def fonts(self) -> dict:
        return dict(self._data.get("fonts") or {})

    @property
    def output_encoding(self) -> str:
        return str(self._data.get("output_encoding", "unicode"))

    def font_for(self, lang: str) -> str:
        """Per-language font family (generic: bn/en/hi/ur/...)."""
        from features.fonts import font_for as _font_for
        return _font_for(self.fonts, lang)

    def bijoy_output(self, detected_font_name: str | None = None) -> bool:
        """True when inserted text should be Bijoy-encoded.

        Manual choice wins (output_encoding / sutonnymj /
        sonar_bangla / explicit unicode). In "auto" mode the font
        detected at the cursor decides (owner 2027-01-02: Word in
        SutonnyMJ -> Bijoy automatically); undetected -> Unicode.
        """
        from features.fonts import insert_encoding
        return insert_encoding(self.font_mode, self.output_encoding,
                               detected_font_name) == "bijoy"

    def effective_font_mode(
            self, detected_font_name: str | None = None) -> str:
        """font_mode for the typing path (safe_type)."""
        if self.bijoy_output(detected_font_name):
            return "sutonnymj"
        return "unicode" if self.font_mode == "auto" else self.font_mode

    @property
    def engine(self) -> str:
        return str(self._data["engine"])

    @property
    def hotkey(self) -> str:
        return str(self._data["hotkey"])

    @property
    def vad_auto_stop(self) -> bool:
        return bool(self._data["vad_auto_stop"])

    @property
    def phone_mic_enabled(self) -> bool:
        return bool(self._data["phone_mic_enabled"])

    @property
    def password_guard(self) -> bool:
        return bool(self._data["password_guard"])

    @property
    def paste_long_text(self) -> bool:
        return bool(self._data["paste_long_text"])

    @property
    def long_text_threshold(self) -> int:
        return int(self._data["long_text_threshold"])

    @property
    def app_profiles(self) -> dict:
        return dict(self._data["app_profiles"])

    # -- Wave 4 accessors ------------------------------------------------
    @property
    def dictionary_path(self) -> str:
        return str(self._data["dictionary_path"])

    @property
    def dictionary_enabled(self) -> bool:
        return bool(self._data["dictionary_enabled"])

    @property
    def dictionary_hotwords(self) -> bool:
        return bool(self._data["dictionary_hotwords"])

    @property
    def spelling_enabled(self) -> bool:
        return bool(self._data["spelling_enabled"])

    @property
    def bn_check_enabled(self) -> bool:
        return bool(self._data.get("bn_check_enabled", True))

    @property
    def bn_check_strict(self) -> bool:
        return bool(self._data.get("bn_check_strict", False))

    @property
    def bn_check_auto(self) -> bool:
        return bool(self._data.get("bn_check_auto", False))

    @property
    def bn_check_inplace(self) -> bool:
        return bool(self._data.get("bn_check_inplace", True))

    @property
    def bn_check_idle_sleep(self) -> bool:
        return bool(self._data.get("bn_check_idle_sleep", True))

    @property
    def bn_check_hotkey(self) -> str:
        return str(self._data.get("bn_check_hotkey", ""))

    @property
    def bn_check_long_sentence_words(self) -> int:
        return int(self._data.get("bn_check_long_sentence_words", 30))

    @property
    def learning_enabled(self) -> bool:
        return bool(self._data.get("learning_enabled", True))

    @property
    def online_check_enabled(self) -> bool:
        return bool(self._data.get("online_check_enabled", False))

    @property
    def online_gateway_url(self) -> str:
        return str(self._data.get("online_gateway_url", ""))

    @property
    def online_api_key(self) -> str:
        return str(self._data.get("online_api_key", ""))

    @property
    def vocab_import_sources(self) -> list:
        return list(self._data["vocab_import_sources"])

    @property
    def translate_mode(self) -> str:
        return str(self._data["translate_mode"])

    @property
    def translate_model_dir(self) -> str:
        return str(self._data["translate_model_dir"])

    @property
    def quiet_mode(self) -> bool:
        return bool(self._data["quiet_mode"])

    @property
    def quiet_gain_db(self) -> float:
        return float(self._data["quiet_gain_db"])

    @property
    def quiet_vad_threshold_dbfs(self) -> float:
        return float(self._data["quiet_vad_threshold_dbfs"])

    @property
    def quiet_noise_suppression(self) -> bool:
        return bool(self._data["quiet_noise_suppression"])

    @property
    def review_before_type(self) -> bool:
        return bool(self._data["review_before_type"])

    @property
    def widget_x(self) -> int:
        return int(self._data["widget_x"])

    @property
    def widget_y(self) -> int:
        return int(self._data["widget_y"])

    @property
    def dictation_mode(self) -> str:
        return str(self._data["dictation_mode"])

    @property
    def silence_gap_s(self) -> float:
        return float(self._data["silence_gap_s"])

    @property
    def notes_dir(self) -> str:
        return str(self._data["notes_dir"])

    @property
    def notes_summary_sentences(self) -> int:
        return int(self._data["notes_summary_sentences"])

    @property
    def screen_context_enabled(self) -> bool:
        return bool(self._data["screen_context_enabled"])

    @property
    def spreadsheet_mode(self) -> str:
        return str(self._data["spreadsheet_mode"])

    @property
    def modes_file(self) -> str:
        return str(self._data["modes_file"])

    @property
    def active_mode(self) -> str:
        return str(self._data["active_mode"])

    # -- Milestone 1 accessors --------------------------------------------
    @property
    def vad_model_path(self) -> str:
        return str(self._data["vad_model_path"])

    @property
    def vad_threshold(self) -> float:
        return float(self._data["vad_threshold"])

    @property
    def vad_auto_stop_silence_s(self) -> float:
        return float(self._data["vad_auto_stop_silence_s"])

    @property
    def mic_device(self):
        """"" = default device; int = device index; str = name substring."""
        return self._data["mic_device"]

    def to_dict(self) -> dict:
        return dict(self._data)

    # -- mutation -------------------------------------------------------
    def update(self, data: dict) -> None:
        """Merge *data* over current values, validating each known field."""
        for key, value in data.items():
            if key not in DEFAULTS:
                continue  # unknown keys are ignored, never crash on them
            if key == "language" and value not in LANGUAGES:
                raise ValueError(f"language must be one of {LANGUAGES}, got {value!r}")
            if key == "bengali_engine" and value not in BENGALI_ENGINES:
                raise ValueError(
                    f"bengali_engine must be one of {BENGALI_ENGINES}, got {value!r}")
            if key == "english_engine" and value not in ENGLISH_ENGINES:
                raise ValueError(
                    f"english_engine must be one of {ENGLISH_ENGINES}, got {value!r}")
            if key == "font_mode" and value not in FONT_MODES:
                raise ValueError(f"font_mode must be one of {FONT_MODES}, got {value!r}")
            if key == "output_encoding" and value not in OUTPUT_ENCODINGS:
                raise ValueError(
                    f"output_encoding must be one of {OUTPUT_ENCODINGS}, got {value!r}")
            if key == "fonts":
                if not isinstance(value, dict):
                    raise ValueError(
                        "fonts must be a dict lang->font name, got %r" % (value,))
                from features.fonts import normalise_lang, sanitise_font_name
                value = {normalise_lang(str(k)): sanitise_font_name(v)
                         for k, v in value.items()
                         if normalise_lang(str(k))}
            if key == "engine" and value not in ENGINES:
                raise ValueError(f"engine must be one of {ENGINES}, got {value!r}")
            if key == "translate_mode" and value not in TRANSLATE_MODES:
                raise ValueError(
                    f"translate_mode must be one of {TRANSLATE_MODES}, got {value!r}")
            if key == "dictation_mode" and value not in DICTATION_MODES:
                raise ValueError(
                    f"dictation_mode must be one of {DICTATION_MODES}, got {value!r}")
            if key == "spreadsheet_mode" and value not in SPREADSHEET_MODES:
                raise ValueError(
                    f"spreadsheet_mode must be one of {SPREADSHEET_MODES}, got {value!r}")
            if key in ("vad_auto_stop", "phone_mic_enabled",
                       "password_guard", "paste_long_text",
                       "dictionary_enabled", "dictionary_hotwords",
                       "spelling_enabled", "bn_check_enabled", "bn_check_strict",
                       "bn_check_auto", "bn_check_inplace",
                       "bn_check_idle_sleep",
                       "quiet_mode",
                       "quiet_noise_suppression", "screen_context_enabled",
                       "review_before_type"):
                value = bool(value)
            if key in ("quiet_gain_db", "quiet_vad_threshold_dbfs",
                       "silence_gap_s"):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError(f"{key} must be a number, got {value!r}")
                value = float(value)
            if key in ("vad_threshold", "vad_auto_stop_silence_s"):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError(f"{key} must be a number, got {value!r}")
                value = float(value)
            if key == "vad_threshold" and not 0.0 <= value <= 1.0:
                raise ValueError(f"vad_threshold must be 0..1, got {value!r}")
            if key == "vad_auto_stop_silence_s" and not 0.5 <= value <= 5.0:
                raise ValueError(
                    f"vad_auto_stop_silence_s must be 0.5..5, got {value!r}")
            if key == "mic_device" and not isinstance(value, (str, int)):
                raise ValueError(
                    f"mic_device must be a str or int, got {value!r}")
            if key == "quiet_gain_db" and not 0.0 <= value <= 40.0:
                raise ValueError(f"quiet_gain_db must be 0..40, got {value!r}")
            if key == "quiet_vad_threshold_dbfs" and not -90.0 <= value <= 0.0:
                raise ValueError(
                    f"quiet_vad_threshold_dbfs must be -90..0, got {value!r}")
            if key == "silence_gap_s" and not 0.1 <= value <= 5.0:
                raise ValueError(f"silence_gap_s must be 0.1..5, got {value!r}")
            if key == "notes_summary_sentences":
                if not isinstance(value, int) or isinstance(value, bool) \
                        or value < 1:
                    raise ValueError(
                        "notes_summary_sentences must be a positive int, "
                        "got %r" % (value,))
            if key == "vocab_import_sources":
                if not isinstance(value, list) \
                        or not all(isinstance(v, str) for v in value):
                    raise ValueError(
                        "vocab_import_sources must be a list of str, "
                        "got %r" % (value,))
            if key in ("widget_x", "widget_y"):
                if not isinstance(value, int) or isinstance(value, bool):
                    raise ValueError(f"{key} must be an int, got {value!r}")
            if key == "bn_check_long_sentence_words":
                if not isinstance(value, int) or isinstance(value, bool) \
                        or value < 0:
                    raise ValueError(
                        "bn_check_long_sentence_words must be a "
                        "non-negative int, got %r" % (value,))
            if key == "long_text_threshold":
                if not isinstance(value, int) or isinstance(value, bool) \
                        or value < 0:
                    raise ValueError(
                        "long_text_threshold must be a non-negative int, "
                        "got %r" % (value,))
            if key == "app_profiles":
                if not isinstance(value, dict):
                    raise ValueError(
                        "app_profiles must be a dict, got %r" % (value,))
                value = {str(k).strip().lower(): v
                         for k, v in value.items()}
            self._data[key] = value

    def set(self, key: str, value) -> None:
        self.update({key: value})

    # -- persistence ----------------------------------------------------
    def load(self) -> "Config":
        """Load from disk; missing/corrupt file leaves defaults in place."""
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except FileNotFoundError:
            return self
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return self  # corrupt file: keep defaults, do not crash
        if isinstance(data, dict):
            try:
                self.update(data)
            except ValueError:
                pass  # a bad value in the file must not break startup
        return self

    def save(self) -> Path:
        """Write JSON to disk (creating parent dirs), return the path."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(self.path)
        return self.path


def load_config(path: Path | str | None = None) -> Config:
    """Convenience: build a Config and load it from disk."""
    return Config(path).load()
