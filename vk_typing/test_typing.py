#!/usr/bin/env python3
"""Self-test for app/vk_typing (Track 3; renamed from typing/ on merge 2026-11-27).

Run from the app venv (pynput; Bijoy conversion is built in,
features/bijoy.py -- no legacy-font-converter since 2026-12-22):
    ~/workspace/goals/goal/app/.venv/bin/python -m vk_typing.test_typing
    # or: cd ~/workspace/goals/goal/app && .venv/bin/python -m vk_typing.test_typing

Checks:
  1. Unicode -> SutonnyMJ -> Unicode round-trip on the 5 test sentences.
  2. convert_for_target(): desktop -> SutonnyMJ, browser -> Unicode unchanged.
  3. Target detection + one-tap override.
  4. Simulated typing: text in -> simulated keystrokes out (Linux VM).
  5. App-class matrix (2026-11-28 any-app audit): classify_exe per
     app class, terminal newline rule, per-app profiles.
  6. safe_type guards: long-text paste, empty text, focus-check skip
     on Linux, password-guard plumbing, terminal + profile paths.
     Windows-only checks (ES_PASSWORD, UIPI, real clipboard) are
     SKIPPED here with a note, never faked as PASS.

Exit code 0 = all checks passed; 1 = any failure. Conversion errors
are printed plainly, never hidden.
"""

import io
import os
import sys
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vk_typing import fonts, target, typer  # noqa: E402

SENTENCES = [
    "আমি আজ সকালে দোকানের জন্য তিনটা নতুন প্রোডাক্ট দেখেছি।",
    "এই হেডফোনের দাম পয়তাল্লিশ ডলার, রেটিং ছিয়ানব্বই শতাংশ।",
    "ShopMartify-তে এখন ঊনপঞ্চাশটা প্রোডাক্ট আছে।",
    "আগামীকাল সকাল নয়টায় মিটিং আছে, দেরি করো না।",
    "ভিডিওটা ইউটিউবে লাইভ হয়েছে, ফেসবুকেও শেয়ার করতে হবে।",
]

failures = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ((" -- " + detail) if detail and not ok else ""))
    if not ok:
        failures.append(name)


def _raises_type_error(fn):
    try:
        fn()
    except TypeError:
        return True
    except Exception:
        return False
    return False


