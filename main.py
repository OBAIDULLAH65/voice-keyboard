"""VoiceKeyboard — Windows tray app entry point (skeleton).

Flow:
  tray (Start/Stop, hotkey) -> MicAudioSource (sounddevice, M1) ->
  PushToTalkRecorder (VAD auto-stop, M1) or ContinuousDictationSession
  -> Engine.transcribe_bytes / transcribe_file -> process_transcript
  (Wave 4 pipeline: spreadsheet commands -> spelling -> dictionary
  hotwords -> on-screen context (opt-in) -> custom-prompt mode rules
  -> translate mode) -> ReviewDialog (edit, Type/Discard) ->
  Typer.type_text / paste_text at the cursor.
  When safe_type() reports "blocked-elevated", the DictationBox
  (floating editor + Transfer/paste) opens instead of the review
  dialog. Continuous dictation and meeting notes run on the
  capture/ seam (ContinuousDictationSession / MeetingNotes) over the
  live mic source from Milestone 1; meeting notes records the mic
  only until the Windows WASAPI loopback source lands.

Engine and Typer are built by parallel tracks. They are imported LAZILY
inside functions (never at module load time) and every use has a graceful
fallback, so the UI runs and can be tested even before those modules land.

Contracts implemented against:
  Engine factory: build_engine(config, language=None) -> engine with
          transcribe_file(wav_path) -> str
          transcribe_bytes(pcm16_bytes, sample_rate=16000) -> str
          (Bengali -> Qwen3-ASR, English -> Distil-Whisper distil-small.en
          CT2, V5 placeholder as fallback; see engine/factory.py)
  Typer:  type_text(text) -> None
          paste_text(text) -> None
          convert_for_target(text, target) -> str   # target: "desktop" | "browser"

Hotkey: the `keyboard` package (free, pip install keyboard) is used when
present; otherwise dictation is started/stopped from the tray menu only
and a warning is logged. No global hotkey is ever registered silently.

MERGE NOTE (2026-11-27, coordinator): the Typer package was renamed
`typing/` -> `vk_typing/` during the merge, because `typing/` shadowed
the stdlib `typing` module whenever app/ was on sys.path and crashed
PySide6/shiboken at import time. It is now imported normally; the
file-path loading workaround below is gone.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
from pathlib import Path

_APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_APP_DIR))

from PySide6.QtCore import QObject, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.config import default_config_path, load_config  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.review import ReviewDialog  # noqa: E402
from ui.settings import SettingsWindow  # noqa: E402
from ui.tray import TrayApp  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("voicekeyboard.main")

# Build-9 file logging (2026-11-29 "No speech engine loaded"): the
# failure was silent by construction — stdout-only logging plus a
# windowed exe (app.spec console=False) discards stdout, so no log
# existed anywhere on the owner's PC and the exception X was
# unrecoverable. The log lives next to the config file
# (%APPDATA%\VoiceKeyboard\voicekeyboard.log on Windows), rotates
# 5 MB x 3. Logging must never kill the app: any failure here is
# swallowed and the stdout handler still works.
try:
    from logging.handlers import RotatingFileHandler

    _log_file = default_config_path().parent / "voicekeyboard.log"
    _log_file.parent.mkdir(parents=True, exist_ok=True)
    _file_handler = RotatingFileHandler(
        _log_file, maxBytes=5 * 1024 * 1024, backupCount=3,
        encoding="utf-8")
    _file_handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(_file_handler)
    log.info("Logging to %s", _log_file)
except Exception:
    pass

# -- lazy Engine / Typer ------------------------------------------------
# Typer (landed 2026-11-27, renamed vk_typing on merge): app/vk_typing/
# exposes MODULE FUNCTIONS type_text(text), paste_text(text),
# convert_for_target(text, target) (not a Typer class). _TyperAdapter
# below maps the contract onto them.
# Engine (landed 2026-11-27): app/engine/engine.py, Engine class.
# Both are imported LAZILY inside functions with graceful fallback, so
# the tray runs even if a model or a dependency is missing.

_engine = None
_engine_error: str | None = None  # one-line reason of the last build failure (build-9)
_engine_lock = threading.Lock()  # serialise engine builds: the startup
# check thread and the first dictation must not load the 1.5 GB model twice.
_typer = None
_dictionary = None
_translator = None
_mode_store = None
_idle_watcher = None
_wake_hooks = None


def get_dictionary(cfg=None):
    """Lazily load the Wave 4 dictionary store; None if disabled/unavailable."""
    global _dictionary
    if _dictionary is not None:
        return _dictionary
    try:
        from features.dictionary import Dictionary
    except Exception as exc:
        log.debug("Dictionary unavailable: %s", exc)
        return None
    cfg = cfg or load_config()
    if not cfg.dictionary_enabled:
        return None
    try:
        _dictionary = Dictionary(cfg.dictionary_path or None)
    except Exception as exc:
        log.warning("Dictionary failed to load: %s", exc)
        return None
    return _dictionary


# বানান পরীক্ষা (2026-12-21): last dictated segment, so the bubble
# menu can spell-check it (Bengali + English) and, only on the
# user's accept, replace it at the cursor.
_last_typed = {"text": "", "font_mode": "unicode"}


def _detected_caret_font(cfg) -> str | None:
    """Font at the cursor, only in auto font mode (owner 2027-01-02).

    Manual font choice overrides detection, so other modes never
    even query UIA. Any failure -> None -> Unicode fallback.
    """
    if getattr(cfg, "font_mode", "") != "auto":
        return None
    try:
        from features.uia_focus import read_caret_font_name
        return read_caret_font_name()
    except Exception:
        return None


def _send_backspaces(count: int) -> bool:
    """Send `count` Backspace keys (Windows; best-effort elsewhere)."""
    try:
        import ctypes
        VK_BACK, KEYEVENTF_KEYUP = 0x08, 0x0002
        for _ in range(count):
            ctypes.windll.user32.keybd_event(VK_BACK, 0, 0, 0)
            ctypes.windll.user32.keybd_event(
                VK_BACK, 0, KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        try:
            import keyboard
            for _ in range(count):
                keyboard.press_and_release("backspace")
            return True
        except Exception as exc:
            log.warning("Backspace failed: %s", exc)
            return False


def get_idle_watcher(cfg=None):
    """Idle sleep/wake for checker dictionaries (owner light-app
    rule): unload after 5 idle minutes, wake by itself when a
    writing field gains focus (Windows focus hook; no keyboard
    hook, no text read). None when bn_check_idle_sleep is off —
    dictionaries then simply stay loaded after first check."""
    global _idle_watcher
    cfg = cfg or load_config()
    if not cfg.bn_check_idle_sleep or not cfg.bn_check_enabled:
        return None
    if _idle_watcher is None:
        from features.bn_check import get_checker, unload_checker
        from features.idle_watcher import IdleWatcher

        def _load():
            c = load_config()
            personal = set()
            d = get_dictionary(c)
            if d is not None:
                personal = {e["word"] for e in d.all_words()}
            return get_checker(
                personal, strict=c.bn_check_strict,
                long_sentence_words=c.bn_check_long_sentence_words)

        _idle_watcher = IdleWatcher(
            _load, unloader=lambda _eng: unload_checker(),
            idle_timeout_s=300.0)
    return _idle_watcher


def start_wake_hooks(cfg=None) -> bool:
    """Start Windows focus wake hooks (no-op elsewhere)."""
    global _wake_hooks
    watcher = get_idle_watcher(cfg)
    if watcher is None:
        return False
    try:
        from features.win_wake import WakeHooks
        _wake_hooks = WakeHooks(watcher)
        started = _wake_hooks.start()
        log.info("Idle sleep/wake: %s",
                 "focus hooks on" if started else
                 "on-demand load + idle unload (no focus hooks)")
        return started
    except Exception as exc:
        log.warning("Wake hooks unavailable: %s", exc)
        return False


def stop_wake_hooks() -> None:
    global _wake_hooks
    if _wake_hooks is not None:
        try:
            _wake_hooks.stop()
        except Exception:
            pass
        _wake_hooks = None
    if _idle_watcher is not None:
        _idle_watcher.sleep_now()


def open_bn_check(tray, only_if_issues: bool = False) -> None:
    """Open the বানান পরীক্ষা panel on the last dictated segment.

    only_if_issues=True is the auto-check path (bn_check_auto,
    default OFF): stay silent when the text is clean or a panel is
    already open, so continuous dictation is never interrupted by
    popups for clean segments."""
    cfg = load_config()
    if not cfg.bn_check_enabled:
        tray.show_info("Talkvia", "বানান পরীক্ষা বন্ধ আছে (Settings)")
        return
    text = _last_typed["text"].strip()
    if not text:
        tray.show_info(
            "Talkvia",
            "আগে কিছু বলুন — শেষ লেখাটাই বানান পরীক্ষা হবে।")
        return
    try:
        from features.bn_check import get_checker
        from ui.bn_check_panel import BnCheckPanel
        personal = set()
        d = get_dictionary(cfg)
        if d is not None:
            personal = {e["word"] for e in d.all_words()}
        watcher = get_idle_watcher(cfg)
        if watcher is not None:
            checker = watcher.notify("panel_open")
            # Personal words/strict may have changed since preload.
            checker = get_checker(
                personal, strict=cfg.bn_check_strict,
                long_sentence_words=cfg.bn_check_long_sentence_words)
        else:
            checker = get_checker(
                personal, strict=cfg.bn_check_strict,
                long_sentence_words=cfg.bn_check_long_sentence_words)
        if only_if_issues:
            existing = getattr(open_bn_check, "_panel", None)
            if existing is not None and existing.isVisible():
                return
            if not checker.check(text):
                return
        def _apply(corrected: str) -> None:
            if corrected.strip() == text:
                return
            # Cursor must still sit right after the dictated text
            # (+ its trailing space); replace it in place. In Bijoy
            # output mode the typed segment is the converted text,
            # whose length differs from the Unicode original.
            typed_len = len(text) + 1
            typed_font_mode = _last_typed.get("font_mode", "unicode")
            if typed_font_mode == "sutonnymj":
                from vk_typing.fonts import to_sutonny
                typed_len = len(to_sutonny(text + " "))
            if not _send_backspaces(typed_len):
                tray.set_status("error", "বানান প্রয়োগ হয়নি")
                return
            from vk_typing import safe_type
            result = safe_type(
                corrected.strip() + " ", password_guard=cfg.password_guard,
                paste_long_text=cfg.paste_long_text,
                long_text_threshold=cfg.long_text_threshold,
                app_profiles=cfg.app_profiles, font_mode=typed_font_mode)
            if result["status"] in ("typed", "pasted"):
                _last_typed["text"] = corrected.strip()
                tray.set_status("idle")
                log.info("বানান পরীক্ষা applied: %r", corrected[:80])
            else:
                tray.set_status("error", result["detail"])

        def _learn(word: str) -> None:
            d2 = get_dictionary(cfg)
            if d2 is not None:
                d2.add(word, source="bn-check")
                log.info("বানান পরীক্ষা learned: %r", word)

        # In-place first (owner: correction where they write,
        # Grammarly-style underline + card in Word/Excel/browser).
        # Fall through to the panel when UIA geometry is
        # unavailable, covers only some issues (never silently
        # drop one), or the caret has left the segment end
        # (accept backspaces from the caret — wrong caret would
        # delete wrong text).
        if cfg.bn_check_inplace:
            try:
                from features.inplace import (
                    caret_allows_inplace, map_issues_to_marks,
                    marks_cover_issues)
                from features.uia_focus import read_focused_segment
                from ui.inplace_overlay import InplaceOverlay
                focused = read_focused_segment(text)
                if focused is not None:
                    issues = checker.check(text)
                    marks = map_issues_to_marks(
                        issues, focused.rects_for_range)
                    if marks and marks_cover_issues(issues, marks) \
                            and caret_allows_inplace(
                                focused.segment_offset, text,
                                focused.caret_offset()):
                        overlay = getattr(
                            open_bn_check, "_overlay", None)
                        if overlay is None:
                            overlay = InplaceOverlay()
                            open_bn_check._overlay = overlay

                        def _recheck_remaining():
                            # Re-mark any remaining issues in place.
                            try:
                                from PySide6.QtCore import QTimer
                                QTimer.singleShot(
                                    700, lambda: open_bn_check(
                                        tray, only_if_issues=True))
                            except Exception:
                                pass

                        def _inplace_accept(issue, suggestion):
                            from features.bn_check import apply_fix
                            _apply(apply_fix(text, issue, suggestion))
                            _recheck_remaining()

                        def _inplace_learn(word):
                            _learn(word)
                            _recheck_remaining()

                        try:
                            overlay.accept_requested.disconnect()
                        except Exception:
                            pass
                        try:
                            overlay.learn_requested.disconnect()
                        except Exception:
                            pass
                        overlay.accept_requested.connect(
                            _inplace_accept)
                        overlay.learn_requested.connect(_inplace_learn)
                        if overlay.show_marks(
                                focused.hwnd, text, marks,
                                focused=focused):
                            log.info(
                                "বানান পরীক্ষা in-place: %d marks",
                                len(marks))
                            return
            except Exception as exc:
                log.warning("in-place check failed, panel: %s", exc)

        panel = BnCheckPanel(text, checker, fonts=cfg.fonts)
        panel.apply_requested.connect(_apply)
        panel.learn_requested.connect(_learn)
        panel.show()
        open_bn_check._panel = panel  # keep alive
    except Exception as exc:
        log.warning("বানান পরীক্ষা panel failed: %s", exc)
        tray.set_status("error", "বানান পরীক্ষা খোলেনি")


def get_translator(cfg=None):
    """Lazily load the Wave 4 Translator; None if off / no model / failure.

    A missing model never kills the tray: translate mode simply stays
    off and the original text flows through.
    """
    global _translator
    if _translator is not None:
        return _translator
    cfg = cfg or load_config()
    if cfg.translate_mode == "off" or not cfg.translate_model_dir:
        return None
    try:
        from features.translate import Translator
    except Exception as exc:
        log.warning("Translator unavailable: %s", exc)
        return None
    try:
        tr = Translator(cfg.translate_model_dir, cfg.translate_model_dir)
        if not tr.is_available():
            log.warning("Translate model dir not usable: %r",
                        cfg.translate_model_dir)
            return None
        _translator = tr
    except Exception as exc:
        log.warning("Translator failed to load: %s", exc)
        return None
    return _translator


def get_mode_store(cfg=None):
    """Lazily load the Wave 4 custom-prompt ModeStore; None on failure."""
    global _mode_store
    if _mode_store is not None:
        return _mode_store
    try:
        from features.modes import ModeStore
    except Exception as exc:
        log.debug("ModeStore unavailable: %s", exc)
        return None
    cfg = cfg or load_config()
    try:
        _mode_store = ModeStore(cfg.modes_file or None)
    except Exception as exc:
        log.warning("ModeStore failed to load: %s", exc)
        return None
    return _mode_store


def _mic_present() -> bool:
    """True when the system reports any input device (build-8).

    Lightweight probe for the main window's mic line: it only lists
    devices, it never opens the mic. False on this Linux VM (no
    PortAudio) and on any PC with no mic. Never raises.
    """
    try:
        from capture.mic import list_input_devices
    except Exception:
        return False
    try:
        return len(list_input_devices()) > 0
    except Exception:
        return False


def get_audio_source(cfg=None):
    """Live microphone source for dictation / meeting notes (M1).

    Builds a MicAudioSource (sounddevice, 16 kHz mono); when
    quiet_mode is on the frames are wrapped in GainAudioSource so
    soft speech is boosted before the VAD / recorder see it.
    Returns None (with a plain log line) when no microphone is
    available — callers must say so plainly, never pretend to
    record. On this Linux VM there is no mic / PortAudio, so this
    returns None here; on Mim's Windows PC it returns the live mic.
    """
    cfg = cfg or load_config()
    try:
        from capture.mic import GainAudioSource, MicAudioSource
    except Exception as exc:
        log.warning("Mic capture unavailable: %s", exc)
        return None
    try:
        device = cfg.mic_device if cfg.mic_device != "" else None
        source = MicAudioSource(device=device)
    except Exception as exc:
        log.warning("Microphone unavailable: %s", exc)
        return None
    if cfg.quiet_mode:
        try:
            source = GainAudioSource(
                source, gain_db=cfg.quiet_gain_db,
                noise_suppression=cfg.quiet_noise_suppression,
                vad_threshold_dbfs=cfg.quiet_vad_threshold_dbfs)
        except Exception as exc:
            log.warning("Quiet-mode gain unavailable, using raw mic: %s", exc)
    return source


def get_vad(cfg=None):
    """Real Silero VAD (M1), or None with a plain log line.

    Never falls back to EnergyVAD in production — that VAD is a
    test-only stand-in (it cannot tell a fan from a voice). A
    missing model / onnxruntime means VAD auto-stop is off and
    dictation is manual stop only.
    """
    cfg = cfg or load_config()
    try:
        from capture import SileroVAD
    except Exception as exc:
        log.warning("Silero VAD unavailable: %s", exc)
        return None
    try:
        model_path = cfg.vad_model_path or None
        return SileroVAD(model_path=model_path,
                         threshold=cfg.vad_threshold)
    except Exception as exc:
        log.warning("Silero VAD failed to load (%s); VAD auto-stop off.", exc)
        return None


def _start_continuous_session(source, vad, tray: TrayApp, on_level=None, on_segment=None):
    """Start a Wave 4 #6 continuous session on a worker thread.

    ``source`` is an AudioSource and ``vad`` the real Silero VAD —
    both supplied by Milestone 1. EnergyVAD is test-only and is
    never passed here. Returns the session, or None when it cannot
    start (logged, never fatal). ``on_level`` (build-8) feeds the
    main window's live mic-level bar.

    FIX (M1, 2026-11-28): the Wave 4 version called session.start()
    but never ran session.run() — the read loop that actually
    segments and transcribes. The session now runs on a daemon
    worker thread here; stop_dictation() stops it and collects the
    transcript.
    """
    if source is None or vad is None:
        log.info("Continuous session needs a live source + Silero VAD "
                 "(Milestone 1); not starting.")
        return None
    try:
        cfg = load_config()
        engine = get_engine()
        if engine is None:
            log.warning("Continuous dictation needs an engine; none loaded.")
            return None
        from capture.session import ContinuousDictationSession

        session = ContinuousDictationSession(
            source, vad=vad, transcribe_fn=engine.transcribe_file,
            silence_gap_s=min(cfg.silence_gap_s, 0.6), on_level=on_level,
            on_segment=on_segment)
        session.start_in_thread()
        log.info("Continuous dictation session started.")
        return session
    except Exception as exc:
        log.warning("Continuous session failed to start: %s", exc)
        return None


def start_meeting_notes(tray: TrayApp, notes_state: dict | None = None) -> None:
    """Wave 4 #9 tray action: record + transcribe + summarise + save.

    M1 (2026-11-28): the mic source is live now, so recording starts
    for real — on a worker thread, with the source kept in
    ``notes_state["source"]`` so the tray "Stop meeting notes"
    action can close it (a mic source never EOFs on its own; closing
    it ends the recording and the .md file is written). Until the
    Windows WASAPI loopback source lands, this records the MIC only
    — the other side of a call is not captured yet (see
    capture/__init__.py). When a source exists, MeetingNotes.run()
    does the whole pipeline and the .md file lands in config.notes_dir.
    """
    source = get_audio_source()
    if source is None:
        msg = ("Meeting notes need a microphone "
               "(none available right now).")
        tray.set_status("error", msg)
        log.warning(msg)
        try:
            tray.show_warning("Talkvia — meeting notes", msg)
        except Exception:
            pass
        return
    try:
        import threading

        from capture.notes import MeetingNotes

        cfg = load_config()
        engine = get_engine()
        if engine is None:
            tray.set_status("error", "No speech engine loaded.")
            try:
                source.close()
            except Exception:
                pass
            return
        notes_dir = cfg.notes_dir or str(Path.home() / "VoiceKeyboard" / "notes")
        notes = MeetingNotes(notes_dir,
                             summary_sentences=cfg.notes_summary_sentences)
        tray.set_status("listening")
        tray.set_notes_recording(True)
        if notes_state is not None:
            notes_state["source"] = source
        log.info("Recording meeting notes (source: %s; mic only — "
                 "loopback not built yet)...", type(source).__name__)

        def _run() -> None:
            try:
                result = notes.run(source, engine.transcribe_file,
                                   source_label="Meeting")
                log.info("Meeting notes saved: %s", result.path)
                tray.set_status("idle")
            except Exception as exc:
                log.error("Meeting notes failed: %s", exc)
                tray.set_status("error", "Meeting notes failed.")
            finally:
                tray.set_notes_recording(False)
                if notes_state is not None:
                    notes_state.pop("source", None)

        threading.Thread(target=_run, daemon=True).start()
    except Exception as exc:
        log.error("Meeting notes failed to start: %s", exc)
        tray.set_status("error", "Meeting notes failed.")


def stop_meeting_notes(tray: TrayApp, notes_state: dict | None = None) -> None:
    """Tray "Stop meeting notes": close the live source.

    Closing the source ends MeetingNotes.record() — the worker thread
    then transcribes and saves the .md file. No-op when nothing is
    recording.
    """
    if not notes_state:
        return
    source = notes_state.get("source")
    if source is None:
        return
    try:
        source.close()
        log.info("Meeting-notes recording stopped by user.")
    except Exception as exc:
        log.warning("Could not stop meeting-notes recording: %s", exc)


def _foreground_exe() -> str | None:
    """Foreground process exe name (for per-app modes); None if unknown."""
    try:
        from vk_typing.target import get_foreground_exe
        return get_foreground_exe()
    except Exception:
        return None


def _execute_spreadsheet_action(action: dict) -> None:
    """Turn one spreadsheet action into keystrokes (Wave 4 #5).

    "type" actions type their text; "key" actions press the keys from
    keys_for_action() (pynput on Windows; simulated/logged elsewhere).
    Never raises — a failed action is a log line, not a crash.
    """
    try:
        from features.spreadsheet import keys_for_action
    except Exception as exc:
        log.warning("Spreadsheet keys unavailable: %s", exc)
        return
    kind = action.get("kind")
    if kind == "type":
        typer = get_typer()
        if typer is not None:
            typer.type_text(str(action.get("text", "")))
        return
    keys = keys_for_action(action)
    if not keys:
        return
    try:
        from vk_typing import type_text  # type: ignore
        # Keys are sent as a single typed string when they are plain
        # text; named keys (Tab/Enter/arrows) go through pynput.
        import vk_typing.typer as _typer_mod
        if hasattr(_typer_mod, "press_keys"):
            _typer_mod.press_keys(keys)
        else:
            log.info("Spreadsheet keys (no press_keys on this platform): %s",
                     keys)
    except Exception as exc:
        log.warning("Spreadsheet action failed: %s", exc)


def process_transcript(text: str, cfg=None, dictionary=None,
                       mode_store=None, translator=None) -> tuple[str, bool]:
    """Wave 4 post-processing pipeline for one transcript.

    Order (each step is optional and never fatal — a failure logs and
    the text flows on unchanged):
      1. Spreadsheet commands — on the RAW transcript, before anything
         else (a command must never be translated). Returns
         (text, True) when the transcript was a command and must NOT
         be typed as dictation.
      2. Spelling ("spell ShopMartify") — replaces the transcript
         with the spelled word for this turn.
      3. Dictionary hotwords — fix known mishearings.
      4. On-screen context (opt-in, off by default) — fix names from
         the foreground window's text.
      5. Custom-prompt mode rules (default mode "ShopMartify").
      6. Translate mode — last, so the reviewed/typed text is the
         translation.

    The ``dictionary`` / ``mode_store`` / ``translator`` args are
    injection points for tests; normally the lazy getters are used.
    """
    if not text:
        return text, False
    cfg = cfg or load_config()

    # 1. Spreadsheet commands (raw transcript).
    if cfg.spreadsheet_mode == "auto":
        try:
            from features.spreadsheet import (
                SpreadsheetMode, is_spreadsheet_foreground)
            if is_spreadsheet_foreground():
                if SpreadsheetMode(
                        on_action=_execute_spreadsheet_action).handle(text):
                    log.info("Spreadsheet command consumed: %r", text)
                    return text, True
        except Exception as exc:
            log.debug("Spreadsheet handling skipped: %s", exc)

    # 2. Spelling.
    if cfg.spelling_enabled:
        try:
            from features.spelling import spell_and_learn
            d = dictionary if dictionary is not None else get_dictionary(cfg)
            spelled = spell_and_learn(text, d)
            if spelled:
                text = spelled
        except Exception as exc:
            log.debug("Spelling skipped: %s", exc)

    # 3. Dictionary hotwords.
    if cfg.dictionary_enabled:
        try:
            d = dictionary if dictionary is not None else get_dictionary(cfg)
            if d is not None:
                text = d.apply_hotwords(text)
        except Exception as exc:
            log.debug("Hotwords skipped: %s", exc)

    # 4. On-screen context (opt-in).
    if cfg.screen_context_enabled:
        try:
            from features.context import ScreenContext
            text = ScreenContext(enabled=True).bias(text)
        except Exception as exc:
            log.info("Screen context skipped: %s", exc)

    # 5. Custom-prompt mode rules.
    try:
        from features.modes import apply_prompt_rules
        store = mode_store if mode_store is not None else get_mode_store(cfg)
        if store is not None:
            text = apply_prompt_rules(text, store.mode_for_app(_foreground_exe()))
    except Exception as exc:
        log.debug("Mode rules skipped: %s", exc)

    # 6. Translate mode.
    if cfg.translate_mode in ("bn-en", "en-bn"):
        try:
            tr = translator if translator is not None else get_translator(cfg)
            if tr is not None:
                text = (tr.translate_bn_en(text)
                        if cfg.translate_mode == "bn-en"
                        else tr.translate_en_bn(text))
        except Exception as exc:
            log.warning("Translate failed, keeping original text: %s", exc)

    return text, False


class _TyperAdapter:
    """Contract-shaped wrapper around the vk_typing module functions."""

    def __init__(self, module):
        self._m = module

    def type_text(self, text: str) -> None:
        self._m.type_text(text)

    def paste_text(self, text: str) -> None:
        self._m.paste_text(text)

    def convert_for_target(self, text: str, target: str) -> str:
        return self._m.convert_for_target(text, target)


def _app_base_dir() -> Path:
    """Exe dir when frozen (PyInstaller onedir), else the source app dir."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _APP_DIR


# Build-9: the full Qwen snapshot — a dir missing tokenizer.json /
# tokenizer_config.json / processor_config.json / generation_config.json
# / chat_template.jinja fails at AutoProcessor.from_pretrained, so
# checking only config.json + model.safetensors (build-8) hid a
# partial extraction behind a green "Models: ready" line.
_QWEN_REQUIRED_FILES = (
    "config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "processor_config.json",
    "generation_config.json",
    "chat_template.jinja",
)


def _is_qwen_dir(path: Path) -> bool:
    return path.is_dir() and all(
        (path / name).is_file() for name in _QWEN_REQUIRED_FILES
    )


def _is_ct2_dir(path: Path) -> bool:
    return path.is_dir() and (path / "model.bin").is_file()


def resolve_bundled_models(config, base: Path | None = None) -> dict:
    """Fill empty (or stale) model paths from models bundled next to the app.

    Why this exists (2026-11-28, first .exe build): the PyInstaller spec
    bundles ``models/`` next to VoiceKeyboard.exe, but nothing ever told
    the app to look there — config paths default to "" and Settings only
    exposes the V5 ``model_path`` field, so a shipped .exe would find no
    engine at all. This fills each empty/stale path from the bundled
    layout (``<exe-dir>/models/qwen3-asr-bn``,
    ``<exe-dir>/models/distil-small-en``, ``<exe-dir>/models/ct2-model``,
    VAD ``<exe-dir>/_internal/capture/models/silero_vad.onnx`` or
    ``<exe-dir>/capture/models/silero_vad.onnx``) and saves the config,
    so later ``load_config()`` calls (e.g. in ``get_engine()``) see them.
    A path the user set by hand is never overwritten while it still
    points at a valid model dir; a stale one is re-resolved, not kept.
    Returns the {key: path} changes made (empty when nothing changed).
    ``base`` is only for tests — callers pass nothing.
    """
    root = Path(base) if base is not None else _app_base_dir()
    candidates = {
        # key -> (candidate path, validator)
        "qwen_model_path": (root / "models" / "qwen3-asr-bn", _is_qwen_dir),
        "english_model_path": (root / "models" / "distil-small-en", _is_ct2_dir),
        "model_path": (root / "models" / "ct2-model", _is_ct2_dir),
    }
    vad_candidates = [
        root / "_internal" / "capture" / "models" / "silero_vad.onnx",
        root / "capture" / "models" / "silero_vad.onnx",
    ]
    changes: dict = {}
    updates: dict = {}
    for key, (cand, valid) in candidates.items():
        current = str(getattr(config, key, "") or "")
        if current and valid(Path(current)):
            continue  # user-set and still valid — never touch it
        if valid(cand):
            updates[key] = str(cand)
            changes[key] = str(cand)
    current_vad = str(getattr(config, "vad_model_path", "") or "")
    if not (current_vad and Path(current_vad).is_file()):
        for cand in vad_candidates:
            if cand.is_file():
                updates["vad_model_path"] = str(cand)
                changes["vad_model_path"] = str(cand)
                break
    if updates:
        config.update(updates)
        try:
            config.save()
        except Exception as exc:  # noqa: BLE001 - a read-only config dir
            # must not kill the tray; the in-memory values still apply
            # for this run.
            log.warning("Could not save resolved model paths: %s", exc)
        log.info("Resolved bundled model paths: %s", changes)
    return changes


def get_engine():
    """Lazily build the engine via the factory; None (with a log line) if unavailable.

    The factory picks the engine per language from config (Bengali ->
    Qwen3-ASR, English -> Distil-Whisper distil-small.en) and falls back to the
    V5 placeholder when the selected engine cannot load.
    Build-9: failures are logged with the FULL traceback (log.exception,
    not a one-liner) into the file log, and the one-line reason is kept
    in _engine_error so the startup check can show it in the window.
    """
    global _engine, _engine_error
    if _engine is not None:
        return _engine
    with _engine_lock:
        if _engine is not None:
            return _engine
        try:
            from engine.factory import build_engine
        except Exception as exc:  # missing dep must not kill the tray
            _engine_error = f"engine factory failed to load: {exc}"
            log.warning("Engine factory failed to load: %s", exc)
            return None
        cfg = load_config()
        try:
            _engine = build_engine(cfg)
        except Exception as exc:  # no engine at all must not kill the tray
            _engine_error = f"engine failed to start: {exc}"
            log.exception("Engine failed to start: %s", exc)
            return None
        _engine_error = None
        return _engine


def get_typer():
    """Lazily build the Typer adapter; None (with a log line) if unavailable."""
    global _typer
    if _typer is not None:
        return _typer
    try:
        import vk_typing as _vk_typing
    except Exception as exc:
        log.error("Typer failed to load: %s", exc)
        return None
    _typer = _TyperAdapter(_vk_typing)
    return _typer


# -- dictation flow (Milestone 1: live mic + Silero VAD wired) --------

def transcribe_audio_file(wav_path: str, cfg=None) -> str | None:
    """Transcribe a recorded wav file. None if the engine is unavailable.

    Wave 4 #3 (quiet mode): when ``quiet_mode`` is on, the file's PCM
    is amplified first (capture/quiet_mode) and the amplified temp file
    is transcribed; any failure falls back to the original file. Live
    frames get the same treatment in the Milestone 1 capture path.
    """
    engine = get_engine()
    if engine is None:
        return None
    cfg = cfg or load_config()
    path = wav_path
    tmp_path = None
    if cfg.quiet_mode:
        try:
            import tempfile
            import wave

            from capture.quiet_mode import (
                QuietModeConfig, apply_quiet_mode)
            with wave.open(wav_path, "rb") as w:
                params = w.getparams()
                frames = w.readframes(w.getnframes())
            if params.sampwidth == 2:  # PCM16 only
                out = apply_quiet_mode(frames, QuietModeConfig(
                    gain_db=cfg.quiet_gain_db,
                    vad_threshold_dbfs=cfg.quiet_vad_threshold_dbfs,
                    noise_suppression=cfg.quiet_noise_suppression))
                fd, tmp_path = tempfile.mkstemp(suffix=".wav")
                import os
                os.close(fd)  # close before wave writes (Windows locks it)
                with wave.open(tmp_path, "wb") as w:
                    w.setparams(params)
                    w.writeframes(out)
                path = tmp_path
        except Exception as exc:
            log.warning("Quiet-mode gain failed, transcribing original: %s",
                        exc)
            path = wav_path
            tmp_path = None
    try:
        return engine.transcribe_file(path)
    finally:
        if tmp_path:
            try:
                import os
                os.remove(tmp_path)
            except OSError:
                pass


def on_transcript_ready(text: str, tray: TrayApp, target: str | None = None) -> None:
    """Show the review dialog for *text*; Type -> Typer, Discard -> drop.

    The text first runs through ``process_transcript`` (Wave 4: the
    spreadsheet command check can consume it entirely — then nothing
    is shown and the turn ends). When typing is blocked because the
    target window is elevated (UIPI), the DictationBox opens instead
    (Wave 4 #10): its Transfer button pastes via the clipboard, which
    works where keystrokes cannot.

    ``target``: None = auto-detect the foreground app at type time
    (desktop -> SutonnyMJ, browser/terminal -> Unicode); "desktop" /
    "browser" forces one. The default used to be "desktop", which
    forced SutonnyMJ even in a browser — fixed 2026-11-28 (any-app
    audit): None is the correct default.

    Focus safety (fixed 2026-11-28): ReviewDialog emits type_requested
    BEFORE it closes, so typing immediately would land in the dialog
    itself (it still has focus). The actual typing is therefore
    deferred with QTimer.singleShot until after the dialog closes and
    focus returns to the target app. The foreground window is also
    captured here, before the dialog opens, and safe_type() refuses
    to type if the user switched to a different window mid-review.
    """
    text, consumed = process_transcript(text)
    if not consumed and text.strip():
        _last_typed["text"] = text.strip()
    if consumed:
        tray.set_status("idle")
        log.info("Transcript was a spreadsheet command; nothing to type.")
        return

    typer = get_typer()
    if typer is None:
        tray.set_status("error", "Typer not available")
        log.error("Transcript ready but Typer is unavailable; text dropped: %r", text)
        return

    try:
        from vk_typing import get_foreground_hwnd
        expected_hwnd = get_foreground_hwnd()
    except Exception:
        expected_hwnd = None

    box_state = {"shown": False}

    def _open_dictation_box(edited: str) -> None:
        """Wave 4 #10: floating editor + clipboard Transfer for stubborn fields."""
        box_state["shown"] = True
        try:
            from ui.dictation_box import DictationBox
        except Exception as exc:
            log.error("DictationBox unavailable: %s", exc)
            tray.set_status("error", "Typing blocked (admin window)")
            return
        box = DictationBox(edited)

        def _box_type(t: str) -> None:
            _run(t, allow_box=False)

        def _box_transfer(t: str) -> None:
            try:
                typer.paste_text(t)
                tray.set_status("idle")
                log.info("DictationBox transferred (paste): %r", t[:80])
            except Exception as exc:
                tray.set_status("error", "Transfer failed")
                log.error("DictationBox transfer failed: %s", exc)

        box.type_requested.connect(_box_type)
        box.transfer_requested.connect(_box_transfer)
        box.discard_requested.connect(
            lambda: log.info("DictationBox discarded by user"))
        box.show()

    def _do_type(edited: str) -> None:
        _run(edited, allow_box=True)

    def _run(edited: str, allow_box: bool) -> None:
        def _inner() -> None:
            try:
                from vk_typing import safe_type
            except Exception as exc:
                tray.set_status("error", "Typer not available")
                log.error("safe_type unavailable: %s", exc)
                return
            cfg = load_config()
            font_mode = cfg.effective_font_mode(_detected_caret_font(cfg))
            result = safe_type(
                edited, target=target,
                expected_hwnd=(expected_hwnd
                               if load_config().review_before_type else None),
                password_guard=cfg.password_guard,
                paste_long_text=cfg.paste_long_text,
                long_text_threshold=cfg.long_text_threshold,
                app_profiles=cfg.app_profiles, font_mode=font_mode)
            status = result["status"]
            if status in ("typed", "pasted"):
                _last_typed["text"] = edited.strip()
                _last_typed["font_mode"] = font_mode
                tray.set_status("idle")
                if cfg.bn_check_auto and cfg.bn_check_enabled:
                    QTimer.singleShot(
                        400, lambda: open_bn_check(
                            tray, only_if_issues=True))
                log.info("Typed (%s): %s", result["method"], result["detail"])
            elif status == "skipped-empty":
                tray.set_status("idle")
                log.info("Nothing to type (empty text).")
            elif status == "blocked-elevated" and allow_box \
                    and not box_state["shown"]:
                # UIPI blocks keystrokes into an admin window — offer
                # the DictationBox (paste) instead of just failing.
                log.warning("Typing blocked (elevated window); "
                            "opening DictationBox.")
                _open_dictation_box(edited)
            else:
                # Blocked on purpose (password field / admin window /
                # focus changed): nothing was typed. Say so plainly.
                tray.set_status("error", result["detail"])
                log.warning("Typing blocked (%s): %s", status, result["detail"])
                try:
                    tray.show_warning("Talkvia did not type",
                                      result["detail"])
                except Exception:
                    pass
        # Defer past the dialog closing so focus is back on the target
        # app before any keystroke is sent (see docstring above).
        QTimer.singleShot(150, _inner)

    # Owner order 2026-12-16: ON = text types at the cursor directly.
    # The review dialog stole focus from the target app, so text never
    # landed there ("listening but no text"). Review is now opt-in
    # (Settings -> review_before_type, default off).
    if not load_config().review_before_type:
        _run(text if text.endswith((" ", "\n")) else text + " ",
             allow_box=True)
        return
    dlg = ReviewDialog(text)
    dlg.type_requested.connect(_do_type)
    dlg.discard_requested.connect(lambda: log.info("Transcript discarded by user"))
    dlg.show()


# -- hotkey --------------------------------------------------------------

def register_hotkey(hotkey: str, callback) -> bool:
    """Register the global hotkey if the `keyboard` lib is present.

    Returns False (no crash) when the library is missing — tray menu
    start/stop still works. `keyboard` needs admin on some Windows setups;
    failure to register is logged, never fatal.
    """
    try:
        import keyboard  # free: pip install keyboard
    except ImportError:
        log.warning("`keyboard` package not installed; hotkey %r inactive "
                    "(tray menu still works)", hotkey)
        return False
    try:
        keyboard.add_hotkey(hotkey, callback)
    except Exception as exc:
        log.warning("Could not register hotkey %r: %s", hotkey, exc)
        return False
    log.info("Hotkey registered: %s", hotkey)
    return True


def unregister_hotkeys() -> None:
    try:
        import keyboard
    except ImportError:
        return
    try:
        keyboard.unhook_all_hotkeys()
    except Exception:
        pass


# -- first-run font check -----------------------------------------------

def check_sutonny_font(tray: TrayApp) -> None:
    """First-run SutonnyMJ check (Windows only): warn, never block.

    Typing Bijoy codes renders as Bengali only if the SutonnyMJ font is
    installed on the PC. If the check positively says it is missing, log
    the install steps and show one tray balloon; the app keeps running
    and Unicode mode works without the font. Unknown (non-Windows, or
    the registry could not be read) stays silent — never warn on a
    guess. The font is NOT bundled (proprietary Bijoy font, no
    redistribution licence); the user installs it once, per-user.
    """
    try:
        from vk_typing.fonts import FONT_INSTALL_HELP, is_sutonny_installed
    except Exception as exc:
        log.debug("Font check unavailable: %s", exc)
        return
    try:
        installed = is_sutonny_installed()
    except Exception as exc:  # never let the check break startup
        log.debug("Font check failed: %s", exc)
        return
    if installed is False:
        log.warning("SutonnyMJ font not installed. %s", FONT_INSTALL_HELP)
        try:
            tray.show_warning(
                "SutonnyMJ font not installed",
                "Bengali text in SutonnyMJ mode will show as English "
                "letters until the font is installed. Unicode mode works "
                "now — see the log for the install steps.")
        except Exception:
            pass


# -- worker-thread results back to the GUI thread -----------------------

class _TranscriptEmitter(QObject):
    """Worker threads report finished transcriptions to the GUI thread.

    Transcription (Qwen RTF 3.6–5.5 on a weak CPU) must never run on
    the Qt GUI thread — it would freeze the tray for a minute. The
    worker threads below emit these signals instead; Qt delivers
    them queued, so the connected slots (ReviewDialog creation, tray
    status) always run on the GUI thread.
    """

    ready = Signal(str)   # transcript text -> on_transcript_ready
    segment = Signal(str)  # one continuous segment -> type at cursor now
    auto_stop = Signal()   # VAD/max-duration ended push-to-talk by itself
    bn_check = Signal()    # spell-check hotkey -> open panel (GUI thread)
    empty = Signal()      # nothing recorded / empty transcript
    error = Signal(str)   # plain error message for the tray


class _LevelEmitter(QObject):
    """Worker threads report live mic levels to the GUI thread.

    The recorder / continuous session call on_level(level) from the
    audio worker thread; Qt delivers the signal queued, so the main
    window's set_level always runs on the GUI thread.
    """

    level = Signal(float)  # 0.0-1.0 live mic level -> window level bar


class _EngineCheckEmitter(QObject):
    """Startup engine check reports back to the GUI thread (build-9).

    The check runs on a worker thread (model load takes ~10-20 s);
    Qt delivers the signal queued, so the main window's
    set_models_status always runs on the GUI thread.
    """

    done = Signal(bool, str)  # ok, one-line reason -> models status line


class _UpdateCheckEmitter(QObject):
    """Background update check reports back to the GUI thread (build-9).

    The check runs on a worker thread (network fetch, seconds);
    Qt delivers the signals queued, so the main window's update
    note always changes on the GUI thread. Silence is normal:
    no signal means nothing to say (up to date, models complete).
    """

    update_available = Signal(str)  # newer tag -> update note + button
    models_broken = Signal(str)  # missing files -> repair note + button


# -- app -----------------------------------------------------------------

_single_instance_mutex = None


def _ensure_single_instance() -> bool:
    """Windows-only single-instance guard (build-8).

    A second launch (e.g. double-clicking the exe again while the app
    is already in the tray) must not start a second copy: on 2026-11-28
    four VoiceKeyboard processes ran at once. The first instance holds
    a named mutex for the life of the process; a later instance sees
    ERROR_ALREADY_EXISTS and reports False. No-op on Linux/macOS (the
    test rigs run there) and when pywin32 is missing - the tray still
    starts. Returns True when this instance may continue.
    """
    global _single_instance_mutex
    if sys.platform != "win32":
        return True
    try:
        import win32api
        import win32event
        import winerror
    except Exception as exc:
        log.debug("pywin32 unavailable; single-instance guard off: %s", exc)
        return True
    try:
        mutex = win32event.CreateMutex(
            None, False, "VoiceKeyboardSingleInstance")
    except Exception as exc:
        log.warning("Single-instance mutex failed: %s", exc)
        return True
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        return False
    # Hold the handle for the life of the process: closing it frees it.
    _single_instance_mutex = mutex
    return True


def _run_engine_smoke_test(args: list[str]) -> int:
    """--engine-smoke-test [wav] [qwen_dir] [distil_dir] (build-9).

    CI-only check for the FROZEN exe (never the venv): construct
    QwenEngine + the Distil faster-whisper Engine from the bundled
    models and transcribe one wav with each; exit 0 only when BOTH
    return non-empty text. This is the step that would have caught
    the 2026-11-29 "No speech engine loaded" failure before it
    shipped: no CI step had ever imported torch / transformers /
    faster-whisper from the frozen bundle — the first attempt happened
    on the owner's PC at dictation-stop time.

    The wav is the in-repo SYNTHETIC English sample
    (engine/english-sample-16k.wav, Chatterbox TTS, no person's
    voice): the 5-sentence Bengali test wav is the owner's own voice
    and must never be committed to the public repo. Qwen runs with
    language="English" on it; the frozen import / load / inference
    path exercised is identical — only the chat-template prefix
    string differs. Prints ENGINE-SMOKE-TEST-OK / FAILED and the
    full traceback on failure. No Qt, no mic. Returns the exit code.

    DIAGNOSABILITY (build-9 run 46272075786): the frozen exe is
    windowed (console=False), and CI launches it via `start /wait`,
    so its stdout -- including the traceback -- vanishes; the run
    failed with exit 1 and the log held NO exception at all
    ("Traceback" 0/0). So every line is ALSO written to
    engine-smoke-test-result.txt next to the wav, and the bat types
    that file into the CI log after the run. The file, not stdout,
    is the record of what happened.
    """
    import traceback

    base = _app_base_dir()
    wav = Path(args[0]) if len(args) > 0 else base / "engine-smoke-test.wav"
    qwen_dir = (Path(args[1]) if len(args) > 1
                else base / "models" / "qwen3-asr-bn")
    distil_dir = (Path(args[2]) if len(args) > 2
                  else base / "models" / "distil-small-en")
    result_path = wav.with_name("engine-smoke-test-result.txt")
    lines: list[str] = []

    # Write each line to the result file IMMEDIATELY (round 32e):
    # a hard native crash / OOM kill during torch import or
    # inference never reaches finish(), and build 51550177997
    # failed both attempts with NO result file at all, so the log
    # could not even say how far the exe got. The first emit
    # truncates any stale file from a previous attempt.
    started = False

    def emit(msg: str) -> None:
        nonlocal started
        print(msg, flush=True)
        lines.append(msg)
        try:
            with result_path.open("a" if started else "w",
                                  encoding="utf-8") as fh:
                fh.write(msg + "\n")
                fh.flush()
            started = True
        except Exception:
            pass

    def finish(code: int) -> int:
        return code

    emit(f"ENGINE-SMOKE-TEST wav={wav} qwen={qwen_dir} "
         f"distil={distil_dir}")
    try:
        from engine.qwen_engine import QwenEngine

        from engine import Engine

        emit("ENGINE-SMOKE-TEST loading qwen")
        qwen = QwenEngine(model_path=str(qwen_dir), language="English")
        text_qwen = (qwen.transcribe_file(str(wav)) or "").strip()
        emit(f"ENGINE-SMOKE-TEST qwen ({qwen._dtype_used}): "
             f"{len(text_qwen)} chars: {text_qwen[:120]!r}")
        if not text_qwen:
            emit("ENGINE-SMOKE-TEST-FAILED: Qwen returned empty text")
            return finish(1)
        emit("ENGINE-SMOKE-TEST loading distil")
        distil = Engine(model_path=str(distil_dir), language="en")
        text_distil = (distil.transcribe_file(str(wav)) or "").strip()
        emit(f"ENGINE-SMOKE-TEST distil: {len(text_distil)} chars: "
             f"{text_distil[:120]!r}")
        if not text_distil:
            emit("ENGINE-SMOKE-TEST-FAILED: Distil returned empty text")
            return finish(1)
    except Exception:
        emit(traceback.format_exc())
        log.exception("ENGINE-SMOKE-TEST-FAILED")
        emit("ENGINE-SMOKE-TEST-FAILED (see traceback above)")
        return finish(1)
    emit("ENGINE-SMOKE-TEST-OK")
    return finish(0)


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv)
    if "--type-test" in args:
        # Laptop proof path: type the given text at the cursor after a
        # short delay (focus the target app meanwhile), then exit.
        import time as _time
        rest = args[args.index("--type-test") + 1:]
        delay = 3.0
        if rest and rest[0].replace(".", "", 1).isdigit():
            delay = float(rest[0]); rest = rest[1:]
        _time.sleep(delay)
        from vk_typing import safe_type
        cfg = load_config()
        result = safe_type(" ".join(rest) or "Talkvia test", app_profiles=cfg.app_profiles, font_mode=cfg.effective_font_mode())
        print("TYPE-TEST", result, flush=True)
        return 0 if result["status"] in ("typed", "pasted") else 1
    if "--engine-smoke-test" in args:
        # Build-9: frozen-exe engine check (CI) — before QApplication,
        # so it also works headless; no Qt, no mic, no tray.
        rest = args[args.index("--engine-smoke-test") + 1:]
        return _run_engine_smoke_test(rest)
    app = QApplication(argv or sys.argv)
    app.setApplicationName("Talkvia")
    try:
        from ui.icon_data import app_icon
        app.setWindowIcon(app_icon())
    except Exception:
        pass
    app.setQuitOnLastWindowClosed(False)  # tray app: closing windows != quit

    if "--smoke-test" in (argv or sys.argv):
        # Frozen-exe smoke test (CI, build-6): Qt imported and a
        # QApplication was created, so the bundle is complete. Exit at
        # once - no tray, no engines, no mic. Exit code 0 is the pass.
        print("SMOKE-TEST-OK")
        return 0

    config = load_config()
    # First run from a shipped .exe: point empty model paths at the
    # models bundled next to the exe (see resolve_bundled_models).
    resolve_bundled_models(config)
    tray = TrayApp(config)
    tray.show()
    if not _ensure_single_instance():
        # A copy is already running in the tray - tell the user and quit.
        # The balloon needs a moment to render, so quit on a timer.
        tray.show_warning("Talkvia", "Talkvia already running")
        QTimer.singleShot(4000, app.quit)
        return app.exec()
    check_sutonny_font(tray)

    # Build-8: the main window opens on every launch so the user can
    # SEE the app is running. Closing it only hides it to the tray.
    window = MainWindow(config)
    level_emitter = _LevelEmitter()
    level_emitter.level.connect(window.set_level)
    tray.status_changed.connect(window.set_status)
    tray.dictating_changed.connect(window.set_dictating)
    mic_ok = _mic_present()
    window.set_mic_status(
        mic_ok,
        "ready" if mic_ok
        else "not found — check the mic is connected and allowed")
    qwen_ok = bool(config.qwen_model_path) and _is_qwen_dir(
        Path(config.qwen_model_path))
    distil_ok = bool(config.english_model_path) and _is_ct2_dir(
        Path(config.english_model_path))
    if qwen_ok and distil_ok:
        window.set_models_status(True, "ready: Bengali + English")
    elif qwen_ok:
        window.set_models_status(
            False, "Bengali ready, English missing — run the installer")
    elif distil_ok:
        window.set_models_status(
            False, "English ready, Bengali missing — run the installer")
    else:
        window.set_models_status(
            False, "missing — run the installer again")
    # Owner order 2026-12-16: the small side widget is the primary
    # surface — Talkvia opens as the widget only; the full window opens
    # from the widget expand button, never required for ON/OFF.
    window.hide()
    tray.show_info("Talkvia",
                   "Talkvia পাশে ছোট হয়ে আছে — ON চাপলেই লেখা শুরু")

    # Build-9 fail-fast engine check: the engine loads LAZILY at the
    # first transcription, so a broken engine used to hide behind the
    # green "Models: ready" line until the user had already dictated
    # (2026-11-29). A worker thread loads it once at startup; the
    # result replaces the models line with the REAL state — red
    # "engine failed: <reason>" when it fails — before any recording.
    # Qt queued signal: the slot runs on the GUI thread.
    engine_check = _EngineCheckEmitter()

    def _on_engine_checked(ok: bool, reason: str) -> None:
        if ok:
            window.set_models_status(
                True, "ready: Bengali + English (engine loaded)")
        else:
            window.set_models_status(
                False, f"engine failed: {reason[:100]}")
            log.error("Startup engine check failed: %s", reason)

    engine_check.done.connect(_on_engine_checked)

    def _startup_engine_check() -> None:
        eng = get_engine()
        if eng is not None:
            engine_check.done.emit(True, "")
        else:
            engine_check.done.emit(
                False,
                _engine_error or "unknown error — see voicekeyboard.log")

    threading.Thread(target=_startup_engine_check, daemon=True).start()

    # Background update check + AUTO-UPDATE (owner, 2026-12-12:
    # "when a new version comes, Mim must never uninstall/reinstall").
    # The shortcut opens the app directly (Chrome-style launch); a
    # worker thread asks GitHub for the newest release tag. When a
    # newer version exists (or a model file is missing), Talkvia
    # applies it ITSELF: after a short delay, once the user is not
    # dictating, it launches the installer copy in --auto-update
    # mode (silent: downloads only what changed, models/settings
    # kept, replaces files, relaunches Talkvia) and quits. Opening is
    # never blocked; a failed download changes nothing and the next
    # launch retries. The note + button remain as a manual fallback.
    update_check_emitter = _UpdateCheckEmitter()
    _auto_update = {"pending": False, "tries": 0}

    def _launch_installer(auto: bool) -> bool:
        setup = _app_base_dir() / "VoiceKeyboard-Setup.exe"
        if not setup.is_file():
            log.warning("Auto-update: %s missing; leaving note only.",
                        setup)
            return False
        try:
            kwargs: dict = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = subprocess.DETACHED_PROCESS
            args = [str(setup)] + (["--auto-update"] if auto else [])
            subprocess.Popen(args, **kwargs)
        except Exception as exc:
            log.warning("Could not launch installer: %s", exc)
            return False
        log.info("Launching installer (%s); quitting app.",
                 "auto-update" if auto else "manual")
        app.quit()
        return True

    def _try_auto_update() -> None:
        if not _auto_update["pending"]:
            return
        if getattr(window, "dictating", False):
            _auto_update["tries"] += 1
            if _auto_update["tries"] <= 60:  # retry ~30 min max
                QTimer.singleShot(30_000, _try_auto_update)
            return
        _auto_update["pending"] = False
        _launch_installer(auto=True)

    def _on_update_available(tag: str) -> None:
        window.show_update_available(tag)
        _auto_update["pending"] = True
        _auto_update["tries"] = 0
        QTimer.singleShot(45_000, _try_auto_update)

    def _on_models_broken(detail: str) -> None:
        window.show_models_broken(detail)
        _auto_update["pending"] = True
        _auto_update["tries"] = 0
        QTimer.singleShot(45_000, _try_auto_update)

    update_check_emitter.update_available.connect(_on_update_available)
    update_check_emitter.models_broken.connect(_on_models_broken)

    def _startup_update_check() -> None:
        try:
            from update_check import check as _check_updates
        except Exception as exc:
            log.debug("Update check unavailable: %s", exc)
            return
        try:
            result = _check_updates(_app_base_dir())
        except Exception as exc:  # never let the check kill the app
            log.debug("Update check failed: %s", exc)
            return
        if result["kind"] == "broken":
            update_check_emitter.models_broken.emit(result["detail"])
        elif result["kind"] == "update":
            update_check_emitter.update_available.emit(result["detail"])
        else:
            log.info("Update check: up to date (%s), models complete.",
                     result["installed"])

    threading.Thread(target=_startup_update_check, daemon=True).start()
    # Re-check every 6 hours while Talkvia stays open, so a version
    # released mid-day also lands by itself.
    _update_recheck = QTimer()
    _update_recheck.setInterval(6 * 60 * 60 * 1000)
    _update_recheck.timeout.connect(
        lambda: threading.Thread(target=_startup_update_check,
                                 daemon=True).start())
    _update_recheck.start()

    def _on_update_requested() -> None:
        """Update / Repair button: launch the installer, then quit.

        The installer (Setup.exe, copied into the install dir) does
        the download + install; the app quits first so its files can
        be replaced. If Setup.exe is not there (dev run from source),
        say so plainly instead of failing silently.
        """
        setup = _app_base_dir() / "VoiceKeyboard-Setup.exe"
        if not setup.is_file():
            window.show_models_broken(
                "Setup.exe পাওয়া যায়নি — GitHub থেকে নতুন Setup "
                "ডাউনলোড করো")
            log.warning("Update requested but %s is missing.", setup)
            return
        try:
            kwargs: dict = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = subprocess.DETACHED_PROCESS
            subprocess.Popen([str(setup)], **kwargs)
        except Exception as exc:
            window.show_models_broken(f"Setup.exe চালু হয়নি: {exc}")
            log.warning("Could not launch installer: %s", exc)
            return
        log.info("Launching installer for update/repair; quitting app.")
        app.quit()

    window.update_requested.connect(_on_update_requested)

    # Cross-thread handoff for finished transcriptions (see above).
    emitter = _TranscriptEmitter()
    emitter.ready.connect(lambda text: on_transcript_ready(text, tray))
    emitter.empty.connect(lambda: tray.set_status("idle"))
    emitter.error.connect(lambda msg: tray.set_status("error", msg))
    emitter.segment.connect(lambda text: on_transcript_ready(text, tray))

    # Floating side widget (owner order 2026-12-16): small ON/OFF pill
    # at the side of the screen, never steals focus from the target app.
    from ui.floating_widget import FloatingWidget
    widget = FloatingWidget()
    widget.place_at_side(config.widget_x if config.widget_x >= 0 else None,
                         config.widget_y if config.widget_y >= 0 else None)
    widget.show()
    level_emitter.level.connect(widget.set_level)
    emitter.segment.connect(widget.set_live_text)
    tray.dictating_changed.connect(widget.set_on)
    tray.status_changed.connect(
        lambda st, msg='': widget.set_status_text(
            ('⚠ ' + msg[:34]) if st == 'error' and msg else
            ('● Listening — বলুন' if st == 'listening' else 'Talkvia — OFF')))

    def _widget_moved(x: int, y: int) -> None:
        try:
            config.update({"widget_x": x, "widget_y": y})
            config.save()
        except Exception:
            pass
    widget.moved.connect(_widget_moved)
    widget.expand_requested.connect(
        lambda: (window.show(), window.raise_(), window.activateWindow()))

    state = {"dictating": False, "session": None, "recorder": None,
             "notes": {}}
    settings_win: SettingsWindow | None = None

    def _mic_unavailable(action: str) -> None:
        """Plain tray error when no microphone is available (M1)."""
        msg = f"No microphone available — {action} needs a mic."
        tray.set_status("error", msg)
        log.warning(msg)
        try:
            tray.show_warning("Talkvia — no microphone", msg)
        except Exception:
            pass

    def _finish_push_to_talk(recorder) -> None:
        """Worker thread: stop the recorder, transcribe, hand to GUI."""
        result = recorder.stop()
        if not result.pcm_bytes:
            log.info("Nothing recorded (silence only); nothing to type.")
            emitter.empty.emit()
            return
        engine = get_engine()
        if engine is None:
            emitter.error.emit("No speech engine loaded.")
            return
        try:
            text = (engine.transcribe_bytes(result.pcm_bytes) or "").strip()
        except Exception as exc:
            log.error("Transcription failed: %s", exc)
            emitter.error.emit("Transcription failed.")
            return
        log.info("Recorded %.1fs (%.1fs speech, stopped: %s).",
                 result.duration_s, result.speech_s, result.stopped_by)
        if text:
            emitter.ready.emit(text)
        else:
            emitter.empty.emit()

    def _finish_continuous(session) -> None:
        """Worker thread: stop the session, collect text, hand to GUI.

        FIX (M1): the Wave 4 stop path called
        ``session.transcript_text()`` — but transcript_text is a
        @property, not a method, so it raised TypeError and the text
        was lost. It also flushed the final segment (a transcription)
        on the GUI thread. Both are fixed here: property access, and
        the whole finish runs on this worker thread.
        """
        try:
            session.stop()  # flushes the final segment (transcribes it)
            session.join(timeout=30.0)
            text = session.transcript_text
        except Exception as exc:
            log.warning("Continuous session stop failed: %s", exc)
            text = ""
        # Segments were already typed at the cursor as they finished
        # (on_segment). Only in review mode is the whole text shown.
        if text and load_config().review_before_type:
            emitter.ready.emit(text)
        else:
            emitter.empty.emit()

    def start_dictation(force_continuous: bool = False) -> None:
        """Start recording (M1): live mic + Silero VAD.

        Push-to-talk (default): record until Stop (or VAD auto-stop
        after ``vad_auto_stop_silence_s`` of silence, when
        ``vad_auto_stop`` is on). Continuous: tap once, the session
        segments on pauses until Stop. Either way the audio is
        transcribed on a worker thread and the review dialog opens on
        the GUI thread — never pretend to record when the mic or the
        VAD is missing.
        """
        if state["dictating"]:
            return
        source = get_audio_source()
        if source is None:
            _mic_unavailable("dictation")
            return
        if force_continuous or config.dictation_mode == "continuous":
            vad = get_vad()
            if vad is None:
                try:
                    source.close()
                except Exception:
                    pass
                msg = ("Silero VAD unavailable — continuous dictation "
                       "needs it (check the VAD model file).")
                tray.set_status("error", msg)
                log.warning(msg)
                return
            session = _start_continuous_session(
                source, vad, tray, on_level=level_emitter.level.emit,
                on_segment=emitter.segment.emit)
            if session is None:
                try:
                    source.close()
                except Exception:
                    pass
                tray.set_status("error",
                                "Continuous dictation failed to start.")
                return
            state["session"] = session
            state["dictating"] = True
            tray.set_dictating(True)
            tray.set_status("listening")
            log.info("Dictation started (continuous, live mic + Silero VAD)")
            return
        # Push-to-talk: record now, transcribe on Stop.
        try:
            from capture.mic import PushToTalkRecorder
        except Exception as exc:
            log.error("Recorder unavailable: %s", exc)
            try:
                source.close()
            except Exception:
                pass
            tray.set_status("error", "Recorder unavailable.")
            return
        vad = get_vad() if config.vad_auto_stop else None
        if config.vad_auto_stop and vad is None:
            log.info("VAD unavailable — push-to-talk records until "
                     "manual Stop (no auto-stop this time).")
        recorder = PushToTalkRecorder(
            source, vad=vad,
            auto_stop_silence_s=(config.vad_auto_stop_silence_s
                                 if config.vad_auto_stop else None),
            on_level=level_emitter.level.emit,
            on_auto_stop=lambda _r: emitter.auto_stop.emit())
        recorder.start()
        state["recorder"] = recorder
        state["dictating"] = True
        tray.set_dictating(True)
        tray.set_status("listening")
        log.info("Dictation started (push-to-talk, live mic)")

    def stop_dictation() -> None:
        """Stop recording; transcription + review happen off the GUI thread."""
        if not state["dictating"]:
            return
        state["dictating"] = False
        tray.set_dictating(False)
        tray.set_status("idle")
        recorder = state.pop("recorder", None)
        session = state.pop("session", None)
        if recorder is not None:
            threading.Thread(target=_finish_push_to_talk,
                             args=(recorder,), daemon=True).start()
        elif session is not None:
            threading.Thread(target=_finish_continuous,
                             args=(session,), daemon=True).start()
        log.info("Dictation stopped")

    def toggle_dictation() -> None:
        stop_dictation() if state["dictating"] else start_dictation()

    def open_settings() -> None:
        nonlocal settings_win
        if settings_win is None:
            settings_win = SettingsWindow(config)
            settings_win.settings_saved.connect(
                lambda cfg: log.info("Settings saved to %s", cfg.path))
        settings_win.show()
        settings_win.raise_()
        settings_win.activateWindow()

    def _widget_toggle(on: bool) -> None:
        if on:
            window.hide()  # shrink to the side widget; cursor stays put
            # Owner 17:31: words must appear as he speaks. Bubble ON
            # is always continuous live segment typing, even if an old
            # saved config says push_to_talk.
            start_dictation(force_continuous=True)
        else:
            stop_dictation()
    widget.toggle_requested.connect(_widget_toggle)
    widget.settings_requested.connect(open_settings)
    widget.bn_check_requested.connect(lambda: open_bn_check(tray))
    widget.quit_requested.connect(app.quit)
    widget.set_language(config.language)
    widget.language_requested.connect(
        lambda lang: (config.update({"language": lang}), config.save(),
                      log.info("Language switched to %s", lang)))
    widget.set_font_mode(config.font_mode)
    widget.font_requested.connect(
        lambda mode: (config.update({"font_mode": mode}), config.save(),
                      log.info("Font switched to %s", mode)))
    emitter.auto_stop.connect(stop_dictation)
    tray.start_requested.connect(start_dictation)
    tray.stop_requested.connect(stop_dictation)
    tray.notes_requested.connect(
        lambda: start_meeting_notes(tray, state["notes"]))
    tray.notes_stop_requested.connect(
        lambda: stop_meeting_notes(tray, state["notes"]))
    tray.settings_requested.connect(open_settings)
    tray.font_toggled.connect(
        lambda mode: log.info("Font mode switched to %s", mode))
    tray.quit_requested.connect(app.quit)
    # Build-8: the main window drives the same actions as the tray.
    window.start_requested.connect(start_dictation)
    window.stop_requested.connect(stop_dictation)
    window.settings_requested.connect(open_settings)
    window.quit_requested.connect(app.quit)
    window.closed_to_tray.connect(
        lambda: tray.show_info(
            "Talkvia", "Talkvia ট্রে-তে চলছে"))

    # No admin rights are needed or used: if the hotkey cannot be
    # registered (e.g. the `keyboard` package is missing, or the hook
    # is refused), the tray menu still starts/stops dictation and the
    # failure is only a log line — never fatal, never a crash.
    emitter.bn_check.connect(lambda: open_bn_check(tray))
    if config.bn_check_hotkey and \
            config.bn_check_hotkey != config.hotkey:
        # Only when the owner set it in config/Settings — a second
        # global hotkey is never registered silently.
        register_hotkey(config.bn_check_hotkey, emitter.bn_check.emit)
    if not register_hotkey(config.hotkey, toggle_dictation):
        log.info("Running without a global hotkey (tray menu only). "
                 "No admin rights are needed or used by this app.")

    start_wake_hooks(config)
    log.info("VoiceKeyboard tray running. Status: idle.")
    rc = app.exec()
    stop_wake_hooks()
    unregister_hotkeys()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
