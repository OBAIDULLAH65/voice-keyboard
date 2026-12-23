"""Talkvia rename tests: display name changed, user data paths did not.

Run: python features/test_branding.py
"""
import os
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from features.bn_check import get_checker
from ui import config as cfg

PASS = []


def check(name, cond):
    PASS.append(bool(cond))
    print(("PASS" if cond else "FAIL"), name)


# --- product identity ------------------------------------------------
check("app name is Talkvia", cfg.APP_NAME == "Talkvia")
check("store title", cfg.STORE_TITLE ==
      "Talkvia: Voice Typing & Grammar Checker")

# --- existing users keep settings/models: legacy paths unchanged -----
with mock.patch.dict(os.environ, {"APPDATA": r"C:\Users\x\AppData\Roaming"},
                     clear=False):
    os.environ.pop(cfg.ENV_OVERRIDE, None)
    with mock.patch.object(cfg.platform, "system", return_value="Windows"):
        check("windows config path unchanged (legacy VoiceKeyboard)",
              cfg.default_config_path() ==
              Path(r"C:\Users\x\AppData\Roaming") / "VoiceKeyboard"
              / "config.json")
    with mock.patch.object(cfg.platform, "system", return_value="Linux"):
        check("linux config path unchanged (legacy voice-keyboard)",
              cfg.default_config_path() ==
              Path.home() / ".config" / "voice-keyboard" / "config.json")

installer = (ROOT / "packaging" / "installer.py").read_text(
    encoding="utf-8")
check("installer creates Talkvia shortcut",
      '"Talkvia.lnk"' in installer and '"Talkvia Setup"' in installer)
check("installer removes old Lingvox/Bolun/VoiceKeyboard shortcuts",
      '"Lingvox.lnk"' in installer and '"Bolun.lnk"' in installer
      and '"VoiceKeyboard.lnk"' in installer)
check("installer keeps legacy install/exe names (upgrade-safe)",
      '"VoiceKeyboard.exe"' in installer
      and 'Path(base) / "VoiceKeyboard"' in installer)

# --- no old brand left in user-visible app/installer strings ---------
# (legacy shortcut cleanup + "formerly Lingvox" notes are the exceptions)
for rel in ("main.py", "ui/main_window.py", "ui/floating_widget.py",
            "ui/bn_check_panel.py", "ui/tray.py", "ui/settings.py",
            "ui/dictation_box.py", "ui/review.py"):
    text = (ROOT / rel).read_text(encoding="utf-8")
    check(f"no Bolun/Lingvox brand in {rel}",
          "Bolun" not in text and "Lingvox" not in text)
    check(f"Talkvia brand in {rel}", "Talkvia" in text)

# --- checker never flags the product name itself ---------------------
checker = get_checker()
for sentence in ("Talkvia is ready.", "আমি টকভিয়া ব্যবহার করি।",
                 "Lingvox is ready.", "আমি লিংভক্স ব্যবহার করি।"):
    issues = [i for i in checker.check(sentence)
              if i.word in ("Talkvia", "টকভিয়া", "Lingvox", "লিংভক্স")]
    check(f"brand word not flagged: {sentence}", not issues)

print(f"\n{sum(PASS)}/{len(PASS)} passed")
sys.exit(0 if all(PASS) else 1)