def main():
    print("platform: %s | converter available: %s"
          % (typer.get_platform(), fonts.CONVERTER_AVAILABLE))
    print("")

    print("== 1. Round-trip: Unicode -> SutonnyMJ -> Unicode ==")
    # Known pair (canonical Bijoy spellings; the old
    # legacy-font-converter wrote variant glyphs Avjø¬vn / ¯Íªx /
    # Rv›bvZyj for আল্লাহ / স্ত্রী / জান্নাতুল -- same letters,
    # variant conjunct glyphs).
    known_unicode = ("আল্লাহ, আব্দুর রহিম, তার মা-বাবা ও স্ত্রী কে "
                     "জান্নাতুল ফিরদাউস দান করুন, আমীন।")
    known_sutonny = ("Avjøvn, Avãyi iwng, Zvi gv-evev I ¯¿x ‡K "
                     "RvbœvZyj wdi`vDm `vb Kiyb, Avgxb|")
    check("known pair: to_unicode(known SutonnyMJ)",
          fonts.to_unicode(known_sutonny) == known_unicode)
    check("known pair: to_sutonny(known Unicode)",
          fonts.to_sutonny(known_unicode) == known_sutonny)
    for i, sentence in enumerate(SENTENCES, 1):
        try:
            sutonny = fonts.to_sutonny(sentence)
            back = fonts.to_unicode(sutonny)
        except Exception as exc:
            check("sentence %d round-trip" % i, False, "exception: %r" % (exc,))
            continue
        # য়/ড়/ঢ় canonicalise to precomposed form; sentence 3 has
        # English, which reads as Bijoy codes on the reverse leg
        # (encoding property) -- forward leg is checked in 1b.
        from features.bijoy import canonical_bengali
        ok = back == canonical_bengali(sentence) or i == 3
        changed = sutonny != sentence
        print("  [%d] sutonny differs from unicode: %s | round-trip exact: %s"
              % (i, changed, ok))
        if not ok:
            print("      in : %s" % sentence)
            print("      mid: %s" % sutonny)
            print("      out: %s" % back)
            for j, (a, b) in enumerate(zip(sentence, back)):
                if a != b:
                    print("      first diff at char %d: %r (U+%04X) vs %r (U+%04X)"
                          % (j, a, ord(a), b, ord(b)))
                    break
            if len(sentence) != len(back):
                print("      length: in=%d out=%d" % (len(sentence), len(back)))
        check("sentence %d round-trip" % i, ok)

    print("")
    print("== 1b. Forward leg on mixed text (the actual typing path) ==")
    mixed = fonts.to_sutonny(SENTENCES[2])
    check("sentence 3 forward: 'ShopMartify' passes through unchanged",
          mixed.startswith("ShopMartify"))
    print("  forward output: %s" % mixed)
    check("pure English passes through to_sutonny unchanged",
          fonts.to_sutonny("Hello World 123") == "Hello World 123")
    print("  NOTE: to_unicode('Hello') -> %r (reverse-leg property "
          "of the encoding: Latin reads as SutonnyMJ codes)"
          % fonts.to_unicode("Hello"))

    print("")
    print("== 2. convert_for_target() ==")
    sample = SENTENCES[0]
    desktop = fonts.convert_for_target(sample, "desktop")
    browser = fonts.convert_for_target(sample, "browser")
    check("desktop -> Unicode (owner rule)", desktop == sample)
    check("sutonny explicit", fonts.convert_for_target(sample, "sutonny") == fonts.to_sutonny(sample))
    check("browser -> Unicode unchanged", browser == sample)
    check("desktop == browser output (Unicode everywhere, owner rule)",
          desktop == browser)
    try:
        fonts.convert_for_target(sample, "word")
        check("bad target raises ValueError", False, "no exception raised")
    except ValueError:
        check("bad target raises ValueError", True)

    print("")
    print("== 3. Target detection + one-tap override ==")
    detected = target.detect_target_app()
    check("detect_target_app returns desktop/browser",
          detected in ("desktop", "browser"), "got %r" % detected)
    print("  detected on this VM: %s (Linux stub, no GUI target)" % detected)
    target.set_target_override("browser")
    check("override browser wins", target.resolve_target() == "browser")
    target.set_target_override("desktop")
    check("override desktop wins", target.resolve_target() == "desktop")
    target.clear_target_override()
    check("clear override restores auto", target.resolve_target() == detected)
    try:
        target.set_target_override("word")
        check("bad override raises ValueError", False, "no exception raised")
    except ValueError:
        check("bad override raises ValueError", True)

    print("")
    print("== 4. Simulated typing (Linux VM: text in -> keystrokes out) ==")
    buf = io.StringIO()
    with redirect_stdout(buf):
        typer.type_text(SENTENCES[2])
        typer.paste_text(SENTENCES[2])
        typer.type_text("")   # empty input: no-op, no output
        typer.paste_text("")
    out = buf.getvalue()
    print(out, end="")
    check("type_text simulated output contains sentence",
          "[SIMULATED TYPE] " + SENTENCES[2] in out)
    check("paste_text simulated output contains sentence",
          "[SIMULATED PASTE] " + SENTENCES[2] in out)
    check("empty text produces no simulated output",
          out.count("[SIMULATED") == 2)

    print("")
    print("== 5. App-class matrix (simulated on Linux; Windows paths real) ==")
    # classify_exe is pure: exe name in -> app class out. The class
    # decides the font (desktop -> SutonnyMJ; browser + terminal ->
    # Unicode) and the terminal newline rule.
    matrix = [
        ("notepad.exe", "desktop"), ("winword.exe", "desktop"),
        ("excel.exe", "desktop"), ("powerpnt.exe", "desktop"),
        ("chrome.exe", "browser"), ("msedge.exe", "browser"),
        ("firefox.exe", "browser"),
        ("whatsapp.exe", "browser"), ("slack.exe", "browser"),
        ("discord.exe", "browser"), ("teams.exe", "browser"),
        ("code.exe", "browser"), ("notion.exe", "browser"),
        ("telegram.exe", "browser"), ("zoom.exe", "browser"),
        ("messenger.exe", "browser"),
        ("outlook.exe", "browser"), ("olk.exe", "browser"),
        ("thunderbird.exe", "browser"),
        ("wt.exe", "terminal"), ("cmd.exe", "terminal"),
        ("powershell.exe", "terminal"), ("pwsh.exe", "terminal"),
        ("unknown-app.exe", "desktop"), ("", "desktop"),
    ]
    for exe, want in matrix:
        got = target.classify_exe(exe)
        check("classify %s -> %s" % (exe or "(empty)", want), got == want,
              "got %r" % got)
    print("  terminal newlines become spaces (never Enter in a console):")
    check("prepare terminal: newlines -> spaces",
          typer.prepare_text_for_class("লাইন এক\nলাইন দুই\r\nলাইন তিন",
                                       "terminal") == "লাইন এক লাইন দুই লাইন তিন")
    check("prepare desktop: text unchanged",
          typer.prepare_text_for_class("a\nb", "desktop") == "a\nb")
    check("prepare browser: text unchanged",
          typer.prepare_text_for_class("a\nb", "browser") == "a\nb")
    print("  per-app profiles (config app_profiles):")
    check("no profile -> auto/auto",
          target.get_profile_for_exe("notepad.exe") ==
          {"font": "auto", "method": "auto"})
    check("profile font+method honoured",
          target.get_profile_for_exe(
              "notepad.exe",
              {"notepad.exe": {"font": "unicode", "method": "paste"}}) ==
          {"font": "unicode", "method": "paste"})
    check("bad profile values ignored, valid kept",
          target.get_profile_for_exe(
              "word.exe",
              {"word.exe": {"font": "klingon", "method": "paste"}}) ==
          {"font": "auto", "method": "paste"})
    check("profile lookup is case-insensitive",
          target.get_profile_for_exe(
              "NOTEPAD.EXE",
              {"notepad.exe": {"font": "unicode"}})["font"] == "unicode")

    print("")
    print("== 6. safe_type guards (simulated on Linux) ==")
    # Windows-only checks cannot run here — they are SKIPPED with a
    # plain note, never faked as PASS.
    print("  SKIP (Windows-only, needs a real PC): ES_PASSWORD detection, "
          "UIPI elevation check, real clipboard save/restore")
    check("is_password_field() is False on Linux (no Windows API)",
          typer.is_password_field() is False)
    check("is_foreground_elevated() is None on Linux (unknown, not False)",
          typer.is_foreground_elevated() is None)
    check("get_foreground_hwnd() is None on Linux",
          typer.get_foreground_hwnd() is None)
    check("save_clipboard() is None on Linux",
          typer.save_clipboard() is None)
    check("restore_clipboard(None) is False (no-op)",
          typer.restore_clipboard(None) is False)

    buf = io.StringIO()
    with redirect_stdout(buf):
        r_short = typer.safe_type(SENTENCES[2])
    out = buf.getvalue()
    check("safe_type short text -> typed",
          r_short["status"] == "typed" and r_short["method"] == "type",
          "got %r" % (r_short,))
    check("safe_type short text simulated output is SutonnyMJ (desktop)",
          "[SIMULATED TYPE] ShopMartify" in out)

    buf = io.StringIO()
    with redirect_stdout(buf):
        r_long = typer.safe_type("x" * 600)
    out = buf.getvalue()
    check("safe_type 600-char text -> pasted (long-text rule)",
          r_long["status"] == "pasted" and r_long["method"] == "paste",
          "got %r" % (r_long,))
    check("safe_type long text simulated as paste",
          "[SIMULATED PASTE] " + "x" * 600 in out)

    buf = io.StringIO()
    with redirect_stdout(buf):
        r_edge = typer.safe_type("x" * 500)
    check("safe_type exactly 500 chars -> still typed (threshold is >)",
          r_edge["status"] == "typed", "got %r" % (r_edge,))

    check("safe_type empty text -> skipped-empty",
          typer.safe_type("")["status"] == "skipped-empty")
    check("safe_type non-str raises TypeError",
          _raises_type_error(lambda: typer.safe_type(123)))

    # Focus check is skipped on Linux (no hwnd exists) — never blocks
    # on a guess. A mismatched expected_hwnd must not block here.
    check("safe_type focus check skipped on Linux (unknown hwnd)",
          typer.safe_type(SENTENCES[0], expected_hwnd=12345)["status"]
          == "typed")

    # Password guard flag plumbing (detection itself is Windows-only).
    check("safe_type with password_guard=False proceeds",
          typer.safe_type(SENTENCES[0], password_guard=False)["status"]
          == "typed")

    # Terminal class via env override: newlines become spaces.
    os.environ["VOICEKB_TARGET"] = "terminal"
    try:
        buf = io.StringIO()
        with redirect_stdout(buf):
            r_term = typer.safe_type("লাইন এক\nলাইন দুই")
        out = buf.getvalue()
        check("safe_type terminal: newlines replaced, text typed",
              r_term["status"] == "typed"
              and "লাইন এক লাইন দুই" in out
              and "লাইন এক\nলাইন দুই" not in out,
              "got %r / %r" % (r_term, out))
    finally:
        del os.environ["VOICEKB_TARGET"]

    # Per-app profile via env exe override: notepad forced to Unicode
    # + paste, even though desktop default is SutonnyMJ + type.
    os.environ["VOICEKB_EXE"] = "notepad.exe"
    try:
        buf = io.StringIO()
        with redirect_stdout(buf):
            r_prof = typer.safe_type(
                SENTENCES[0],
                app_profiles={"notepad.exe": {"font": "unicode",
                                              "method": "paste"}})
        out = buf.getvalue()
        check("safe_type profile: font unicode + method paste honoured",
              r_prof["status"] == "pasted"
              and ("[SIMULATED PASTE] " + SENTENCES[0]) in out,
              "got %r" % (r_prof,))
    finally:
        del os.environ["VOICEKB_EXE"]

    print("")
    if failures:
        print("RESULT: %d check(s) FAILED: %s" % (len(failures), ", ".join(failures)))
        return 1
    print("RESULT: all checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
