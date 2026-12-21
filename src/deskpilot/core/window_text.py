"""Turn a window's accessibility nodes into the text block that ask mode sends with the image.

The block gives the model the exact characters (names, numbers, code, Arabic text) that it
would otherwise have to read from a downscaled screenshot. Layout, colour and what is really
visible stay the screenshot's job.
"""

from __future__ import annotations

from deskpilot.platform.base import WindowNode, WindowText

#: Roles whose text is what the user reads. Everything else that is not a control is skipped:
#: a container's name can describe a hidden part of the window (GNOME's PDF viewer names a
#: collapsed bar "Document has been digitally signed." on unsigned files).
CONTENT_ROLES = frozenset({
    "text", "entry", "terminal", "paragraph", "label", "heading", "static", "table cell",
    "list item", "tree item", "link", "document text", "document web", "document frame",
    "spin button", "status bar", "block quote", "caption",
})
CONTROL_ROLES = frozenset({
    "button", "push button", "toggle button", "check box", "radio button", "switch",
    "page tab", "combo box", "menu item", "check menu item", "radio menu item", "slider",
})
_SHOWN_STATES = ("checked", "pressed", "selected")


#: Keeps three windows, their images and the history inside a 16k-token context. A little above
#: the reader's own per-field limit, so a text cut around the cursor is not cut again at the end.
MAX_CHARS = 4500


def format_window_text(window: WindowText, max_chars: int = MAX_CHARS) -> str:
    """The text block for one window, or "" when the tree holds nothing worth sending."""
    controls: dict[str, str] = {}
    for node in window.nodes:
        if node.role in CONTROL_ROLES and node.name:
            described = _describe_control(node)
            # A menu button often holds a toggle button of the same name: keep the richer one.
            if len(described) > len(controls.get(node.name, "")):
                controls[node.name] = described

    content = [
        text for node in window.nodes
        if node.role in CONTENT_ROLES and (text := (node.text or node.name).strip())
        and text not in controls
    ]
    if not content and not controls:
        return ""

    lines = [f"Application: {window.app}", f"Window title: {window.title}"]
    if content:
        lines += ["Text:", *content]
    body = "\n".join(lines)
    if len(body) > max_chars or window.truncated:
        body = body[:max_chars] + "\n[... the window has more text than is listed here]"
    if controls:
        body += "\nControls: " + "; ".join(controls.values())[: max_chars // 4]
    return body


def _describe_control(node: WindowNode) -> str:
    states = [s for s in _SHOWN_STATES if s in node.states]
    if node.states and "sensitive" not in node.states:
        states.append("disabled")
    suffix = f" ({', '.join(states)})" if states else ""
    return f"{node.name}{suffix}"
