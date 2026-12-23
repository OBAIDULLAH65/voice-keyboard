#!/usr/bin/env python3
"""Fonts + Bijoy tests (owner request 2026-12-22).

Covers: Unicode<->Bijoy conversion (conjuncts, reph, pre-kars,
split kars, chandrabindu, hasant, digits, mixed text), round-trip
over the whole Bengali dictionary corpus in the repo, the
never-spoil safe fallback, per-language font settings (generic
for every language), bundled Hind Siliguri (OFL) presence, and
the insert path (safe_type with fakes: Bijoy only when explicitly
selected, Unicode by default). Qt parts run when PySide6 exists
(Windows CI); headless they are reported as skipped, never faked.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from features.bijoy import (  # noqa: E402
    UnmappableError, bijoy_to_unicode, canonical_bengali,
    unicode_to_bijoy, unicode_to_bijoy_safe)
from features import fonts as fontmod  # noqa: E402

FAILURES = []
CHECKS = [0]


def check(name, ok, detail=""):
    CHECKS[0] += 1
    print(("PASS  " if ok else "FAIL  ") + name
          + ((" -- " + detail) if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


def rt(text):
    return bijoy_to_unicode(unicode_to_bijoy(text)) == \
        canonical_bengali(text)


# Known Bijoy spellings (published converter examples / charts).
KNOWN = {
    "আমার": "Avgvi",
    "আমার সোনার বাংলা": "Avgvi ‡mvbvi evsjv",
    "বাংলাদেশ": "evsjv‡`k",
    "সরকার": "miKvi",
    "ধর্ম": "ag©",
    "কর্ম": "Kg©",
    "প্রকাশ": "cÖKvk",
    "কিন্তু": "wKš‘",
    "ক্ষমা": "¶gv",
    "শিক্ষা": "wk¶v",
    "কর্ত্রী": "KÎ©x",
    "ক্রি": "wµ",
    "আমি": "Avwg",
    "বাংলা": "evsjv",
}


def test_known_spellings():
    for uni, bijoy in KNOWN.items():
        check("forward %r -> %r" % (uni, bijoy),
              unicode_to_bijoy(uni) == bijoy,
              "got %r" % unicode_to_bijoy(uni))
        check("reverse %r -> %r" % (bijoy, uni),
              bijoy_to_unicode(bijoy) == canonical_bengali(uni),
              "got %r" % bijoy_to_unicode(bijoy))


CONJUNCT_WORDS = [
    # ক্ষ জ্ঞ ত্র স্ত্র ঙ্গ ঞ্চ ট্ট দ্ধ and every other conjunct class
    "ক্ষমা", "শিক্ষা", "জ্ঞান", "বিজ্ঞান", "ছাত্র", "পত্র", "মন্ত্রী",
    "স্ত্রী", "বস্ত্র", "অঙ্ক", "অঙ্গ", "সঙ্গীত", "পঞ্চ", "মঞ্চ",
    "অঞ্চল", "ট্ট", "ছোট্ট", "দ্বন্দ্ব", "উদ্দেশ্য", "বিদ্যা",
    "সত্য", "মিথ্যা", "অন্ন", "পণ্য", "ধন্য", "বিশ্ববিদ্যালয়",
    "সূক্ষ্ম", "সংক্রান্ত", "ফেব্রুয়ারি", "খণ্ড", "ব্রাহ্মণ",
    "দারিদ্র্য", "ব্যক্তিত্ব", "অস্তিত্ব", "মহত্ত্ব", "কর্তৃত্ব",
    "স্বত্ব", "যুক্তি", "শক্তি", "ভক্তি", "মুক্তি", "সৃষ্টি",
    "দৃষ্টি", "বৃষ্টি", "কৃষ্টি", "হৃদয়", "কৃষ্ণ", "গুরু",
    "শুরু", "রূপরেখা", "উল্লেখ", "কল্যাণ", "দুঃখ", "ব্যাংক",
    "অ্যাকাউন্ট", "র‌্যাব", "দ্যুতি", "জ্যোতি", "ত্যাগ",
    "ক্ষেত্র", "নেত্র", "যন্ত্র", "ম্প্র", "ন্ত্র", "স্ক্র",
    "ষ্ট", "ষ্ঠ", "ষ্ণ", "শ্চ", "শ্ছ", "ল্ক", "ল্গ", "ল্প",
    "ম্ফ", "ম্ভ", "ন্দ", "ন্ধ", "ন্ত", "স্থ", "স্ন", "স্ম",
    "হ্ম", "হ্ন", "দ্ম", "ত্ম", "গ্ন", "গ্ম", "ক্ম", "ক্স",
    "জ্জ", "জ্ঝ", "ঞ্ছ", "ঞ্জ", "ণ্ট", "ণ্ঠ", "ণ্ড", "ত্ত",
    "ত্থ", "দ্দ", "ব্দ", "ব্ধ", "ব্জ", "প্ট", "প্ত", "প্প",
    "প্স", "ল্ট", "ল্ড", "ল্ফ", "স্খ", "স্ট", "স্ফ", "গ্দ",
    "গ্ধ", "ক্ক", "ক্ট", "ক্ত", "ড্ড", "ন্ঠ", "ন্ড", "ন্স",
]

REPH_WORDS = [
    "কর্ম", "ধর্ম", "অর্থ", "কার্তিক", "কীর্তি", "বার্তা",
    "সূর্য", "কার্য", "ধর্মের", "নির্দোষ", "সর্বোচ্চ", "কর্তা",
    "বর্তমান", "অর্জন", "গর্জন", "মূর্তি", "কীর্তন", "ধার্মিক",
    "কর্মী", "শর্মা", "বর্মা", "হর্য", "তর্ক", "বর্ক", "মার্ক",
]

KAR_WORDS = [
    # i-kar with clusters, e/ai/o/ou kars, u/uu special forms
    "কি", "ক্রি", "স্ত্রী", "ব্যক্তি", "কৃষি", "কে", "কৈশোর",
    "কোথায়", "কৌশল", "ঔষধ", "ঐতিহ্য", "গুণ", "শুভ", "হুম",
    "রূপ", "কূপ", "স্তূপ", "কিন্তু", "বস্তু", "চাঁদ", "হ্যাঁ",
    "কেঁদে", "বাঁশি", "ফাঁসি", "আঁখি", "কাঁটা", "হাঁস",
    "অংক", "বাংলা", "সংসার", "দুঃখ", "নিঃশ্বাস",
]

SENTENCES = [
    "আমি আজ সকালে দোকানের জন্য তিনটা নতুন প্রোডাক্ট দেখেছি।",
    "এই হেডফোনের দাম পয়তাল্লিশ ডলার, রেটিং ছিয়ানব্বই শতাংশ।",
    "আগামীকাল সকাল নয়টায় মিটিং আছে, দেরি করো না।",
    "আল্লাহ, আব্দুর রহিম, তার মা-বাবা ও স্ত্রী কে জান্নাতুল "
    "ফিরদাউস দান করুন, আমীন।",
    "আমি ১২৩ টাকা দিলাম, আরও ৪৫৬ টাকা বাকি।",
    "সরকারি অফিসে আবেদনপত্র জমা দিতে হবে।",
    "বিশ্ববিদ্যালয়ের ছাত্রছাত্রীরা পরীক্ষায় অংশ নেবে।",
    "কৃষক মাঠে ধান কাটছেন, আকাশে মেঘ জমেছে।",
]


def test_roundtrip_words():
    for group, words in (("conjunct", CONJUNCT_WORDS),
                         ("reph", REPH_WORDS),
                         ("kar", KAR_WORDS),
                         ("sentence", SENTENCES)):
        bad = [w for w in words if not rt(w)]
        check("%s round-trip %d/%d" % (group, len(words) - len(bad),
                                       len(words)),
              not bad, "bad: %r" % (bad[:5],))


def test_mixed_and_edge():
    mixed = "আমি ShopMartify-তে যাবো, দাম 123 টাকা!"
    converted, ok, _ = unicode_to_bijoy_safe(mixed)
    check("mixed bn/en forward keeps English + digits",
          ok and "ShopMartify" in converted and "123" in converted,
          repr(converted))
    check("pure English unchanged",
          unicode_to_bijoy("Hello World 123") == "Hello World 123")
    check("empty unchanged", unicode_to_bijoy("") == ""
          and bijoy_to_unicode("") == "")
    check("Bengali digits -> ASCII codes, back to Bengali digits",
          unicode_to_bijoy("০১২৩৪৫৬৭৮৯") == "0123456789"
          and bijoy_to_unicode("0123456789") == "০১২৩৪৫৬৭৮৯")
    check("danda <-> |", unicode_to_bijoy("শেষ।") == "‡kl|"
          and bijoy_to_unicode("‡kl|") == "শেষ।")
    check("punctuation passes through forward",
          unicode_to_bijoy("কেমন আছো? ভালো, ধন্যবাদ!")
          .endswith("!"))
    # Never spoil: unmappable Bengali -> original Unicode back.
    text, ok, reason = unicode_to_bijoy_safe("ঌকার লেখা")
    check("unmappable falls back to original Unicode",
          not ok and text == "ঌকার লেখা", reason)
    try:
        unicode_to_bijoy("ঌ")
        check("unmappable raises in strict converter", False)
    except UnmappableError:
        check("unmappable raises in strict converter", True)
    try:
        unicode_to_bijoy(123)
        check("non-str raises TypeError", False)
    except TypeError:
        check("non-str raises TypeError", True)
    # Decomposed forms found in real text.
    check("decomposed আ/ো/ৌ canonicalise and round-trip",
          rt("অামি") and rt("তোমার") and rt("যৌন"))
    check("explicit hasant word-final round-trips", rt("হির্"))
    # Typographic punctuation is a Bijoy glyph code (“ = ু, — = ্ত,
    # … = ৃ): it must become its ASCII equivalent, never pass
    # through and render as a Bengali glyph in SutonnyMJ.
    for text, punct in (("“বাংলা”", '"'), ("‘বাংলা’", "'"),
                        ("বাংলা—ইংরেজি", "--"),
                        ("বাংলা–ইংরেজি", "-"),
                        ("বাংলা…", "...")):
        converted, ok, _ = unicode_to_bijoy_safe(text)
        check("typographic punct %r -> %r" % (text, punct),
              ok and punct in converted
              and not any(c in converted for c in "“”‘’—–…"),
              repr(converted))
    # Other Bijoy-code codepoints (© = reph, ™ = দ্) have no safe
    # punctuation equivalent: refuse, keep original Unicode.
    text, ok, _ = unicode_to_bijoy_safe("বাংলা © ২০২৬")
    check("Bijoy-code char falls back to original Unicode",
          not ok and text == "বাংলা © ২০২৬")


def test_corpus_roundtrip():
    words = []
    data = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "data")
    for fname in ("bn_freq.txt", "bn_extra.txt", "bn_BD.dic"):
        with open(os.path.join(data, fname), encoding="utf-8",
                  errors="ignore") as fh:
            for line in fh:
                parts = line.strip().split()
                if not parts:
                    continue
                w = parts[0].split("/")[0]
                if w and all("\u0980" <= c <= "\u09ff"
                             or c in "\u200c\u200d" for c in w):
                    words.append(w)
    words = list(dict.fromkeys(words))
    exact = fallback = spoiled = 0
    for w in words:
        converted, ok, _reason = unicode_to_bijoy_safe(w)
        if ok:
            if bijoy_to_unicode(converted) == canonical_bengali(w):
                exact += 1
            else:
                spoiled += 1
        else:
            # Safe fallback must return the word untouched.
            if converted == w:
                fallback += 1
            else:
                spoiled += 1
    rate = 100.0 * exact / max(1, len(words))
    print("corpus: %d words, exact round-trip %d (%.3f%%), "
          "safe Unicode fallback %d, spoiled %d"
          % (len(words), exact, rate, fallback, spoiled))
    check("corpus round-trip >= 99.9%% (%d words)" % len(words),
          rate >= 99.9, "rate %.3f" % rate)
    check("corpus never spoils a word", spoiled == 0)


def test_font_settings():
    check("bn default is bundled Hind Siliguri",
          fontmod.font_for({}, "bn") == "Hind Siliguri")
    check("en default Calibri", fontmod.font_for({}, "en") == "Calibri")
    check("hi/ur/ar defaults exist (generic mechanism)",
          fontmod.font_for({}, "hi") and fontmod.font_for({}, "ur")
          and fontmod.font_for({}, "ar"))
    check("unknown language still gets generic choices",
          len(fontmod.font_choices("tl")) >= 2)
    check("bn choices include Unicode + Bijoy fonts",
          "Noto Sans Bengali" in fontmod.font_choices("bn")
          and "SutonnyMJ" in fontmod.font_choices("bn")
          and "Sonar Bangla" in fontmod.font_choices("bn"))
    check("chosen font honoured, locale normalised",
          fontmod.font_for({"bn": "Nikosh"}, "bn-BD") == "Nikosh")
    check("any installed font name allowed",
          fontmod.font_for({"bn": "My Custom Font"},
                           "bn") == "My Custom Font")
    check("sanitise strips control chars / bounds length",
          fontmod.sanitise_font_name("A\x01B") == "AB"
          and len(fontmod.sanitise_font_name("x" * 200)) == 80
          and fontmod.sanitise_font_name(None) == "")
    check("Bijoy font detection",
          fontmod.is_bijoy_font("SutonnyMJ")
          and fontmod.is_bijoy_font("Sonar Bangla")
          and not fontmod.is_bijoy_font("Hind Siliguri")
          and fontmod.encoding_for_font("SutonnyMJ") == "bijoy"
          and fontmod.encoding_for_font("Nikosh") == "unicode")
    paths = fontmod.bundled_font_paths()
    check("bundled Hind Siliguri files present",
          all(os.path.isfile(p) and os.path.getsize(p) > 50000
              for p in paths), repr(paths))
    licence = os.path.join(fontmod.bundled_font_dir(),
                           "OFL-HindSiliguri.txt")
    with open(licence, encoding="utf-8") as fh:
        head = fh.read(400)
    check("bundled font licence is OFL 1.1",
          "SIL Open Font License" in head and "Indian Type Foundry"
          in head)
    # No proprietary font files bundled anywhere in data/fonts.
    bundled = os.listdir(fontmod.bundled_font_dir())
    check("no SutonnyMJ/Sonar Bangla font file bundled",
          not any("sutonny" in f.lower() or "sonar" in f.lower()
                  for f in bundled), repr(bundled))


def test_config_fonts():
    from ui.config import Config
    cfg = Config(data={})
    check("config defaults: Unicode output, bn Hind Siliguri",
          cfg.output_encoding == "unicode" and not cfg.bijoy_output()
          and cfg.font_for("bn") == "Hind Siliguri"
          and cfg.effective_font_mode() == "unicode")
    cfg.update({"fonts": {"bn": "Nikosh", "en": "Arial",
                          "hi": "Mangal"},
                "output_encoding": "bijoy"})
    check("config per-language fonts + Bijoy output",
          cfg.font_for("bn") == "Nikosh"
          and cfg.font_for("en") == "Arial"
          and cfg.font_for("hi") == "Mangal"
          and cfg.bijoy_output()
          and cfg.effective_font_mode() == "sutonnymj")
    legacy = Config(data={"font_mode": "sutonnymj"})
    check("legacy font_mode=sutonnymj still means Bijoy",
          legacy.bijoy_output()
          and legacy.effective_font_mode() == "sutonnymj")
    legacy2 = Config(data={"font_mode": "sonar_bangla"})
    check("legacy font_mode=sonar_bangla still means Bijoy",
          legacy2.bijoy_output())
    try:
        cfg.update({"output_encoding": "klingon"})
        check("bad output_encoding rejected", False)
    except ValueError:
        check("bad output_encoding rejected", True)
    try:
        cfg.update({"fonts": "Nikosh"})
        check("non-dict fonts rejected", False)
    except ValueError:
        check("non-dict fonts rejected", True)


def test_insert_path():
    from vk_typing import fonts as vk_fonts, typer
    check("convert_for_target desktop/browser = Unicode",
          vk_fonts.convert_for_target("আমি", "desktop") == "আমি"
          and vk_fonts.convert_for_target("আমি", "browser") == "আমি")
    check("convert_for_target sutonny = Bijoy codes",
          vk_fonts.convert_for_target("আমি", "sutonny") == "Avwg")
    check("to_sutonny unmappable inserts Unicode unchanged",
          vk_fonts.to_sutonny("ঌকার") == "ঌকার")

    sent = []
    real_type, real_paste = typer.type_text, typer.paste_text
    typer.type_text = lambda t: sent.append(("type", t))
    typer.paste_text = lambda t: sent.append(("paste", t))
    # Deterministic fakes for the OS guards/foreground lookup:
    # on a real Windows runner there is no meaningful foreground
    # app, and VOICEKB_EXE is honoured only on Linux.
    from vk_typing import target as vk_target
    real_guards = (typer.is_password_field,
                   typer.is_foreground_elevated,
                   typer.get_foreground_hwnd,
                   vk_target.get_foreground_exe,
                   vk_target.detect_target_class,
                   vk_target.resolve_target)
    typer.is_password_field = lambda: False
    typer.is_foreground_elevated = lambda: False
    typer.get_foreground_hwnd = lambda: None
    vk_target.get_foreground_exe = lambda: os.environ.get(
        "VOICEKB_EXE", "").strip().lower()
    vk_target.detect_target_class = lambda: "desktop"
    vk_target.resolve_target = lambda: "desktop"
    try:
        r = typer.safe_type("আমার সোনার বাংলা", font_mode="unicode")
        check("safe_type default Unicode inserts Unicode",
              r["status"] == "typed"
              and sent[-1] == ("type", "আমার সোনার বাংলা"),
              repr(sent[-1:]))
        r = typer.safe_type("আমার সোনার বাংলা", font_mode="sutonnymj")
        check("safe_type Bijoy selected inserts Bijoy codes",
              r["status"] == "typed"
              and sent[-1] == ("type", "Avgvi ‡mvbvi evsjv"),
              repr(sent[-1:]))
        os.environ["VOICEKB_EXE"] = "winword.exe"
        try:
            r = typer.safe_type(
                "আমি", font_mode="unicode",
                app_profiles={"winword.exe": {"font": "sutonnymj"}})
            check("per-app profile Bijoy inserts Bijoy codes",
                  sent[-1] == ("type", "Avwg"), repr(sent[-1:]))
            r = typer.safe_type(
                "আমি", font_mode="sutonnymj",
                app_profiles={"winword.exe": {"font": "unicode"}})
            check("per-app profile Unicode overrides Bijoy mode",
                  sent[-1] == ("type", "আমি"), repr(sent[-1:]))
        finally:
            del os.environ["VOICEKB_EXE"]
        r = typer.safe_type("ঌকার লেখা", font_mode="sutonnymj")
        check("safe_type unmappable inserts original Unicode",
              sent[-1] == ("type", "ঌকার লেখা"), repr(sent[-1:]))
    finally:
        typer.type_text, typer.paste_text = real_type, real_paste
        (typer.is_password_field, typer.is_foreground_elevated,
         typer.get_foreground_hwnd, vk_target.get_foreground_exe,
         vk_target.detect_target_class,
         vk_target.resolve_target) = real_guards


def test_qt_settings_panel():
    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
    except Exception:
        print("SKIP  Qt settings/panel (PySide6 unavailable here; "
              "runs in Windows CI)")
        return
    app = QApplication.instance() or QApplication([])
    import tempfile
    from pathlib import Path
    from ui.config import Config
    from ui.settings import SettingsWindow
    with tempfile.TemporaryDirectory() as td:
        cfg = Config(Path(td) / "config.json")
        win = SettingsWindow(cfg)
        check("settings has bn/en font + encoding combos",
              win.bn_font_combo is not None
              and win.en_font_combo is not None
              and win.encoding_combo is not None)
        win.bn_font_combo.setCurrentText("Nikosh")
        win.en_font_combo.setCurrentText("Georgia")
        idx = win.encoding_combo.findData("bijoy")
        win.encoding_combo.setCurrentIndex(idx)
        win._on_save()
        check("settings save persists fonts + Bijoy encoding",
              cfg.font_for("bn") == "Nikosh"
              and cfg.font_for("en") == "Georgia"
              and cfg.output_encoding == "bijoy"
              and cfg.bijoy_output(),
              str(cfg.to_dict()))
        reloaded = Config(Path(td) / "config.json").load()
        check("fonts/encoding survive reload",
              reloaded.font_for("bn") == "Nikosh"
              and reloaded.output_encoding == "bijoy")
    # Panel renders with the chosen Bengali font (Unicode text).
    from features.bn_check import get_checker
    from ui.bn_check_panel import BnCheckPanel
    panel = BnCheckPanel("আমি বাংলাদেস যাবো", get_checker(),
                         fonts={"bn": "Hind Siliguri"})
    check("panel editor uses chosen Bengali font",
          "Hind Siliguri" in panel.editor.font().family(),
          panel.editor.font().family())
    panel2 = BnCheckPanel("আমি বাংলাদেস যাবো", get_checker(),
                          fonts={"bn": "SutonnyMJ"})
    check("panel never renders Unicode text in a Bijoy font",
          "Hind Siliguri" in panel2.editor.font().family(),
          panel2.editor.font().family())
    app.processEvents()


def main():
    test_known_spellings()
    test_roundtrip_words()
    test_mixed_and_edge()
    test_corpus_roundtrip()
    test_font_settings()
    test_config_fonts()
    test_insert_path()
    test_qt_settings_panel()
    print("")
    if FAILURES:
        print("RESULT: %d/%d checks FAILED: %s"
              % (len(FAILURES), CHECKS[0], ", ".join(FAILURES)))
        return 1
    print("RESULT: all %d checks passed." % CHECKS[0])
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
