"""The accessibility text that ask mode sends next to the screenshot."""

from deskpilot.core.prompts import ASK_NO_MEMORY_RULES, ASK_NOTE_RULE, ASK_SYSTEM, build_ask_messages
from deskpilot.core.window_text import format_window_text
from deskpilot.platform.base import WindowNode, WindowText
from deskpilot.platform.gnome_wayland.atspi_tree import parse_window


def window(*nodes, **kw):
    return WindowText(app="app", title="title", nodes=nodes, **kw)


def test_content_and_controls_are_separated_without_duplicates():
    text = format_window_text(window(
        WindowNode("text", text="total = 918.05"),
        WindowNode("button", "Save", states=("sensitive",)),
        WindowNode("label", "Save", "Save"),
        WindowNode("switch", "Dark mode", states=("sensitive", "checked")),
        WindowNode("button", "Undo", states=("focused",)),
    ))
    assert "total = 918.05" in text
    assert text.endswith("Controls: Save; Dark mode (checked); Undo (disabled)")
    assert text.count("Save") == 1


def test_container_names_are_not_reported_as_content():
    # GNOME's PDF viewer names a hidden bar like this on every file, signed or not.
    text = format_window_text(window(
        WindowNode("grouping", "Document has been digitally signed."),
        WindowNode("paragraph", text="Policy"),
    ))
    assert "signed" not in text and "Policy" in text


def test_long_text_is_cut_and_says_so():
    text = format_window_text(window(WindowNode("text", text="x" * 500)), max_chars=100)
    assert len(text) < 200 and "more text" in text
    assert "more text" in format_window_text(window(WindowNode("text", text="a"), truncated=True))


def test_empty_tree_sends_nothing():
    assert format_window_text(window(WindowNode("panel", "x"))) == ""


def test_prompt_mentions_window_text_only_when_sent():
    plain = build_ask_messages("q", "img", (10, 10))
    assert plain[0]["content"] == ASK_SYSTEM + ASK_NO_MEMORY_RULES + ASK_NOTE_RULE and "WINDOW TEXT" not in plain[-1]["content"]
    rich = build_ask_messages("q", "img", (10, 10), history=[("a", "b")], window_text="Text:\nhello")
    assert "WINDOW TEXT" in rich[0]["content"]
    assert "hello" in rich[-1]["content"] and rich[-1]["images"] == ["img"]
    assert rich[1]["content"] == "a"


def test_parse_window_rejects_bad_data():
    assert parse_window(None) is None
    assert parse_window({"app": "a"}) is None
    parsed = parse_window({"app": "a", "title": "t", "nodes": [{"role": "label", "name": "n"}]})
    assert parsed.nodes == (WindowNode("label", "n"),)
