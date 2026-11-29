"""Background update + model-health check (build-9, Chrome-style launch).

Why this exists (owner, 2026-11-29): the build-8 Desktop shortcut
pointed at the installer, which phoned home to GitHub on EVERY launch
and re-downloaded ~2 GB whenever its skip check failed. A professional
app opens when clicked — Chrome never downloads on launch. The
shortcut now points at VoiceKeyboard.exe directly, and this module is
the replacement: a NON-BLOCKING background check that only REPORTS.

  - a newer release exists  -> "update available" (the user clicks
    Update; only then does the installer run and download)
  - a model file is missing -> "broken" (the missing file is named;
    nothing downloads by itself)

It NEVER downloads anything and NEVER blocks the app opening. Every
function is safe to call from a worker thread and never raises: no
network / no version.txt / no install dir all degrade to "ok" (silent)
or "broken" with a plain reason. Stdlib only, no Qt — unit-testable.

The 7-file Qwen list is the same as main.py _QWEN_REQUIRED_FILES and
packaging/installer.py QWEN_FILES: a dir missing tokenizer.json /
processor_config.json / chat_template.jinja fails at
AutoProcessor.from_pretrained, so "models present" must mean all
seven files, not just model.safetensors.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from pathlib import Path

REPO = "OBAIDULLAH65/voice-keyboard"
USER_AGENT = "VoiceKeyboard/1.0"

QWEN_FILES = (
    "config.json",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "processor_config.json",
    "generation_config.json",
    "chat_template.jinja",
)
DISTIL_MARKER = "model.bin"

# "build-9" < "build-10": plain string compare is wrong, so tags are
# compared by their trailing number when both look like build-<n>.


def _tag_number(tag: str) -> int | None:
    """Trailing number of a 'build-<n>' tag, else None."""
    try:
        head, _, tail = tag.rpartition("-")
        if head == "build" and tail.isdigit():
            return int(tail)
    except Exception:
        pass
    return None


def fetch_latest_tag(timeout: int = 10) -> str | None:
    """Newest release tag via the /releases/latest redirect.

    None on ANY failure (no internet, private repo, ...). Never raises.
    """
    url = f"https://github.com/{REPO}/releases/latest"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final = resp.geturl()
    except Exception:
        return None
    tag = final.rstrip("/").rsplit("/", 1)[-1]
    if "/releases/tag/" not in final or not tag or tag == "latest":
        return None
    return tag


def installed_version(install_dir: Path | str) -> str | None:
    """Tag from version.txt next to the exe, or None when never installed."""
    try:
        text = (Path(install_dir) / "version.txt").read_text(
            encoding="utf-8")
    except OSError:
        return None
    tag = text.strip().splitlines()[0].strip() if text.strip() else ""
    return tag or None


def missing_model_files(install_dir: Path | str) -> list[str]:
    """Relative paths of model files missing from the install dir.

    [] means the models are complete. Never raises.
    """
    root = Path(install_dir)
    missing: list[str] = []
    qwen_dir = root / "models" / "qwen3-asr-bn"
    for name in QWEN_FILES:
        if not (qwen_dir / name).is_file():
            missing.append(f"models/qwen3-asr-bn/{name}")
    if not (root / "models" / "distil-small-en" / DISTIL_MARKER).is_file():
        missing.append("models/distil-small-en/model.bin")
    return missing


def decide(installed: str | None, latest: str | None,
           missing: list[str]) -> tuple[str, str]:
    """Pure decision: (kind, detail).

    kind is "broken" (a model file is missing — repair first),
    "update" (a newer release exists), or "ok" (nothing to say).
    A missing installed version (dev/source run, no version.txt) is
    "ok": the check must stay silent where it cannot know.
    """
    if missing:
        return "broken", ", ".join(missing)
    if installed is None or latest is None:
        return "ok", ""
    if latest == installed:
        return "ok", ""
    a, b = _tag_number(installed), _tag_number(latest)
    if a is not None and b is not None:
        return ("update", latest) if b > a else ("ok", "")
    return ("update", latest) if latest != installed else ("ok", "")


def check(install_dir: Path | str, timeout: int = 10) -> dict:
    """One background check: never raises, never downloads.

    Returns {"installed", "latest", "missing", "kind", "detail"}.
    "kind" is decide()'s verdict; main.py shows a note only when
    kind is "update" or "broken".
    """
    try:
        installed = installed_version(install_dir)
    except Exception:
        installed = None
    try:
        missing = missing_model_files(install_dir)
    except Exception:
        missing = []
    latest = fetch_latest_tag(timeout=timeout)
    kind, detail = decide(installed, latest, missing)
    return {
        "installed": installed,
        "latest": latest,
        "missing": missing,
        "kind": kind,
        "detail": detail,
    }
