"""Unit tests for deskpilot.core.prompts (message builders and action descriptions)."""

from __future__ import annotations

import base64

import pytest

from deskpilot.core.prompts import (
    AGENT_SYSTEM,
    ASK_NO_MEMORY_RULES,
    ASK_SYSTEM,
    TRANSCRIBE_PROMPT,
    StepRecord,
    build_agent_messages,
    build_ask_messages,
    build_transcribe_messages,
    describe_action,
    image_size_line,
)
from deskpilot.core.schemas import Action, Step


def _record(action: Action, outcome: str = "ok", thought: str = "t") -> StepRecord:
    return StepRecord(step=Step(thought=thought, action=action), outcome=outcome)


# --- transcribe -------------------------------------------------------------


def test_transcribe_wav_round_trips_through_base64() -> None:
    wav = b"RIFF\x00\x01\x02fake-wav-bytes\xff"
    messages = build_transcribe_messages(wav)

    assert len(messages) == 1
    message = messages[0]
    assert message["role"] == "user"
    assert message["content"] == TRANSCRIBE_PROMPT
    assert len(message["images"]) == 1
    assert base64.b64decode(message["images"][0]) == wav


# --- ask --------------------------------------------------------------------


def test_ask_without_image_has_no_images_key() -> None:
    messages = build_ask_messages("what time is it?", None, None)

    assert messages[0] == {"role": "system", "content": ASK_SYSTEM + ASK_NO_MEMORY_RULES}
    assert messages[-1] == {"role": "user", "content": "what time is it?"}
    assert all("images" not in m for m in messages)


def test_ask_with_image_puts_size_line_and_image_on_final_user_message_only() -> None:
    history = [("q1", "a1")]
    messages = build_ask_messages("what is this?", "IMG", (800, 600), history=history)

    final = messages[-1]
    assert final["role"] == "user"
    assert final["content"] == "The image is 800x600 pixels.\n\nwhat is this?"
    assert final["images"] == ["IMG"]
    for earlier in messages[:-1]:
        assert "images" not in earlier


def test_ask_image_without_size_raises_value_error() -> None:
    with pytest.raises(ValueError):
        build_ask_messages("q", "IMG", None)


def test_ask_history_keeps_last_pairs_in_order() -> None:
    history = [(f"u{i}", f"a{i}") for i in range(5)]
    messages = build_ask_messages("now?", None, None, history=history, max_history=2)

    texts = [m["content"] for m in messages[1:]]
    assert texts == ["u3", "a3", "u4", "a4", "now?"]
    assert messages[1]["role"] == "user"
    assert messages[2]["role"] == "assistant"


def test_ask_history_zero_sends_no_history() -> None:
    history = [("u", "a")]
    messages = build_ask_messages("now?", None, None, history=history, max_history=0)

    assert [m["content"] for m in messages[1:]] == ["now?"]


def test_rules_about_one_message_do_not_change_what_comes_before_it() -> None:
    # Ollama can only reuse a prompt read ahead of the question if everything before it is equal.
    variants = [
        build_ask_messages(text, "IMG", (8, 6), history=[("q", "a")], window_text="W", spoken=spoken)
        for text, spoken in (("why?", False), ("noted", False), ("why?", True))
    ]
    prefix = "The image is 8x6 pixels.\n\nWINDOW TEXT\nW\nEND OF WINDOW TEXT\n\nQuestion: "
    for messages in variants:
        assert messages[:-1] == variants[0][:-1]
        assert messages[-1]["content"].startswith(prefix)


# --- agent ------------------------------------------------------------------


def test_agent_messages_structure_and_image_placement() -> None:
    messages = build_agent_messages("open notes", [], "IMG", (1920, 1080))

    assert messages[0] == {"role": "system", "content": AGENT_SYSTEM}
    user = messages[1]
    assert user["role"] == "user"
    assert user["images"] == ["IMG"]
    assert "Goal: open notes" in user["content"]
    assert "Previous steps: none" in user["content"]
    assert "The image is 1920x1080 pixels." in user["content"]
    assert user["content"].endswith("Reply with the next single step as JSON.")
    assert len(messages) == 2


def test_agent_history_truncation_keeps_global_numbering() -> None:
    steps = [
        _record(Action(type="click", x=i, y=i), outcome=f"ok{i}", thought=f"th{i}")
        for i in range(1, 6)
    ]
    messages = build_agent_messages("goal", steps, "IMG", (10, 10), history_steps=2)

    content = messages[1]["content"]
    assert "Previous steps:\n4. click x=4 y=4 — th4 → ok4\n5. click x=5 y=5 — th5 → ok5" in content
    assert "1. click" not in content
    assert "2. click" not in content
    assert "3. click" not in content


def test_agent_history_lists_all_steps_when_under_limit() -> None:
    steps = [_record(Action(type="wait"), thought="loading", outcome="ok")]
    content = build_agent_messages("g", steps, "IMG", (1, 1))[1]["content"]

    assert "Previous steps:\n1. wait — loading → ok" in content


def test_agent_history_skips_none_args() -> None:
    steps = [_record(Action(type="type", text="hi"), thought="typing", outcome="ok")]
    content = build_agent_messages("g", steps, "IMG", (1, 1))[1]["content"]

    assert "1. type text=hi — typing → ok" in content
    assert "None" not in content


def test_agent_history_action_without_args_has_no_double_space() -> None:
    steps = [_record(Action(type="done", text=None), thought="fin", outcome="ok")]
    content = build_agent_messages("g", steps, "IMG", (1, 1))[1]["content"]

    assert "1. done — fin → ok" in content


def test_agent_system_prompt_mentions_untrusted_and_ask_user() -> None:
    assert "untrusted" in AGENT_SYSTEM.lower()
    assert "ask_user" in AGENT_SYSTEM
    assert "JSON" in AGENT_SYSTEM


# --- helpers ----------------------------------------------------------------


def test_image_size_line_format() -> None:
    assert image_size_line((1280, 720)) == "The image is 1280x720 pixels."


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (Action(type="click", x=412, y=230), "click (412, 230)"),
        (Action(type="double_click", x=1, y=2), "double_click (1, 2)"),
        (Action(type="right_click", x=3, y=4), "right_click (3, 4)"),
        (Action(type="click"), "click"),
        (Action(type="type", text="hello"), 'type "hello"'),
        (Action(type="type", text="a" * 40), f'type "{"a" * 40}"'),
        (Action(type="type", text="a" * 41), f'type "{"a" * 40}…"'),
        (Action(type="key", keys="ctrl+l"), "key ctrl+l"),
        (Action(type="scroll", direction="down"), "scroll down"),
        (Action(type="open_app", app="firefox"), "open_app firefox"),
        (Action(type="wait"), "wait"),
        (Action(type="answer", text="42"), "answer"),
        (Action(type="ask_user", text="which file?"), "ask_user"),
        (Action(type="done", text="finished"), "done"),
    ],
)
def test_describe_action(action: Action, expected: str) -> None:
    assert describe_action(action) == expected
