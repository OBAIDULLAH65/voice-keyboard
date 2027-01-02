"""Talkvia Design 2 'Clean Blue' theme (owner pick 2027-01-02).

Single source for UI colours so panel, floating bubble, in-place
correction card and main window stay consistent: white background,
primary blue #2563eb, light-blue accents #eff6ff, text #1f2937,
muted #6b7280, borders #e5e7eb. Red stays only for error/wrong-word
marks; green only for OK checkmarks. Pure constants, no Qt import,
so headless tests can assert the palette.
"""
from __future__ import annotations

BG = "#ffffff"
PRIMARY = "#2563eb"
PRIMARY_HOVER = "#1d4ed8"
PRIMARY_DARK = "#1e40af"
ACCENT_BG = "#eff6ff"
TEXT = "#1f2937"
MUTED = "#6b7280"
BORDER = "#e5e7eb"
SURFACE = "#f9fafb"
ERROR = "#dc2626"
ERROR_HOVER = "#b91c1c"
WARNING = "#d97706"
OK = "#15803d"

# Status colours shared by main window / tray / bubble.
STATUS_COLORS = {
    "idle": MUTED,
    "listening": PRIMARY,
    "typing": PRIMARY_DARK,
    "error": ERROR,
}


def primary_button_qss(font_px: int = 15, pill: bool = True) -> str:
    """Blue pill voice/action button (Design 2)."""
    radius = 24 if pill else 8
    return (
        f"QPushButton {{ background-color: {PRIMARY}; color: #ffffff;"
        f" font-size: {font_px}px; font-weight: bold; border: none;"
        f" border-radius: {radius}px; padding: 10px 22px; }}"
        f"QPushButton:hover {{ background-color: {PRIMARY_HOVER}; }}")


def stop_button_qss(font_px: int = 15) -> str:
    return (
        f"QPushButton {{ background-color: {ERROR}; color: #ffffff;"
        f" font-size: {font_px}px; font-weight: bold; border: none;"
        f" border-radius: 24px; padding: 10px 22px; }}"
        f"QPushButton:hover {{ background-color: {ERROR_HOVER}; }}")


def secondary_button_qss(font_px: int = 14) -> str:
    return (
        f"QPushButton {{ background-color: {SURFACE}; color: {TEXT};"
        f" font-size: {font_px}px; border: 1px solid {BORDER};"
        f" border-radius: 8px; padding: 8px 14px; }}"
        f"QPushButton:hover {{ background-color: {ACCENT_BG}; }}")


def correction_card_qss() -> str:
    """In-place correction card: light-blue, shown at the mistake."""
    return (
        f"QDialog{{background:{ACCENT_BG};border:1px solid {BORDER};"
        f"border-radius:10px}} QLabel{{color:{TEXT}}}")


def suggestion_button_qss() -> str:
    """Accept-only suggestion: correct spelling in blue bold."""
    return (
        f"QPushButton {{ background-color: {BG}; color: {PRIMARY};"
        f" font-weight: bold; text-align: left;"
        f" border: 1px solid {BORDER}; border-radius: 6px;"
        f" padding: 6px 10px; }}"
        f"QPushButton:hover {{ background-color: {ACCENT_BG}; }}")
