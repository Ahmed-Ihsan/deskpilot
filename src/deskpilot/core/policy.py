"""Deterministic safety policy (HLD §4.8).

Decides AUTO / CONFIRM / DENY for one agent step. The decision depends only on
the action and the observed context, never on ``step.risk`` (the model's own
opinion, display only). Pure functions, no I/O, no model calls.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from deskpilot.core.schemas import Action, Step
from deskpilot.events import Decision

# ---------------------------------------------------------------- normalization

_ALIASES: dict[str, str] = {
    "enter": "return",
    "kp_enter": "return",
    "esc": "escape",
    "del": "delete",
    "control": "ctrl",
    "super": "super",
    "meta": "super",
    "win": "super",
}
_MODIFIER_ORDER: tuple[str, ...] = ("ctrl", "alt", "shift", "super")


def normalize_combo(combo: str) -> str:
    """Return a canonical key combo, e.g. ``"Control+Enter"`` -> ``"ctrl+return"``."""
    parts = [p.strip() for p in combo.lower().split("+")]
    parts = [_ALIASES.get(p, p) for p in parts if p]
    modifiers = [m for m in _MODIFIER_ORDER if m in parts]
    keys = [p for p in parts if p not in _MODIFIER_ORDER]
    return "+".join(modifiers + keys)


# ---------------------------------------------------------------- patterns

_DANGEROUS_SHELL = re.compile(
    r"\bsudo\b"
    r"|\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r"
    r"|\bmkfs"
    r"|\bdd\s+if="
    r"|chmod\s+-R\s+777\s+/"
    r"|:\(\)\s*\{"
    r"|(curl|wget)[^|]*\|\s*(ba|z)?sh"
    r"|>\s*/dev/sd",
    re.IGNORECASE,
)
_PASSWORD_CONTEXT = re.compile(
    r"password|passwd|passphrase|كلمة المرور|كلمة السر",
    re.IGNORECASE,
)
_BLOCKED_APP_TERMS: tuple[str, ...] = (
    "gnome-control-center",
    "settings",
    "seahorse",
    "passwords",
    "polkit",
    "gnome-disks",
    "firewall",
)
#: Application names (AT-SPI) of settings and security apps: no input while they are focused.
_BLOCKED_WINDOW_APPS: tuple[str, ...] = (
    "gnome-control-center",
    "seahorse",
    "polkit",
    "gnome-disks",
    "firewall-config",
    "gnome-system-monitor",
)
_INPUT_ACTIONS: frozenset[str] = frozenset({"click", "double_click", "right_click", "type", "key"})
_AUTO_ACTIONS: frozenset[str] = frozenset({"answer", "ask_user", "done", "wait", "scroll"})
_SUBMIT_KEYS: frozenset[str] = frozenset({"return", "ctrl+return", "shift+return"})
_DESTRUCTIVE_KEYS: frozenset[str] = frozenset(
    {"ctrl+w", "ctrl+q", "alt+f4", "shift+delete", "ctrl+shift+w", "ctrl+shift+q"}
)
_POINTER_ACTIONS: frozenset[str] = frozenset({"click", "double_click", "right_click"})
_RISKY_BUTTON_TERMS: tuple[str, ...] = (
    "send", "إرسال", "ارسال", "أرسل",
    "delete", "حذف", "remove",
    "buy", "شراء",
    "pay", "دفع", "purchase", "checkout",
    "submit", "confirm", "تأكيد",
    "transfer", "تحويل",
)
# Match at the start of a word so "Payment" hits "pay" but "Display" does not.
_RISKY_BUTTON = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(t) for t in _RISKY_BUTTON_TERMS) + r")",
    re.IGNORECASE,
)


# ---------------------------------------------------------------- policy

@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason: str


class SafetyPolicy:
    """Evaluates one step. Rules are checked in order; the first match wins."""

    def __init__(self, approve_every_step: bool = True, type_confirm_chars: int = 200) -> None:
        self._approve_every_step = approve_every_step
        self._type_confirm_chars = type_confirm_chars

    def evaluate(
        self,
        step: Step,
        *,
        target_text: str | None = None,
        last_action: Action | None = None,
        window_title: str | None = None,
        window_app: str | None = None,
    ) -> Verdict:
        action = step.action
        kind = action.type

        invalid = _check_validity(action)
        if invalid is not None:
            return invalid

        denied = self._check_deny(action, target_text, window_title) or _check_window(action, window_app)
        if denied is not None:
            return denied

        if kind in _AUTO_ACTIONS:
            return Verdict(Decision.AUTO, f"{kind} is a read/terminal action")

        dangerous = self._check_dangerous(action, target_text, last_action)
        if dangerous is not None:
            return dangerous

        if kind == "type" and self._is_long_or_multiline(action.text or ""):
            return Verdict(Decision.CONFIRM, "typing a long or multi-line text")

        if self._approve_every_step:
            return Verdict(Decision.CONFIRM, "approval required for every step")

        return Verdict(Decision.AUTO, "allowed by policy")

    # -- rule groups

    @staticmethod
    def _check_deny(action: Action, target_text: str | None, window_title: str | None) -> Verdict | None:
        if action.type == "type":
            text = action.text or ""
            if _DANGEROUS_SHELL.search(text):
                return Verdict(Decision.DENY, "dangerous shell command; the user must run it themselves")
            context = f"{target_text or ''} {window_title or ''}"
            if _PASSWORD_CONTEXT.search(context):
                return Verdict(Decision.DENY, "typing into a password field; the user must enter it themselves")
        if action.type == "open_app":
            app = (action.app or "").lower()
            if any(term in app for term in _BLOCKED_APP_TERMS):
                return Verdict(
                    Decision.DENY,
                    "system settings or security app; the user must change it themselves",
                )
        return None

    def _check_dangerous(
        self, action: Action, target_text: str | None, last_action: Action | None
    ) -> Verdict | None:
        if action.type == "key":
            combo = normalize_combo(action.keys or "")
            if combo in _SUBMIT_KEYS and last_action is not None and last_action.type == "type":
                return Verdict(Decision.CONFIRM, "submits typed text")
            if combo in _DESTRUCTIVE_KEYS:
                return Verdict(Decision.CONFIRM, f"destructive shortcut {combo}")
        if action.type in _POINTER_ACTIONS and target_text:
            match = _RISKY_BUTTON.search(target_text)
            if match:
                return Verdict(Decision.CONFIRM, f"risky button text {match.group(0)!r}")
        return None

    def _is_long_or_multiline(self, text: str) -> bool:
        return len(text) > self._type_confirm_chars or "\n" in text


def _check_validity(action: Action) -> Verdict | None:
    if action.type in _POINTER_ACTIONS and (action.x is None or action.y is None):
        return Verdict(Decision.DENY, "missing coordinates")
    if action.type == "type" and not action.text:
        return Verdict(Decision.DENY, "empty text to type")
    if action.type == "key" and not action.keys:
        return Verdict(Decision.DENY, "empty key combo")
    if action.type == "open_app" and not action.app:
        return Verdict(Decision.DENY, "empty application name")
    return None


def _check_window(action: Action, window_app: str | None) -> Verdict | None:
    """No clicks, typing or keys inside a settings or security app (HLD §4.8, forbidden)."""
    if action.type not in _INPUT_ACTIONS or not window_app:
        return None
    app = window_app.lower()
    if any(term in app for term in _BLOCKED_WINDOW_APPS):
        return Verdict(
            Decision.DENY,
            f"{window_app} is a system settings or security app; the user must change it themselves",
        )
    return None
