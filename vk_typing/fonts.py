"""Bengali font conversion for the Lingvox typing path.

Internal text is ALWAYS Unicode (dictation, spell check, panel).
Conversion to Bijoy (SutonnyMJ) codes happens only here, at
insert-into-target-app time, and only when the user explicitly
selected Bijoy output (settings output_encoding="bijoy" or legacy
font_mode="sutonnymj"). Unicode is the default everywhere --
browsers and Unicode apps must never receive Bijoy gibberish.

The converter is our own pure-Python implementation
(features/bijoy.py, no third-party dependency; the old PyPI
legacy-font-converter dependency was removed 2026-12-22).
Safety: if conversion cannot be verified by round-trip, the
original Unicode text is inserted unchanged -- never spoiled.
The SutonnyMJ font itself is NOT bundled (proprietary); Bijoy
output renders where the user already has it installed.
"""

import logging
import os
import sys

logger = logging.getLogger(__name__)

FONT_NAME = "sutonnymj"
CONVERTER_AVAILABLE = True  # built-in converter, always present

# Where to get the font (it is NOT bundled with the app -- see below).
FONT_INSTALL_HELP = (
    "SutonnyMJ is not installed on this PC, so Bengali text typed in "
    "SutonnyMJ (Bijoy) mode will show as English-looking letters in "
    "desktop apps. To fix: install the SutonnyMJ font you already "
    "use for your Bijoy documents (right-click the .ttf and choose "
    "Install, per-user, no admin needed), then restart Lingvox. "
    "Until then, use Unicode output -- browsers and Unicode apps "
    "work without the font."
)


def _bijoy():
    """Import features.bijoy (app root may not be on sys.path when
    vk_typing is imported as a top-level package)."""
    try:
        from features import bijoy
        return bijoy
    except ImportError:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if root not in sys.path:
            sys.path.insert(0, root)
        from features import bijoy
        return bijoy


def _require_text(text):
    if not isinstance(text, str):
        raise TypeError("text must be str, got %r" % type(text).__name__)
    return text


def to_sutonny(text):
    """Unicode Bengali -> SutonnyMJ (Bijoy) codes, safely.

    Latin letters, digits, punctuation and spaces pass through
    unchanged. If anything cannot be converted and verified, the
    original Unicode text is returned unchanged (never spoiled).
    """
    text = _require_text(text)
    if not text:
        return text
    converted, ok, reason = _bijoy().unicode_to_bijoy_safe(text)
    if not ok:
        logger.warning("to_sutonny: %s; returning Unicode unchanged.",
                       reason)
    return converted


def to_unicode(text):
    """SutonnyMJ (Bijoy) codes -> Unicode Bengali.

    Assumes the input really is Bijoy text: its codes are Latin
    letters, so English words in the input would also convert.
    That is a property of the legacy encoding. The typing path
    never runs this direction.
    """
    text = _require_text(text)
    if not text:
        return text
    return _bijoy().bijoy_to_unicode(text)


def convert_for_target(text, target):
    """Convert recognised (Unicode) text for the foreground app.

    target in {"desktop", "browser", "sutonny"}:
      - "desktop"/"browser": Unicode, unchanged (owner rule:
        dictated text is normal editable Unicode everywhere).
      - "sutonny": SutonnyMJ (Bijoy), ONLY when explicitly chosen.
    """
    text = _require_text(text)
    if target == "sutonny":
        return to_sutonny(text)
    if target in ("desktop", "browser"):
        return text
    raise ValueError("target must be 'desktop', 'browser' or 'sutonny', got %r" % (target,))


def is_sutonny_installed():
    """True if the SutonnyMJ font is installed on this PC.

    Windows only: reads the installed-fonts registry key
    (HKLM/HKCU ``SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Fonts``)
    for a value named SutonnyMJ, and falls back to checking for
    ``sutonnymj.ttf`` in the Windows Fonts folder. Either signal counts
    as installed.

    Returns None when the check cannot run (non-Windows, or the registry
    could not be read) — "unknown", not "missing". Callers must treat
    None as "do not warn": a missing font is only reported when the
    check positively says False on Windows.

    Why this exists: typing Bijoy codes only renders as Bengali if the
    SutonnyMJ font is INSTALLED on the PC. Without it the typed text
    shows as English-looking letters and looks like the app is broken.
    The font is NOT bundled with the app: SutonnyMJ is (c) Mustafa
    Jabbar / Ananda Computers (Bijoy), a proprietary font with no open
    redistribution licence found — bundling its .ttf would redistribute
    someone else's font without permission. The user installs it once,
    per-user (no admin), per FONT_INSTALL_HELP.
    """
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:
        return None
    key_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, key_path) as key:
                i = 0
                while True:
                    try:
                        name, _value, _type = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    i += 1
                    if "sutonny" in name.lower():
                        return True
        except OSError:
            continue
    # Second signal: the .ttf file in the Fonts folder (per-user installs
    # land in %LOCALAPPDATA%\\Microsoft\\Windows\\Fonts, machine installs
    # in %WINDIR%\\Fonts — check both).
    windir = os.environ.get("WINDIR") or r"C:\Windows"
    local_appdata = os.environ.get("LOCALAPPDATA") or ""
    candidates = [
        os.path.join(windir, "Fonts", "sutonnymj.ttf"),
        os.path.join(windir, "Fonts", "SutonnyMJ.ttf"),
    ]
    if local_appdata:
        candidates.append(os.path.join(
            local_appdata, "Microsoft", "Windows", "Fonts", "sutonnymj.ttf"))
    for path in candidates:
        try:
            if os.path.isfile(path):
                return True
        except OSError:
            continue
    return False


def roundtrip_ok(text):
    """True if Unicode -> SutonnyMJ -> Unicode returns the input
    (canonical Bengali form; Latin/digits pass through forward
    but read as Bijoy codes in reverse, so this is meaningful
    for Bengali text)."""
    bijoy = _bijoy()
    return bijoy.bijoy_to_unicode(
        bijoy.unicode_to_bijoy(text)) == bijoy.canonical_bengali(text)
