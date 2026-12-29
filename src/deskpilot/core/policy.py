"""Deterministic safety policy (HLD §4.8).

Decides AUTO / CONFIRM / DENY for one agent step. The decision depends only on
the action and the observed context, never on ``step.risk`` (the model's own
opinion, display only). Pure functions, no I/O, no model calls.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from deskpilot.core.schemas import ELEMENT_ACTIONS, Action, Step
from deskpilot.events import Decision
from deskpilot.platform.base import UiElement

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
    r"|\b(?:pkexec|doas)\b|\bsu\s+(?:-|root\b)"
    # rm with both flags, however they are written: -rf, -r -f, --recursive --force
    r"|\brm\b(?=[^\n;|&]*\s(?:-[a-z]*r|--recursive))(?=[^\n;|&]*\s(?:-[a-z]*f|--force))"
    r"|\bmkfs"
    r"|\bdd\s+if="
    r"|chmod\s+-R\s+777\s+/"
    r"|:\(\)\s*\{"
    r"|(curl|wget)[^|]*\|\s*(?:(ba|z|da|k|fi)?sh|python[\d.]*|perl|ruby|node)\b"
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
    "diskutility",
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
#: DeskPilot itself, as its AT-SPI application name: never act on our own window.
_SELF_APPS: tuple[str, ...] = ("deskpilot",)
_INPUT_ACTIONS: frozenset[str] = frozenset({"click", "double_click", "right_click", "type", "key"})
_AUTO_ACTIONS: frozenset[str] = frozenset({"answer", "ask_user", "done", "wait", "scroll"})
_SUBMIT_KEYS: frozenset[str] = frozenset({"return", "ctrl+return", "shift+return"})
_DESTRUCTIVE_KEYS: frozenset[str] = frozenset(
    {"ctrl+w", "ctrl+q", "alt+f4", "shift+delete", "ctrl+shift+w", "ctrl+shift+q"}
)
_POINTER_ACTIONS: frozenset[str] = frozenset({"click", "double_click", "right_click"})
_RISKY_BUTTON_TERMS: tuple[str, ...] = (
    "send", "إرسال", "ارسال", "أرسل",
    "close", "إغلاق", "quit", "exit", "discard", "don't save", "don’t save",
    "clear", "reset", "erase", "مسح",
    "log out", "logout", "sign out", "shut down", "shutdown", "restart", "reboot", "uninstall",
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
        element: UiElement | None = None,
        app_id: str | None = None,
    ) -> Verdict:
        """``element`` is the UI-list element a press/set_text step names (None if unknown).

        ``app_id`` is the application an open_app step really starts: its name can be localized.
        """
        action = step.action
        kind = action.type

        invalid = _check_validity(action) or _check_element_known(action, element)
        if invalid is not None:
            return invalid

        denied = (
            self._check_deny(action, target_text, window_title, app_id)
            or _check_window(action, window_app)
            or _check_element(action, element, window_title)
        )
        if denied is not None:
            return denied

        if kind in _AUTO_ACTIONS:
            return Verdict(Decision.AUTO, f"{kind} is a read/terminal action")

        dangerous = self._check_dangerous(action, target_text, last_action)
        if dangerous is not None:
            return dangerous

        if kind in ("type", "set_text") and self._is_long_or_multiline(action.text or ""):
            return Verdict(Decision.CONFIRM, "typing a long or multi-line text")

        overwrite = _check_overwrite(action, element)
        if overwrite is not None:
            return overwrite

        if self._approve_every_step:
            return Verdict(Decision.CONFIRM, "approval required for every step")

        return Verdict(Decision.AUTO, "allowed by policy")

    # -- rule groups

    @staticmethod
    def _check_deny(
        action: Action, target_text: str | None, window_title: str | None, app_id: str | None
    ) -> Verdict | None:
        if action.type == "type":
            text = action.text or ""
            if _DANGEROUS_SHELL.search(text):
                return Verdict(Decision.DENY, "dangerous shell command; the user must run it themselves")
            context = f"{target_text or ''} {window_title or ''}"
            if _PASSWORD_CONTEXT.search(context):
                return Verdict(Decision.DENY, "typing into a password field; the user must enter it themselves")
        if action.type == "open_app":
            app = f"{action.app or ''} {app_id or ''}".lower()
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
            if combo in _SUBMIT_KEYS and last_action is not None and last_action.type in ("type", "set_text"):
                return Verdict(Decision.CONFIRM, "submits typed text")
            if combo in _DESTRUCTIVE_KEYS:
                return Verdict(Decision.CONFIRM, f"destructive shortcut {combo}")
        if action.type in (*_POINTER_ACTIONS, "press") and target_text:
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
    if action.type in ELEMENT_ACTIONS and action.element is None:
        return Verdict(Decision.DENY, "missing element id")
    if action.type == "set_text" and action.text is None:
        return Verdict(Decision.DENY, "missing text to set")
    if action.type == "key" and not action.keys:
        return Verdict(Decision.DENY, "empty key combo")
    if action.type == "open_app" and not action.app:
        return Verdict(Decision.DENY, "empty application name")
    return None


def _check_overwrite(action: Action, element: UiElement | None) -> Verdict | None:
    """set_text replaces the whole field: always ask when that would lose existing text."""
    if action.type != "set_text" or element is None:
        return None
    if element.multi_line:
        return Verdict(Decision.CONFIRM, "replaces the whole text of a multi-line field")
    if element.text:
        return Verdict(Decision.CONFIRM, "replaces the field's current text")
    return None


def _check_element_known(action: Action, element: UiElement | None) -> Verdict | None:
    if action.type in ELEMENT_ACTIONS and element is None:
        return Verdict(Decision.DENY, f"element {action.element} is not in the current UI list")
    return None


def _check_element(action: Action, element: UiElement | None, window_title: str | None) -> Verdict | None:
    """Element actions work on unfocused windows, so check the element's own app and role."""
    if action.type not in ELEMENT_ACTIONS or element is None:
        return None
    app = element.app.lower()
    if any(term in app for term in _SELF_APPS):
        return Verdict(Decision.DENY, "the target is DeskPilot's own window")
    if any(term in app for term in _BLOCKED_WINDOW_APPS):
        return Verdict(
            Decision.DENY,
            f"{element.app} is a system settings or security app; the user must change it themselves",
        )
    if action.type == "set_text":
        if _DANGEROUS_SHELL.search(action.text or ""):
            return Verdict(Decision.DENY, "dangerous shell command; the user must run it themselves")
        if element.is_password or _PASSWORD_CONTEXT.search(f"{element.name} {window_title or ''}"):
            return Verdict(Decision.DENY, "typing into a password field; the user must enter it themselves")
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
