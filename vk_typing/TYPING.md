# Typing-at-cursor + font handling (Track 3)

> Update 2026-12-22: Bijoy conversion is now built in
> (features/bijoy.py, pure Python, round-trip-verified with
> Unicode fallback); the legacy-font-converter dependency
> described below was removed. Per-language fonts + Bijoy
> output choice live in settings (features/fonts.py).

Voice-typing keyboard, Windows PC app, v1 Bengali + English.
The recogniser always produces **Unicode**. This module converts it for
the foreground app and types it at the cursor.

## Rule (Mim, corrected twice)

- **Desktop apps** (Word, Notepad, WhatsApp desktop, …) → **SutonnyMJ** (Bijoy codes)
- **Any browser** → **Unicode always** (SutonnyMJ typed into a browser form
  arrives as English gibberish)
- A **one-tap toggle** in the app UI overrides the auto choice
  (`set_target_override("browser" | "desktop")` / `clear_target_override()`).

## Files

| File | What it does |
|---|---|
| `app/vk_typing/typer.py` | `type_text(text)`, `paste_text(text)`, `type_for_target(text, target=None)`; platform detection |
| `app/vk_typing/fonts.py` | `to_sutonny(text)`, `to_unicode(text)`, `convert_for_target(text, target)`, `roundtrip_ok(text)` |
| `app/vk_typing/target.py` | `detect_target_app()`, `resolve_target()`, `set/clear/get_target_override()` |
| `app/vk_typing/test_typing.py` | Self-test (see Verification) |
| `app/vk_typing/requirements.txt` | `legacy-font-converter==0.1.3`, `pynput==1.8.2` (pywin32: Windows only, on his PC) |
| `app/vk_typing/__init__.py` | Public re-exports |

Environment: `app/.venv/` (Python 3.12.3 venv on this VM) holds the
installed packages. On his PC the app installs the same
`requirements.txt` plus `pywin32`.

## How it works

```
recognised Unicode text
  -> target.resolve_target()            # override, else detect foreground app
  -> fonts.convert_for_target(text, target)
        desktop -> to_sutonny()         # legacy-font-converter 0.1.3
        browser -> unchanged Unicode
  -> typer.type_text(converted)         # pynput Controller().type()
        or typer.paste_text(converted)  # clipboard + Ctrl+V fallback
```

One call does the whole chain: `type_for_target(text)` (target=None =
auto-resolve). Empty text is a no-op.

### Typing

- **Windows (real code, runs on his PC):** `pynput.keyboard.Controller().type(text)`
  sends real Unicode keystrokes to the focused app — no clipboard, no focus
  change. `paste_text()` uses `win32clipboard` (CF_UNICODETEXT) + Ctrl+V.
- **Linux (this VM — no GUI target, no X server):** simulated. If `xdotool`
  is present it is used for a real `xdotool type`; on this VM `xdotool`,
  `xclip` and `xsel` are all **absent**, so typing prints
  `[SIMULATED TYPE] <text>` (and appends it to `~/.voicekb-typing-sim.log`).
  The Windows path is real, not a stub — only the Linux branch simulates.

### Foreground-app detection

- **Windows (real):** pywin32 — `win32gui.GetForegroundWindow()` + owning
  process exe via `win32process`. Exe or window class in the known-browser
  lists (chrome/msedge/firefox/brave/opera/vivaldi/arc, classes
  `Chrome_WidgetWin_1`, `MozillaWindowClass`) → `"browser"`, else `"desktop"`.
- **Linux (stub):** `VOICEKB_TARGET` env override (for tests), else `xdotool`
  window name if present, else `"desktop"`. Never raises — any error falls
  back to `"desktop"` (SutonnyMJ default).

### safe_type() — the call the app loop uses (2026-11-28 any-app audit)

`typer.safe_type(text, target=None, expected_hwnd=None, ...)` returns
`{"status", "method", "detail"}` and types NOTHING when a guard fires:
- **Password field** (Windows native apps): `is_password_field()`
  (ES_PASSWORD style via `AttachThreadInput`) → status
  `blocked-password`, both type and paste refused. Browser password
  fields are NOT detectable from outside — the review dialog is the
  guard there.
