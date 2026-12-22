"""Self-test for the VoiceKeyboard UI track.

Run headless on this VM with the venv Python:
    QT_QPA_PLATFORM=offscreen ./venv/bin/python -m ui.self_test
(or: QT_QPA_PLATFORM=offscreen ./venv/bin/python ui/self_test.py)

Checks:
  1. Config save/load round-trip (isolated temp path via env override).
  2. Config validation rejects bad values.
  3. Offscreen QApplication: TrayApp constructs, all four statuses set
     without error, Start/Stop + font-toggle signals fire.
  4. SettingsWindow constructs, edits round-trip into Config.
  5. ReviewDialog: editable text, Type emits edited text, Discard emits.
  6. MainWindow (build-8): constructs, status/button sync, level bar,
     mic + models lines, close hides to tray (never quits).

Exits 0 on success, 1 on any failure. No window is ever shown on screen.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_DIR = HERE.parent

# MERGE NOTE (2026-11-27): the Typer package was renamed typing/ ->
# vk_typing/ during the merge, so it no longer shadows stdlib `typing`
# and no sys.path workaround is needed here.
sys.path.insert(0, str(APP_DIR))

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


def test_config() -> None:
    print("== config round-trip ==")
    from ui.config import Config, DEFAULTS, load_config

    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "config.json"
        cfg = Config(path)
        check("defaults match", cfg.to_dict() == DEFAULTS)
        cfg.update({
            "model_path": r"C:\models\whisper-small",
            "language": "bn",
            "font_mode": "sutonnymj",
            "engine": "online",
            "hotkey": "Ctrl+Shift+V",
            "vad_auto_stop": False,
            "phone_mic_enabled": True,
        })
        saved = cfg.save()
        check("save returns path", saved == path and path.exists())

        loaded = load_config(path)
        check("round-trip values", loaded.to_dict() == cfg.to_dict(),
              f"got {loaded.to_dict()}")

        # Corrupt file must not crash: defaults survive.
        path.write_text("{not json", encoding="utf-8")
        check("corrupt file -> defaults", load_config(path).to_dict() == DEFAULTS)

        # Unknown key ignored; bad value rejected.
        bad = Config(path)
        try:
            bad.update({"language": "xx"})
            check("bad language rejected", False, "no ValueError raised")
        except ValueError:
            check("bad language rejected", True)
        bad.update({"unknown_key": 1})
        check("unknown key ignored", "unknown_key" not in bad.to_dict())

        # Milestone 1 fields round-trip + validation.
        m1 = Config(path)
        m1.update({
            "vad_model_path": r"C:\models\silero_vad.onnx",
            "vad_threshold": 0.65,
            "vad_auto_stop_silence_s": 2.0,
            "mic_device": 1,
        })
        m1.save()
        reloaded_m1 = load_config(path)
        check("M1 config round-trip",
              reloaded_m1.vad_model_path == r"C:\models\silero_vad.onnx"
              and reloaded_m1.vad_threshold == 0.65
              and reloaded_m1.vad_auto_stop_silence_s == 2.0
              and reloaded_m1.mic_device == 1,
              str(reloaded_m1.to_dict()))
        for key, bad_value in (("vad_threshold", 1.5),
                               ("vad_threshold", -0.1),
                               ("vad_auto_stop_silence_s", 0.1),
                               ("vad_auto_stop_silence_s", 9.0),
                               ("mic_device", 1.5),
                               ("mic_device", ["usb mic"])):
            try:
                Config(path).update({key: bad_value})
                check(f"bad {key}={bad_value!r} rejected", False,
                      "no ValueError raised")
            except ValueError:
                check(f"bad {key}={bad_value!r} rejected", True)


def test_qt() -> None:
    print("== Qt offscreen UI ==")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)

    from ui.config import Config
    from ui.review import ReviewDialog
    from ui.settings import SettingsWindow
    from ui.tray import TrayApp, ensure_tray_available

    with tempfile.TemporaryDirectory() as td:
        cfg = Config(Path(td) / "config.json")

        # --- tray ---
        tray = TrayApp(cfg)
        check("tray constructs", tray is not None)
        print(f"  info  system tray available (offscreen): {ensure_tray_available()}")
        for status in ("idle", "listening", "typing", "error"):
            try:
                tray.set_status(status, "test" if status == "error" else "")
                check(f"status '{status}' sets", tray.status == status)
            except Exception as exc:  # noqa: BLE001
                check(f"status '{status}' sets", False, str(exc))
        try:
            tray.set_status("bogus")
            check("bad status rejected", False, "no ValueError")
        except ValueError:
            check("bad status rejected", True)

        seen: dict = {}

        tray.start_requested.connect(lambda: seen.update(start=True))
        tray.stop_requested.connect(lambda: seen.update(stop=True))
        tray.set_dictating(False)
        tray.toggle_action.trigger()
        check("Start dictation signal fires", seen.get("start") is True)
        tray.set_dictating(True)
        tray.toggle_action.trigger()
        check("Stop dictation signal fires", seen.get("stop") is True)

        tray.font_toggled.connect(lambda m: seen.update(font=m))
        tray.font_action.trigger()
        check("font toggle emits sutonnymj",
              seen.get("font") == "sutonnymj" and cfg.font_mode == "sutonnymj",
              str(seen))
        tray.font_action.trigger()
        check("font toggle emits unicode",
              seen.get("font") == "unicode" and cfg.font_mode == "unicode",
              str(seen))

        # Milestone 1: meeting-notes stop action (disabled until recording).
        check("notes stop action starts disabled",
              tray.notes_stop_action.isEnabled() is False)
        tray.set_notes_recording(True)
        check("set_notes_recording(True) enables stop action",
              tray.notes_stop_action.isEnabled() is True)
        tray.notes_stop_requested.connect(
            lambda: seen.update(notes_stop=True))
        tray.notes_stop_action.trigger()
        check("notes stop signal fires", seen.get("notes_stop") is True)
        tray.set_notes_recording(False)
        check("set_notes_recording(False) disables stop action",
              tray.notes_stop_action.isEnabled() is False)

        # --- main window (build-8) ---
        from ui.main_window import MainWindow
        mwin = MainWindow(cfg)
        check("main window constructs", mwin is not None)
        check("window title is Lingvox",
              mwin.windowTitle() == "Lingvox — Voice Typing & Grammar Checker")
        check("window starts Ready, not dictating",
              mwin.status == "idle" and mwin.dictating is False
              and mwin.status_label.text() == "Ready"
              and mwin.action_button.text() == "Start dictation")
        seen_win: dict = {}
        mwin.start_requested.connect(lambda: seen_win.update(start=True))
        mwin.stop_requested.connect(lambda: seen_win.update(stop=True))
        mwin.action_button.click()
        check("Start button emits start_requested",
              seen_win.get("start") is True)
        mwin.set_dictating(True)
        check("set_dictating(True) switches button to Stop",
              mwin.action_button.text() == "Stop dictation")
        mwin.action_button.click()
        check("Stop button emits stop_requested",
              seen_win.get("stop") is True)
        mwin.set_dictating(False)
        mwin.set_status("listening")
        check("listening status shows + starts elapsed timer",
              mwin.status_label.text() == "Listening…"
              and mwin._elapsed_timer.isActive())
        mwin.set_level(0.5)
        check("set_level(0.5) moves the bar to 50",
              mwin.level_bar.value() == 50)
        mwin.set_level(2.0)
        check("set_level clamps above 1.0 to 100",
              mwin.level_bar.value() == 100)
        mwin.set_status("error", "test boom")
        check("error status shows the message",
              mwin.status_label.text() == "Error: test boom")
        try:
            mwin.set_status("bogus")
            check("bad window status rejected", False, "no ValueError")
        except ValueError:
            check("bad window status rejected", True)
        mwin.set_mic_status(False, "not found")
        check("mic line shows a warning when no mic",
              "not found" in mwin.mic_label.text()
              and "✗" in mwin.mic_label.text())
        mwin.set_models_status(True, "ready: Bengali + English")
        check("models line shows ready",
              "ready" in mwin.models_label.text()
              and "✓" in mwin.models_label.text())
        # --- update / repair note (build-9, Chrome-style launch) ---
        check("update note hidden by default",
              mwin._update_row.isHidden())
        mwin.show_update_available("build-9")
        check("update note shows for a newer release",
              mwin._update_row.isHidden() is False
              and "নতুন ভার্সন" in mwin.update_label.text()
              and "নিজে থেকে বসছে" in mwin.update_label.text()
              and "build-9" in mwin.update_label.text()
              and mwin.update_button.text() == "Update")
        seen_upd: dict = {}
        mwin.update_requested.connect(lambda: seen_upd.update(yes=True))
        mwin.update_button.click()
        check("Update button emits update_requested",
              seen_upd.get("yes") is True)
        mwin.show_models_broken("models/qwen3-asr-bn/tokenizer.json")
        check("repair note names the missing file",
              mwin._update_row.isHidden() is False
              and "মডেল অসম্পূর্ণ" in mwin.update_label.text()
              and "tokenizer.json" in mwin.update_label.text()
              and mwin.update_button.text() == "Repair")
        mwin.clear_update_note()
        check("clear_update_note hides the row again",
              mwin._update_row.isHidden())
        mwin.set_status("idle")
        check("back to idle stops the elapsed timer",
              mwin._elapsed_timer.isActive() is False)
        # Close hides to tray, never quits.
        mwin.show()
        closed: dict = {}
        mwin.closed_to_tray.connect(lambda: closed.update(yes=True))
        mwin.close()
        from PySide6.QtWidgets import QApplication as _QApp
        check("close hides the window to tray (not quit)",
              mwin.isHidden() and closed.get("yes") is True
              and _QApp.instance() is not None)

        # --- floating bubble (2026-12-16 recorder-style bubble) ---
        from ui.floating_widget import FloatingWidget
        from PySide6.QtCore import Qt as _Qt
        fw = FloatingWidget()
        check("floating bubble starts OFF", fw.is_on is False
              and fw._timer_text() == "OFF" and fw.width() <= 72)
        check("floating bubble never takes focus",
              bool(fw.windowFlags() & _Qt.WindowType.WindowDoesNotAcceptFocus))
        toggled: dict = {}
        fw.toggle_requested.connect(lambda on: toggled.update(on=on))
        fw.toggle_requested.emit(not fw.is_on)  # tap path
        check("bubble tap requests ON", toggled.get("on") is True)
        fw.set_on(True)
        check("bubble ON shows timer",
              fw.is_on and ":" in fw._timer_text())
        fw.set_level(0.8)
        check("bubble level accepted while ON", fw._level == 0.8)
        fw.set_on(False)
        check("bubble OFF again", fw._timer_text() == "OFF")

        # --- settings ---
        win = SettingsWindow(cfg)
        check("settings window constructs", win is not None)
        win.language_combo.setCurrentIndex(0)  # Bengali
        win.font_combo.setCurrentIndex(1)      # SutonnyMJ
        win.hotkey_edit.setText("Ctrl+Alt+K")
        win.vad_check.setChecked(False)
        win.phone_check.setChecked(True)
        # Milestone 1 controls.
        win.mic_edit.setText("2")
        win.vad_threshold_spin.setValue(0.65)
        win._on_save()
        check("settings save persists",
              cfg.language == "bn" and cfg.font_mode == "sutonnymj"
              and cfg.hotkey == "Ctrl+Alt+K" and cfg.vad_auto_stop is False
              and cfg.phone_mic_enabled is True
              and cfg.mic_device == 2 and cfg.vad_threshold == 0.65,
              str(cfg.to_dict()))
        reloaded = Config(Path(td) / "config.json").load()
        check("settings saved to disk", reloaded.hotkey == "Ctrl+Alt+K")

        # --- review dialog ---
        dlg = ReviewDialog("আমি ভালো আছি")
        check("review dialog constructs", dlg.text() == "আমি ভালো আছি")
        dlg.editor.setPlainText("আমি ভালো আছি।")  # manual edit (hard req.)
        typed: dict = {}
        discarded: dict = {}
        dlg.type_requested.connect(lambda t: typed.update(text=t))
        dlg.discard_requested.connect(lambda: discarded.update(yes=True))
        dlg.type_btn.click()
        check("Type emits edited text", typed.get("text") == "আমি ভালো আছি।",
              str(typed))

        dlg2 = ReviewDialog("throw this away")
        dlg2.discard_requested.connect(lambda: discarded.update(yes=True))
        dlg2.discard_btn.click()
        check("Discard emits", discarded.get("yes") is True)

    app.quit()


def test_main_wiring() -> None:
    print("== main.py lazy wiring ==")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import main as main_mod

    engine = main_mod.get_engine()
    check("get_engine() falls back gracefully (no model path configured)",
          engine is None)

    # Milestone 1 wiring, honest on this VM: no microphone / PortAudio
    # here, so the mic source is None (plain, not a crash); the VAD
    # class exists with the right interface and a missing model file
    # fails plainly. The real VAD + recorder are verified in
    # capture/test_m1.py (22/22, real model on real audio).
    check("get_audio_source() is None without a mic (plain, no crash)",
          main_mod.get_audio_source() is None)
    # The check must match the env it runs in. Locally (./venv) there is
    # no onnxruntime, so get_vad() is None. The CI build venv DOES install
    # onnxruntime (requirements-mic.txt, via build-windows.bat) and the
    # model ships in the repo, so get_vad() returns a real VAD there.
    # Asserting None unconditionally failed run #3 (45/46) for a correct
    # app - the VAD loading fine is the good outcome, not a failure.
    try:
        import onnxruntime  # noqa: F401
        _has_ort = True
    except Exception:
        _has_ort = False
    if _has_ort:
        check("get_vad() returns a real VAD when onnxruntime is present",
              main_mod.get_vad() is not None)
    else:
        check("get_vad() is None without onnxruntime here (plain, no crash)",
              main_mod.get_vad() is None)
    from capture import SileroVAD
    import inspect as _inspect
    check("SileroVAD is a real class (not the old NotImplemented stub)",
          _inspect.isclass(SileroVAD)
          and callable(getattr(SileroVAD, "is_speech", None))
          and callable(getattr(SileroVAD, "reset", None)))
    try:
        SileroVAD(model_path="/nonexistent/silero_vad.onnx")
        check("SileroVAD missing model fails plainly", False, "no error")
    except RuntimeError as exc:
        check("SileroVAD missing model fails plainly",
              "not found" in str(exc), str(exc))
    from capture.mic import MicAudioSource, PushToTalkRecorder
    check("MicAudioSource + PushToTalkRecorder import",
          _inspect.isclass(MicAudioSource)
          and _inspect.isclass(PushToTalkRecorder))
    check("main has the cross-thread transcript emitter",
          hasattr(main_mod, "_TranscriptEmitter"))
    check("main has the cross-thread level emitter (build-8)",
          hasattr(main_mod, "_LevelEmitter"))
    check("main has the single-instance guard (build-8)",
          callable(getattr(main_mod, "_ensure_single_instance", None))
          and main_mod._ensure_single_instance() is True)
    # Build-9: background update check (Chrome-style launch) — pure
    # logic, no network in this test (fetch_latest_tag is live-only).
    import update_check as _uc
    check("main has the update-check emitter (build-9)",
          hasattr(main_mod, "_UpdateCheckEmitter"))
    with tempfile.TemporaryDirectory() as _td:
        _root = Path(_td)
        check("missing files listed when nothing installed",
              len(_uc.missing_model_files(_root)) == 8)
        check("no installed version without version.txt",
              _uc.installed_version(_root) is None)
        (_root / "version.txt").write_text("build-8\n", encoding="utf-8")
        check("installed version reads version.txt",
              _uc.installed_version(_root) == "build-8")
        for _name in _uc.QWEN_FILES:
            (_root / "models" / "qwen3-asr-bn").mkdir(
                parents=True, exist_ok=True)
            (_root / "models" / "qwen3-asr-bn" / _name).write_text("{}")
        (_root / "models" / "distil-small-en").mkdir(
            parents=True, exist_ok=True)
        (_root / "models" / "distil-small-en" / "model.bin").write_bytes(b"x")
        check("complete models report nothing missing",
              _uc.missing_model_files(_root) == [])
        (_root / "models" / "qwen3-asr-bn" / "tokenizer.json").unlink()
        check("one missing file is named",
              _uc.missing_model_files(_root)
              == ["models/qwen3-asr-bn/tokenizer.json"])
    check("decide: newer tag -> update",
          _uc.decide("build-8", "build-9", []) == ("update", "build-9"))
    check("decide: same tag -> ok",
          _uc.decide("build-9", "build-9", []) == ("ok", ""))
    check("decide: older latest -> ok (never downgrade)",
          _uc.decide("build-9", "build-8", []) == ("ok", ""))
    check("decide: no installed version -> ok (silent on dev runs)",
          _uc.decide(None, "build-9", []) == ("ok", ""))
    check("decide: missing file beats update (repair first)",
          _uc.decide("build-8", "build-9", ["models/qwen3-asr-bn/x"])
          == ("broken", "models/qwen3-asr-bn/x"))
    from capture import pcm_level
    import struct as _struct
    check("pcm_level maps silence to 0 and full-scale near 1",
          pcm_level(b"") == 0.0
          and pcm_level(_struct.pack("<4h", 32767, 32767, -32768, 32767)) > 0.9)
    from capture.session import ContinuousDictationSession
    check("recorder + session take an on_level callback (build-8)",
          "on_level" in _inspect.signature(
              PushToTalkRecorder.__init__).parameters
          and "on_level" in _inspect.signature(
              ContinuousDictationSession.__init__).parameters)

    # The engine module itself must load and match the contract, even
    # though instantiation needs faster-whisper (engine track's dep).
    import importlib.util
    import inspect
    spec = importlib.util.spec_from_file_location(
        "vk_engine_check", APP_DIR / "engine" / "engine.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    check("engine.py loads and exposes Engine", hasattr(mod, "Engine"))
    sig = inspect.signature(mod.Engine.__init__)
    params = list(sig.parameters)
    check("Engine.__init__(model_path, device, compute_type)",
          params[:3] == ["self", "model_path", "device"]
          and "compute_type" in params, str(params))
    check("Engine has transcribe_file/transcribe_bytes",
          callable(getattr(mod.Engine, "transcribe_file", None))
          and callable(getattr(mod.Engine, "transcribe_bytes", None)))

    typer = main_mod.get_typer()
    check("get_typer() loads vk_typing",
          typer is not None)
    if typer is not None:
        check("typer adapter has contract methods",
              all(callable(getattr(typer, m, None)) for m in
                  ("type_text", "paste_text", "convert_for_target")))
        try:
            out = typer.convert_for_target("আমি", "desktop")
            check("convert_for_target returns str", isinstance(out, str), repr(out))
        except Exception as exc:  # noqa: BLE001
            check("convert_for_target returns str", False, str(exc))


def main() -> int:
    test_config()
    test_qt()
    test_main_wiring()
    print(f"\n{ PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
