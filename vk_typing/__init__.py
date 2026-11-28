"""Typing + fonts for the voice-typing keyboard (Track 3)."""

from .fonts import to_sutonny, to_unicode, convert_for_target, roundtrip_ok
from .target import detect_target_app, detect_target_class, resolve_target
from .target import set_target_override, clear_target_override
from .target import classify_exe, get_foreground_exe, get_profile_for_exe
from .typer import type_text, paste_text, type_for_target, get_platform
from .typer import (safe_type, get_foreground_hwnd, is_password_field,
                    is_foreground_elevated, prepare_text_for_class,
                    save_clipboard, restore_clipboard)

__all__ = [
    "to_sutonny", "to_unicode", "convert_for_target", "roundtrip_ok",
    "detect_target_app", "detect_target_class", "resolve_target",
    "set_target_override", "clear_target_override",
    "classify_exe", "get_foreground_exe", "get_profile_for_exe",
    "type_text", "paste_text", "type_for_target", "get_platform",
    "safe_type", "get_foreground_hwnd", "is_password_field",
    "is_foreground_elevated", "prepare_text_for_class",
    "save_clipboard", "restore_clipboard",
]
