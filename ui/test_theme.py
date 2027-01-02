"""Design 2 Clean Blue + cursor-font auto-detect tests (headless).

Run: python ui/test_theme.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from features.fonts import insert_encoding
from features.uia_focus import _font_name_from_pattern
from ui import theme
from ui.config import Config

PASS = []


def check(name, cond):
    assert cond, name
    PASS.append(name)
    print("PASS", name)


class _FakeRange:
    def __init__(self, value):
        self._value = value

    def GetAttributeValue(self, attr_id):  # noqa: N802 - UIA naming
        assert attr_id == 40012
        if isinstance(self._value, Exception):
            raise self._value
        return self._value


class _FakePattern:
    def __init__(self, value):
        self._value = value

    def GetSelection(self):  # noqa: N802 - UIA naming
        return [_FakeRange(self._value)]


def main():
    # Design 2 palette (owner pick 2027-01-02).
    check("primary blue", theme.PRIMARY == "#2563eb")
    check("white bg", theme.BG == "#ffffff")
    check("light blue accent", theme.ACCENT_BG == "#eff6ff")
    check("text/muted/border", (theme.TEXT, theme.MUTED, theme.BORDER)
          == ("#1f2937", "#6b7280", "#e5e7eb"))
    check("listening is blue", theme.STATUS_COLORS["listening"]
          == theme.PRIMARY)
    check("pill voice button", "border-radius: 24px"
          in theme.primary_button_qss())
    check("correction card light blue", theme.ACCENT_BG
          in theme.correction_card_qss())
    check("suggestion blue bold", theme.PRIMARY
          in theme.suggestion_button_qss()
          and "bold" in theme.suggestion_button_qss())

    # Cursor-font auto-detect: auto follows the font at the cursor.
    check("auto+SutonnyMJ=bijoy",
          insert_encoding("auto", detected_font_name="SutonnyMJ")
          == "bijoy")
    check("auto+Sonar Bangla=bijoy",
          insert_encoding("auto", detected_font_name="Sonar Bangla")
          == "bijoy")
    check("auto+Unicode font=unicode",
          insert_encoding("auto", detected_font_name="Nikosh")
          == "unicode")
    check("auto+undetected=unicode (no guess)",
          insert_encoding("auto", detected_font_name=None) == "unicode")
    # Manual choice overrides detection.
    check("manual unicode beats SutonnyMJ cursor",
          insert_encoding("unicode", detected_font_name="SutonnyMJ")
          == "unicode")
    check("manual sutonnymj beats Unicode cursor",
          insert_encoding("sutonnymj", detected_font_name="Nikosh")
          == "bijoy")
    check("explicit bijoy encoding wins",
          insert_encoding("unicode", "bijoy", "Nikosh") == "bijoy")

    # Config: default auto, detection flows through.
    cfg = Config(data={})
    check("default font_mode auto", cfg.font_mode == "auto")
    check("cfg auto+SutonnyMJ bijoy", cfg.bijoy_output("SutonnyMJ"))
    check("cfg auto+Nikosh unicode", not cfg.bijoy_output("Nikosh"))
    check("cfg auto undetected unicode", not cfg.bijoy_output(None))
    check("cfg effective sutonnymj",
          cfg.effective_font_mode("SutonnyMJ") == "sutonnymj")
    check("cfg effective unicode fallback",
          cfg.effective_font_mode(None) == "unicode")
    manual = Config(data={"font_mode": "unicode"})
    check("cfg manual unicode overrides",
          not manual.bijoy_output("SutonnyMJ"))

    # UIA seam: plain string only, failures -> None.
    check("uia font name", _font_name_from_pattern(
        _FakePattern("SutonnyMJ")) == "SutonnyMJ")
    check("uia mixed sentinel -> None", _font_name_from_pattern(
        _FakePattern(object())) is None)
    check("uia error -> None", _font_name_from_pattern(
        _FakePattern(RuntimeError("no"))) is None)
    check("uia empty -> None", _font_name_from_pattern(
        _FakePattern("  ")) is None)

    print(f"ALL PASS ({len(PASS)})")


if __name__ == "__main__":
    main()