- **Elevated window** (UIPI): `is_foreground_elevated()` (process
  token) → `blocked-elevated` + warning, instead of typing that
  Windows would silently drop.
- **Focus changed**: if `expected_hwnd` (captured when the review
  dialog opened) differs from the current foreground window, status
  `focus-changed` — the text cannot land in the wrong app. Unknown
  handles (Linux) skip the check, never block on a guess.
- **Long text**: over `long_text_threshold` chars (default 500,
  config) → paste instead of typing; typed text goes in 200-char
  chunks (20 ms breather) so apps do not drop characters.
- **Terminal**: newlines become spaces (`prepare_text_for_class`) —
  a newline in a console acts as Enter and could run a command.
- **Per-app profiles**: config `app_profiles` — `{exe: {"font",
  "method"}}`, honoured via `target.get_profile_for_exe()`.
- **Clipboard**: `paste_text()` snapshots the clipboard first and
  restores it 250 ms after Ctrl+V (the target app reads it
  asynchronously) — pasting no longer eats the user's clipboard.

App classes (`target.classify_exe`, pure function): desktop (Notepad,
Word, Excel, PowerPoint) → SutonnyMJ; browser (Chrome/Edge/Firefox,
Electron apps, Telegram/Zoom/Messenger, Outlook/Thunderbird — text
leaves the PC or the font stack cannot render Bijoy codes) → Unicode;
terminal (wt/cmd/PowerShell) → Unicode + newline rule. Full per-app
table: `UNIVERSAL.md` §6.

**Focus bug fixed in the same pass (main.py):** `ReviewDialog` emits
`type_requested` BEFORE it closes, so typing immediately would have
landed in the dialog itself. Typing is now deferred 150 ms with
`QTimer.singleShot` until after the dialog closes. Also fixed:
`on_transcript_ready` defaulted `target="desktop"`, forcing SutonnyMJ
even in a browser — now `None` (auto-detect).

## Verification (run on this VM, 2026-11-27)

Command:

```
cd ~/workspace/goals/goal/app && .venv/bin/python -m vk_typing.test_typing
```

Environment: Python 3.12.3, `legacy-font-converter 0.1.3`, `pynput 1.8.2`,
platform `linux`, converter available: `True`. Install note: system pip
refused (`externally-managed-environment`, PEP 668), so the packages went
into `app/.venv/` — that is the correct fix, not a workaround.

Ground truth first: the library author's own known pair (from the
library's `__main__` self-test) converts correctly **both** ways —
`to_unicode()` and `to_sutonny()` both PASS. The forward conversion
is trustworthy.

### Round-trip table — Unicode → SutonnyMJ → Unicode (5 test sentences)

| # | Sentence (Unicode in) | Round-trip exact? |
|---|---|---|
| 1 | আমি আজ সকালে দোকানের জন্য তিনটা নতুন প্রোডাক্ট দেখেছি। | **PASS** |
| 2 | এই হেডফোনের দাম পয়তাল্লিশ ডলার, রেটিং ছিয়ানব্বই শতাংশ। | **PASS** |
| 3 | ShopMartify-তে এখন ঊনপঞ্চাশটা প্রোডাক্ট আছে। | **FAIL** — see below |
| 4 | আগামীকাল সকাল নয়টায় মিটিং আছে, দেরি করো না। | **PASS** |
| 5 | ভিডিওটা ইউটিউবে লাইভ হয়েছে, ফেসবুকেও শেয়ার করতে হবে। | **PASS** |

Result: **4/5 pass. 1 failure, not hidden.**

### The sentence-3 failure — root cause (library limitation, not this code)

- Forward leg is **correct**: `to_sutonny()` gives
  `ShopMartifyÑ†Z GLb EbcÂvkUv cÖোWvK&U Av†Q|` — `ShopMartify`
  passes through byte-for-byte, verified by a dedicated check.
- Reverse leg corrupts it: `to_unicode()` returns
  `ঝযড়ঢ়গধৎঃরভু-তে এখন …` — the Latin word becomes Bengali gibberish
  (first diff at char 0: `'S'` U+0053 → `'ঝ'` U+099D).
  `to_unicode("Hello")` → `'ঐবষষড়'` shows the same thing.
