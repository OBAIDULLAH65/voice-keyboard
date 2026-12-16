"""Bengali font conversion for the voice-typing keyboard.

Default Bengali output is SutonnyMJ (Bijoy codes) for desktop apps;
browsers always get Unicode (SutonnyMJ typed into a browser form
arrives as English gibberish -- Mim corrected this twice).

Conversion uses PyPI ``legacy-font-converter`` 0.1.3, which supports
SutonnyMJ both ways. The recogniser always produces Unicode; these
functions convert from that Unicode base.

Fallback: if ``legacy-font-converter`` cannot be imported, both
converters degrade to identity (text returned unchanged) and log a
warning. That keeps typing working (in Unicode) instead of crashing,
but SutonnyMJ output is then unavailable -- see TYPING.md.
"""

import logging
import os

logger = logging.getLogger(__name__)

FONT_NAME = "sutonnymj"

# Where to get the font (it is NOT bundled with the app — see below).
FONT_INSTALL_HELP = (
    "SutonnyMJ is not installed on this PC, so Bengali text typed in "
    "SutonnyMJ mode will show as English-looking letters in desktop apps. "
    "To fix: download sutonnymj.ttf (search 'SutonnyMJ font download'), "
    "right-click it and choose Install (per-user install, no admin needed), "
    "then restart VoiceKeyboard. Until then, use Unicode font mode — "
    "browsers and Unicode apps work without the font."
)

try:
    from legacy_font_converter import LegacyFontConverter

    _CONVERTER = LegacyFontConverter()
    CONVERTER_AVAILABLE = True
except Exception as exc:  # pragma: no cover - defensive fallback
    _CONVERTER = None
    CONVERTER_AVAILABLE = False
    logger.warning("legacy-font-converter unavailable (%s); "
                   "font conversion falls back to identity.", exc)


def _require_text(text):
    if not isinstance(text, str):
        raise TypeError("text must be str, got %r" % type(text).__name__)
    return text


def to_sutonny(text):
    """Unicode Bengali -> SutonnyMJ (Bijoy) codes.

    Latin letters, digits, punctuation and spaces pass through
    unchanged -- only Bengali Unicode code points are remapped.
    """
    text = _require_text(text)
    if not text or _CONVERTER is None:
        if _CONVERTER is None and text:
            logger.warning("to_sutonny: converter missing, "
                           "returning Unicode unchanged.")
        return text
    # to_legacy=True = Unicode -> legacy font (per library code and
    # its own __main__ self-test; the docstring inside convert()
    # states the direction backwards).
    return _CONVERTER.convert(text, font_name=FONT_NAME, to_legacy=True)


def to_unicode(text):
    """SutonnyMJ (Bijoy) codes -> Unicode Bengali.

    KNOWN LIMITATION (legacy-font-converter 0.1.3, not this code):
    SutonnyMJ codes ARE ASCII bytes, so on this reverse leg the
    library cannot tell Latin text apart from SutonnyMJ codes --
    "ShopMartify" becomes Bengali gibberish. Pure SutonnyMJ input
    converts correctly; mixed Latin+Bengali input does not round-trip
    (see TYPING.md, sentence 3). This does NOT affect the typing
    path, which only ever runs the forward leg (to_sutonny), where
    Latin passes through unchanged.
    """
    text = _require_text(text)
    if not text or _CONVERTER is None:
        if _CONVERTER is None and text:
            logger.warning("to_unicode: converter missing, "
                           "returning input unchanged.")
        return text
    return _CONVERTER.convert(text, font_name=FONT_NAME, to_legacy=False)


def convert_for_target(text, target):
    """Convert recognised (Unicode) text for the foreground app.

    target in {"desktop", "browser", "sutonny"}:
      - "desktop"/"browser": Unicode, unchanged. Owner rule
        2026-12-16: dictated text is normal editable Unicode
        everywhere (Notepad/WhatsApp/Word/browser). The old
        desktop->SutonnyMJ default typed Bijoy gibberish into
        Unicode apps (log 17:16, 49 chars, no Bengali seen).
      - "sutonny": SutonnyMJ, ONLY when explicitly chosen.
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
    """True if Unicode -> SutonnyMJ -> Unicode returns the input exactly."""
    return to_unicode(to_sutonny(text)) == text
