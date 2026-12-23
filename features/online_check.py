"""Online second opinion — external AI via the owner's VPS gateway.

Owner design (2026-12-22): NO AI model is installed on the VPS.
The VPS is a very light gateway (auth, rate limit, cache); the AI
itself is an external free/paid API behind it, swappable without
touching the app. The app only ever talks to the gateway.

Contract:
- Default OFF. No network call unless the user enabled online
  check AND a gateway URL + key are configured.
- Only uncertain sentences are sent (see learning.needs_online),
  never the whole document by default.
- Any failure (offline, timeout, bad reply) falls back silently
  to the offline result — online is a bonus, never a dependency.
- Replies are suggestions only; accept-only, never auto-fix.
  Learned pairs from AI replies go through learning.LearnedStore
  validation before they can affect other users.
"""
from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass, field


@dataclass
class OnlineConfig:
    enabled: bool = False
    gateway_url: str = ""       # owner's VPS, e.g. https://…/v1
    api_key: str = ""           # gateway key, never a provider key
    timeout: float = 8.0
    daily_limit: int = 50       # free-tier guard, enforced gateway-side too

    @property
    def ready(self) -> bool:
        return bool(self.enabled and self.gateway_url and self.api_key)


@dataclass
class OnlineSuggestion:
    wrong: str
    right: str
    lang: str = "bn"
    explanation: str = ""


class OnlineProvider:
    """Interface every provider/gateway adapter implements."""

    name = "base"

    def check_sentence(self, sentence: str, lang: str,
                       task: str = "check") -> list[OnlineSuggestion]:
        raise NotImplementedError


class NullProvider(OnlineProvider):
    """Used when online check is off/unconfigured: never calls out."""

    name = "null"

    def check_sentence(self, sentence, lang, task="check"):
        return []


class GatewayProvider(OnlineProvider):
    """Talks to the owner's VPS gateway (provider-agnostic JSON).

    Request : {"task": "check"|"tone"|"rewrite"|"translate",
               "lang": "bn", "text": "<one sentence>"}
    Response: {"suggestions": [{"wrong": …, "right": …,
               "lang": …, "explanation": …}]}
    The gateway maps this to whichever external API is configured
    server-side (free tier first, paid later) — swapping providers
    needs no app update.
    """

    name = "gateway"

    def __init__(self, config: OnlineConfig, opener=None):
        self.config = config
        self._opener = opener or urllib.request.urlopen

    def check_sentence(self, sentence, lang, task="check"):
        if not self.config.ready or not sentence.strip():
            return []
        body = json.dumps({"task": task, "lang": lang,
                           "text": sentence}).encode("utf-8")
        req = urllib.request.Request(
            self.config.gateway_url.rstrip("/") + "/check",
            data=body, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.config.api_key}"})
        try:
            with self._opener(req, timeout=self.config.timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except Exception:
            return []           # silent offline fallback
        out = []
        for s in data.get("suggestions", []):
            wrong, right = str(s.get("wrong", "")), str(s.get("right", ""))
            if wrong and right and wrong.lower() != right.lower():
                out.append(OnlineSuggestion(
                    wrong, right, str(s.get("lang", lang)),
                    str(s.get("explanation", ""))))
        return out


def get_provider(config: OnlineConfig | None) -> OnlineProvider:
    if config and config.ready:
        return GatewayProvider(config)
    return NullProvider()


def learn_from_online(store, suggestions: list[OnlineSuggestion]) -> int:
    """Distil AI teaching into the offline store (validation inside)."""
    n = 0
    for s in suggestions:
        if store.learn(s.wrong, s.right, s.lang, source="ai",
                       save=False):
            n += 1
    if n:
        store.save()
    return n