- Why: SutonnyMJ codes **are** ASCII bytes, so on the reverse leg
  `legacy-font-converter` 0.1.3 cannot tell Latin text apart from
  SutonnyMJ codes. There is no signal in the input to distinguish them
  (a genuine SutonnyMJ token like `GLb` is also plain ASCII letters),
  so no safe heuristic fix exists — any "protect English words" rule
  would corrupt real SutonnyMJ tokens. Deliberately **not** papered over.
- **Impact: none on the typing path.** The app only ever runs the
  forward leg (Unicode → SutonnyMJ → type), which is correct for all 5
  sentences including mixed Latin+Bengali. The reverse leg
  (`to_unicode`) is only for converting legacy text back to Unicode,
  where mixed English words are genuinely ambiguous for this library.
  Pure SutonnyMJ input converts back correctly (library known pair PASS).

### Other checks (all PASS)

- `convert_for_target()`: desktop → SutonnyMJ, browser → Unicode unchanged,
  desktop ≠ browser output, bad target raises `ValueError`.
- Target detection + override: detects `"desktop"` on this VM (Linux stub),
  override `"browser"`/`"desktop"` wins, clear restores auto, bad override
  raises `ValueError`.
- Simulated typing: `type_text()` prints `[SIMULATED TYPE] <sentence 3>`,
  `paste_text()` prints `[SIMULATED PASTE] <sentence 3>`, empty text
  produces no output.
- End-to-end glue (manual check): `type_for_target()` with override
  `"browser"` typed the Unicode sentence; with `"desktop"` typed the
  SutonnyMJ sentence (`Avwg AvR mKv†j …`).
- `py_compile` on all 5 Python files: OK.
- Self-test exit code is **1** because of the sentence-3 FAIL — that is
  intentional and honest; the failure is the documented library limitation
  above, not a code bug.

### App-class matrix + safe_type guards (2026-11-28 any-app audit)

New test sections 5–6 (see the module docstring): 25 exe
classifications, the terminal newline rule, per-app profiles, and the
`safe_type` guards (long-text paste, 500-char threshold edge, empty
text, focus-check skip on Linux, terminal + profile paths).
**Result: 68 pass, 1 fail** — the fail is the same sentence-3
round-trip library limitation above; the 19/20 baseline is preserved.
Windows-only checks (ES_PASSWORD detection, UIPI elevation, real
clipboard save/restore) are SKIPPED in the test with a plain note —
never faked as PASS. `py_compile` OK on all edited files; config
round-trip for the 4 new fields (`password_guard`,
`paste_long_text`, `long_text_threshold`, `app_profiles`) verified,
bad values rejected.

### Fallback if the converter cannot be installed

`legacy-font-converter` **did** install (0.1.3, verified above), so no
fallback is in effect. If it ever fails to import, `fonts.py` degrades
to identity (text returned unchanged, warning logged) so typing keeps
working in Unicode — but SutonnyMJ output is then unavailable. That
fallback is defensive code only; it was not exercised.

## What is placeholder / stub

- **Linux typing is simulated** (`typer._type_linux` / `_paste_linux`) —
  no GUI target exists on this VM; `xdotool`/`xclip`/`xsel` are not installed.
- **Linux target detection is a stub** (`target._detect_linux`) — env
  override or `xdotool`, else `"desktop"`.
- **Windows paths are real code, not stubs** (`pynput` typing,
  `win32clipboard` paste, pywin32 foreground detection) — but they
  import `pynput`/`pywin32` lazily inside the Windows branch, so the
  modules import cleanly on Linux.

## What could NOT be verified here (needs his PC)

- Real keystrokes landing in Word / a browser / WhatsApp on Windows.
- Real foreground-app detection via pywin32 (no Windows, no pywin32 here).
- That SutonnyMJ output renders correctly in a SutonnyMJ font on screen
  (conversion bytes verified against the library's known pair; visual
  rendering needs a Windows font installed).
- `pynput` import on Linux fails without an X server
  (`DisplayNameError`) — expected on a headless VM; it is imported
  lazily only on the Windows path, so this does not affect the app.
