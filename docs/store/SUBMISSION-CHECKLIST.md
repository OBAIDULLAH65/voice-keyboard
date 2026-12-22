# Microsoft Store Submission Checklist — Lingvox

Preparation only — nothing here has been submitted. [OWNER] = needs the
owner's action/money/identity. [READY] = prepared in this pack.

## 1. Developer account [OWNER]
- [ ] Create Microsoft developer account via
      storedeveloper.microsoft.com — "Get started for free"
      (owner-verified 2026-12-22: the account is now free; the old
      one-time registration fee was removed. Other/older signup
      paths may still show the old paid page — use the free path).
- [ ] Identity/tax/payout details if charging money (needed for paid apps
      or in-app purchases; free app still needs account verification).
- [ ] Decide publisher display name (shown on Store listing).

## 2. Reserve the name [OWNER, after account]
- [ ] Reserve app name **Lingvox** in Partner Center. If taken, fallbacks
      prepared earlier: Scriptly, Voxling (re-verify before use).
- [ ] Note: a web search on 2026-12-22 found no existing app named Lingvox,
      but Store name availability is only confirmed at reservation.

## 3. Package [READY to build / OWNER to approve final]
Options:
- **MSIX (recommended for Store):** package the app as MSIX; Store handles
  install/update/uninstall cleanly. Needs packaging work + signing via
  Partner Center identity. Decision doc: PACKAGING-MSIX-VS-EXE.md;
  manifest template: packaging/msix/AppxManifest.xml (placeholders
  only — identity values come from Partner Center).
- **EXE/MSI installer:** Store also accepts unpackaged Win32 installers
  hosted at a stable URL. Our current one-file double-click installer
  (professional window, no console, preserves settings/models on upgrade,
  verified in Windows CI) fits this route, but the installer URL must stay
  live and the installer must be silent-capable per Store requirements —
  verify current Partner Center rules before choosing.
- [ ] Final package built from a release branch, version number set,
      tested install → run → uninstall on a clean Windows machine/VM.
- [ ] Owner-laptop live test completed (dictation, in-place underline in
      Word/Excel/browser, accept-replace with Bengali conjuncts).

## 4. Store listing assets
- [x] [READY] Title, short/full description, features, keywords, category
      (Productivity), what's-new — see LISTING.md.
- [ ] Screenshots (PNG, 1366×768 minimum recommended; up to 10): 
      1) Word with red underline + correction card, 2) bubble + panel,
      3) Bengali explanation card, 4) dictation in progress,
      5) language packs/settings, 6) tone/style tools, 7) snippets/
      citations/essay tools. Use real screenshots, labelled honestly —
      no mockup presented as the running app.
- [ ] Store logo/icon: 300×300 (Store logo), plus app tile sizes as
      Partner Center requests (e.g. 71×71, 150×150, 310×310, 310×150).
      Final icon depends on the pending design choice [OWNER].
- [ ] Optional: promotional images / trailer video.

## 5. Privacy policy URL [OWNER hosting, READY text]
- [x] [READY] Policy text — PRIVACY-POLICY.md (fill [OWNER EMAIL] and
      [EFFECTIVE DATE]).
- [ ] Host it at a public URL (own domain/VPS page or GitHub Pages) and
      paste the URL into Partner Center. Required because the app uses
      microphone and optional network features.

## 6. Terms [READY text]
- [x] TERMS.md — fill [OWNER EMAIL], [EFFECTIVE DATE],
      [GOVERNING LAW JURISDICTION]. Can link as licence terms or use
      Microsoft's standard licence plus these terms where allowed.

## 7. Age rating questionnaire [OWNER answers, guidance READY]
Expected answers: no violence/sex/gambling/drugs; no user-to-user
communication; no sharing of user content; microphone use for dictation;
optional online feature off by default. Expected: Everyone / 3+.
Answer truthfully in the IARC questionnaire in Partner Center.

## 8. Pricing and availability [OWNER decision]
- [ ] Free core app (recommended launch) vs paid. Premium plan (online AI
      help) later via Store in-app purchases/subscriptions — design in
      ACCOUNT-FREEMIUM-DESIGN.md,
      not built; do not advertise premium until it exists.
- [ ] Markets: all markets, or start with Bangladesh/India + English-
      speaking markets. Language packs make worldwide listing sensible.
- [ ] Release date / gradual rollout choice.

## 9. Certification notes [READY]
Paste from HOW-IT-WORKS.md "Notes for Microsoft certification reviewers":
no account needed, quick test sentences, microphone purpose, offline core,
overlay explanation, data locations.

## 10. Common rejection reasons — how we avoid them
- **Privacy policy missing/inaccessible** → hosted URL, matches behaviour.
- **Claims not matching app** → listing claims only built features;
  plagiarism/AI-detector explicitly not claimed; 211 languages (208 packs + bn/en/hi core), not 269.
- **App crashes / incomplete** → CI-tested installer + owner-laptop test
  before submission; no placeholder buttons in release build.
- **Confusing permissions** → microphone purpose explained in listing,
  policy and certification notes; no background recording.
- **Name/trademark conflict** → Lingvox checked by web search; reserve
  early; fallback names ready.
- **Installer behaviour (Win32 route)** → one-file installer, no bundled
  offers, preserves user data on upgrade, clean uninstall.
- **Metadata quality** → real screenshots, correct category, no keyword
  stuffing beyond allowed search terms.

## Owner-action summary
1. Free developer account (storedeveloper.microsoft.com,
"Get started for free"). 2. Reserve "Lingvox".
3. Support/privacy email + host privacy policy URL. 4. Publisher name.
5. Pricing decision (free launch recommended). 6. Design/icon final choice.
7. Owner-laptop live test sign-off. 8. Governing-law jurisdiction for terms.

Everything else in this pack is prepared and paste-ready.
