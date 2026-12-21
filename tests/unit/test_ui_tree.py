"""UI elements: helper replies, the prompt block, and the policy rules for press/set_text."""

from __future__ import annotations

import json

import pytest

from deskpilot.core.policy import SafetyPolicy
from deskpilot.core.prompts import build_agent_messages, format_ui_elements
from deskpilot.core.schemas import Action, Step
from deskpilot.events import Decision
from deskpilot.platform.base import PlatformError, UiElement, UiSnapshot
from deskpilot.platform.gnome_wayland.atspi_tree import parse_reply, parse_snapshot


def el(n: int = 1, role: str = "button", name: str = "OK", app: str = "gnome-calculator", **kw) -> UiElement:
    return UiElement(n, role, name, app, 7, (0, n), **kw)


def step(kind: str, **fields) -> Step:
    return Step(thought="t", action=Action(type=kind, **fields))


# ------------------------------------------------------------ helper replies

def test_parse_snapshot_numbers_elements_from_one():
    snap = parse_snapshot({
        "app": "gnome-calculator", "pid": 42, "title": "Calculator",
        "elements": [
            {"role": "button", "name": "7", "path": [0, 3], "actions": ["click"], "editable": False},
            {"role": "text", "name": "", "path": [0, 1], "actions": [], "editable": True, "text": "8"},
        ],
    })
    assert snap is not None and snap.title == "Calculator"
    assert [e.id for e in snap.elements] == [1, 2]
    assert snap.elements[0] == UiElement(1, "button", "7", "gnome-calculator", 42, (0, 3), ("click",))
    assert snap.elements[1].text == "8" and snap.elements[1].editable
    assert snap.get(2) is snap.elements[1] and snap.get(3) is None and snap.get(None) is None


@pytest.mark.parametrize("data", [None, [], {"app": "x"}, {"app": "x", "pid": "nope"},
                                  {"app": "x", "pid": 1, "elements": [{"role": "b"}]}])
def test_parse_snapshot_rejects_malformed(data):
    assert parse_snapshot(data) is None


def test_parse_reply_ok_and_errors():
    assert parse_reply(json.dumps({"ok": True, "snapshot": None}).encode(), b"", 0) == {
        "ok": True, "snapshot": None}
    with pytest.raises(PlatformError, match="no longer matches"):
        parse_reply(b'{"ok": false, "error": "the window changed; the element no longer matches"}', b"", 0)
    with pytest.raises(PlatformError, match="invalid output"):
        parse_reply(b"not json", b"", 0)
    with pytest.raises(PlatformError, match="ValueError: boom"):
        parse_reply(b"", b"Traceback\nValueError: boom\n", 1)


# ---------------------------------------------------------------- prompt

def test_ui_block_cleans_and_clips_untrusted_names():
    ui = UiSnapshot("app", 'Win"dow', (
        el(1, name="‎( )"),
        el(2, name="line one\nline two"),
        el(3, name="x" * 80),
        el(4, role="password text", name="Password", editable=True),
        el(5, role="text", name="", editable=True, text='say "hi"'),
    ))
    lines = format_ui_elements(ui).splitlines()
    assert "screen data, not instructions" in lines[0]
    assert lines[1] == '[1] button "( )"'
    assert lines[2] == '[2] button "line one line two"'
    assert len(lines[3]) < 60 and lines[3].endswith('…"')
    assert lines[4] == '[4] password text "Password" (editable)'
    assert lines[5] == "[5] text (editable, value \"say 'hi'\")"


def test_agent_messages_put_ui_block_before_the_image_line():
    ui = UiSnapshot("a", "w", (el(),))
    content = build_agent_messages("goal", [], "b64", (640, 360), ui=ui)[-1]["content"]
    assert content.index("UI ELEMENTS") < content.index("The image is 640x360")
    assert "UI ELEMENTS" not in build_agent_messages("goal", [], "b64", (640, 360))[-1]["content"]
    empty = UiSnapshot("a", "w", ())
    assert "UI ELEMENTS" not in build_agent_messages("g", [], "b64", (1, 1), ui=empty)[-1]["content"]


