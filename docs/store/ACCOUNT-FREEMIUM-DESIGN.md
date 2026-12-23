# Account & Freemium Design — Talkvia (design only, not built)

Design prepared 2026-12-22. No payment integration, no accounts, no
keys, no server changes exist or are authorised by this document.
Owner rules it must respect: $0 spend until revenue justifies more,
offline-first core, accept-only corrections, correct spelling never
flagged, text private by default, light app. Companion:
`docs/LEARNING-ARCHITECTURE.md` (online-help gateway + learning
loop) and `PACKAGING-MSIX-VS-EXE.md` (Store route).

## Principles

1. **The core is free and account-free, forever.** Voice typing,
   offline Bengali/English/Hindi checking, all 208 language packs
   (211 languages with core), writing tools, personal dictionary —
   no account, no licence check, no expiry. This is the product's
   trust promise and the listing already says so; paywalling the
   offline core later would break it.
2. **Premium pays only for things that cost us money per use.**
   That is essentially the optional online AI help (third-party API
   calls via the lightweight gateway) and, later, convenience sync.
   If a feature runs fully on-device, it stays free — charging for
   it would need DRM, which fights the light/private design.
3. **No server dependency for core.** Licence/account failure,
   gateway downtime, or the owner pausing the service must degrade
   to "offline core keeps working", never to a broken app.
4. **$0 until revenue.** Every option below is chosen so launch
   costs nothing beyond the owner's existing VPS and the free
   Microsoft developer account (storedeveloper.microsoft.com,
   "Get started for free").

## Proposed tiers (owner to approve prices; none set here)

- **Free:** everything offline, unlimited. Optional online help
  with a small monthly allowance while free API tiers last
  (allowance sized to real free-tier limits, honestly labelled —
  see LEARNING-ARCHITECTURE.md; free tiers are tiny, so the free
  allowance may be "a few sentences a day" or trial-only).
- **Premium (subscription, later):** larger/unlimited online AI
  help allowance, priority gateway routing to paid providers when
  they exist, and future conveniences that need a server (e.g.
  personal-dictionary/settings sync across PCs, team style guide).
  Premium must never unlock offline features retroactively.
- **No lifetime/paid-upfront tier at launch:** it creates a
  permanent obligation against per-call API costs we cannot yet
  measure.

## Licence validation options (in order of preference)

1. **Microsoft Store in-app purchase/subscription (preferred if
   Store route chosen).** Store handles payment, tax, refunds and
   entitlement; the app asks Windows whether the user owns the
   add-on. No accounts for us to run, no keys to leak, no payment
   code. Requires: MSIX/full-trust build (see packaging doc),
   Partner Center add-on setup, tax/payout details [OWNER], and
   testing entitlement in the packaged build. Works only for Store
   installs — direct EXE installs would show "Premium via Store"
   or a later alternative.
2. **Signed licence file/token (direct-distribution fallback).**
   Owner issues a token (e.g. after manual payment) that the app
   verifies offline with an embedded public key: no server, no
   account, works offline, $0. Weaknesses: token sharing, no
   revocation/expiry enforcement without phoning home, manual
   issuing does not scale. Acceptable only as a stopgap.
3. **Own account system on the VPS (last resort).** Email + password
   or magic-link accounts, gateway checks entitlement per online-
   help call. Most control, most cost: password security, abuse,
   support, privacy obligations, uptime. Only if sync/team features
   make accounts necessary anyway. Never required for offline core.

Explicitly rejected: always-online DRM, hardware fingerprinting,
ads/trackers, selling or mining user text, dark-pattern trials.

## How premium online help would flow (when built)

App (consent on, uncertain sentence only) → gateway on owner's VPS
(no AI model on the VPS; provider-swappable) → entitlement check
(Store add-on status passed as a signed claim, or token) → free/
premium allowance counter → third-party provider → verified
correction returns and is learned offline, so repeat cases stop
costing calls. Rate limits per user protect the free tiers; when
allowance runs out the app says so plainly and offline checking
continues. Provider and data-retention terms are named before
consent, per the privacy policy.

## Privacy commitments (must stay true in any tier)

- No account, no telemetry, no ads in the free core.
- Online help sends only the sentence being checked, only with
  consent, only when the offline engine is unsure.
- Learned corrections are wrong→right pairs, benchmark-validated
  before global rollout; personal dictionary never leaves the PC
  unless a future sync feature is explicitly turned on.
- Premium changes allowances, never privacy: paying users' text is
  not retained or sold either.

## Open owner decisions

1. Store-first (option 1) vs free direct distribution first
   (option 2 stopgap, premium later).
2. Free online-help allowance size vs honest free-tier limits, and
   provider order (still undecided — see LEARNING-ARCHITECTURE.md).
3. Premium price and whether sync/team features are wanted at all.
4. Publisher display name, support email, tax/payout setup if
   charging (Partner Center [OWNER] steps in the checklist).

## Not built / not claimed

No accounts, payments, subscriptions, licence checks, sync, or team
features exist in the app today. Listing and terms already avoid
advertising premium as available; keep it that way until it ships.