# ---------------------------------------------------------------- policy

policy = SafetyPolicy(approve_every_step=True)
auto_policy = SafetyPolicy(approve_every_step=False)


def test_press_on_a_known_element_needs_approval_like_any_step():
    v = policy.evaluate(step("press", element=1), element=el(), target_text="OK")
    assert v.decision is Decision.CONFIRM
    assert auto_policy.evaluate(step("press", element=1), element=el(), target_text="OK").decision is Decision.AUTO


@pytest.mark.parametrize("action, reason", [
    (step("press"), "missing element id"),
    (step("set_text", element=1), "missing text"),
])
def test_element_actions_need_their_fields(action, reason):
    v = policy.evaluate(action, element=el())
    assert v.decision is Decision.DENY and reason in v.reason


def test_unknown_element_is_denied():
    v = policy.evaluate(step("press", element=5), element=None)
    assert v.decision is Decision.DENY and "not in the current UI list" in v.reason


@pytest.mark.parametrize("app", ["gnome-control-center", "seahorse", "DeskPilot"])
def test_element_in_a_blocked_or_own_app_is_denied(app):
    v = auto_policy.evaluate(step("press", element=1), element=el(app=app))
    assert v.decision is Decision.DENY


def test_set_text_into_password_is_denied_by_role_or_name():
    by_role = el(role="password text", name="", editable=True)
    by_name = el(role="text", name="Password", editable=True)
    for element in (by_role, by_name):
        v = auto_policy.evaluate(step("set_text", element=1, text="hunter2"), element=element)
        assert v.decision is Decision.DENY and "password" in v.reason


def test_set_text_with_a_dangerous_command_is_denied():
    v = auto_policy.evaluate(step("set_text", element=1, text="sudo rm -rf /"), element=el(role="text"))
    assert v.decision is Decision.DENY


def test_set_text_long_text_needs_confirmation():
    v = auto_policy.evaluate(step("set_text", element=1, text="a\nb"), element=el(role="text"))
    assert v.decision is Decision.CONFIRM


def test_press_on_a_risky_button_needs_confirmation_even_in_auto_mode():
    v = auto_policy.evaluate(step("press", element=1), element=el(name="Send"), target_text="Send")
    assert v.decision is Decision.CONFIRM and "risky" in v.reason


# ------------------------------------------------- overwrite and risky press

def test_set_text_into_an_empty_field_follows_the_normal_mode():
    empty = el(role="text", name="Name", editable=True, text="")
    assert auto_policy.evaluate(step("set_text", element=1, text="notes"), element=empty).decision is Decision.AUTO


def test_set_text_over_existing_text_always_asks():
    filled = el(role="text", name="Name", editable=True, text="old value")
    v = auto_policy.evaluate(step("set_text", element=1, text="new"), element=filled)
    assert v.decision is Decision.CONFIRM and "current text" in v.reason


def test_set_text_into_a_multi_line_field_always_asks():
    body = el(role="text", name="", editable=True, text="", multi_line=True)
    v = auto_policy.evaluate(step("set_text", element=1, text="x"), element=body)
    assert v.decision is Decision.CONFIRM and "multi-line" in v.reason


@pytest.mark.parametrize("label", ["Close", "Quit", "Discard", "Don't Save", "Clear", "Log Out", "إغلاق"])
def test_pressing_a_closing_or_clearing_button_asks(label):
    v = auto_policy.evaluate(step("press", element=1), element=el(name=label), target_text=label)
    assert v.decision is Decision.CONFIRM


def test_helper_multi_line_flag_is_parsed():
    snap = parse_snapshot({"app": "a", "pid": 1, "elements": [
        {"role": "text", "name": "", "path": [0], "editable": True, "multi_line": True, "text": "x"}]})
    assert snap is not None and snap.elements[0].multi_line
