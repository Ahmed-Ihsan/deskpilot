"""Window elements over AT-SPI: read the accessibility tree and act on it (Linux).

Why not pointer clicks on tree elements: on GNOME/Wayland every element reports screen
extents of (0, 0) (only window-relative positions are real, and Wayland exposes no window
origin), so elements are acted on through their own AT-SPI interfaces instead:
``Action.do_action`` for press and ``EditableText`` for set_text. Both work even when the
window does not have focus, which is why the policy checks the element's own app.

Like ``windows.py``, the work runs in a short helper under the system Python, which ships
the Atspi bindings on Fedora (the project venv has no PyGObject). The helper is stateless:
an element is found again by (pid, child-index path) and its role and name are re-checked,
so a UI that changed between snapshot and action fails instead of hitting another element.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from typing import Any

from deskpilot.platform.base import (
    PlatformError,
    UiElement,
    UiSnapshot,
    UiTree,
    WindowNode,
    WindowText,
)
from deskpilot.platform.process import end_process

log = logging.getLogger(__name__)

SYSTEM_PYTHON = "/usr/bin/python3"
#: Applications never offered to the model: DeskPilot itself, the shell, and the frames
#: Mutter draws around X11 windows (DeskPilot's popup runs under XWayland: its frame shows up
#: as an ACTIVE "mutter-x11-frames" window whose only element is a close button).
SKIP_APPS: tuple[str, ...] = ("DeskPilot", "deskpilot", "gnome-shell", "mutter-x11-frames")

_HELPER = r"""
import json, sys, warnings
warnings.simplefilter("ignore")
import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi

S = Atspi.StateType
PRIMARY = ("click", "press", "activate", "toggle", "jump", "open", "expand or contract")
CONTAINERS = {
    "application", "frame", "window", "dialog", "panel", "filler", "label", "scroll pane",
    "viewport", "layered pane", "split pane", "tool bar", "status bar", "menu bar",
    "separator", "section", "document frame", "image", "static", "heading", "paragraph",
}
EDITABLE_ROLES = {"text", "entry", "password text", "spin button", "editbar"}
NAME_MAX = 200
TEXT_MAX = 200

req = json.loads(sys.stdin.read())


def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.exit(0)


def apps():
    desktop = Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app is not None:
            yield app


def children(obj):
    try:
        count = obj.get_child_count()
    except Exception:
        return
    for k in range(count):
        try:
            child = obj.get_child_at_index(k)
        except Exception:
            child = None
        if child is not None:
            yield k, child


def action_names(obj):
    try:
        iface = obj.get_action_iface()
        if iface is None:
            return []
        return [(iface.get_action_name(k) or "").lower() for k in range(iface.get_n_actions())]
    except Exception:
        return []


def label_of(obj):
    name = (obj.get_name() or "").strip()
    if not name:
        name = (obj.get_description() or "").strip()
    if not name:  # icon buttons often name a child label instead of themselves
        for _, child in children(obj):
            name = (child.get_name() or "").strip()
            if name:
                break
    return " ".join(name.split())[:NAME_MAX]


def read_text(obj):
    try:
        count = Atspi.Text.get_character_count(obj)
        return Atspi.Text.get_text(obj, 0, min(count, TEXT_MAX))
    except Exception:
        return None


def pick_window():
    skip = set(req.get("skip_apps", []))
    usable = [a for a in apps() if (a.get_name() or "") not in skip]
    for app in usable:
        for k, win in children(app):
            if win.get_state_set().contains(S.ACTIVE):
                return app, k, win
    hint = (req.get("app_hint") or "").strip().lower()
    title = req.get("title_hint")
    if hint and title:  # an app with several windows: the one the user was in
        for app in usable:
            if (app.get_name() or "").lower() == hint:
                for k, win in children(app):
                    if win.get_name() == title and win.get_state_set().contains(S.SHOWING):
                        return app, k, win
    if hint:
        for app in usable:
            name = (app.get_name() or "").lower()
            if name and (hint in name or name in hint):
                for k, win in children(app):
                    if win.get_state_set().contains(S.SHOWING):
                        return app, k, win
    return None, None, None


def snapshot():
    app, win_index, win = pick_window()
    if app is None:
        out({"ok": True, "snapshot": None})
    limit, budget, items = int(req.get("max_elements", 60)), [int(req.get("max_nodes", 4000))], []

    def walk(obj, path):
        if budget[0] <= 0 or len(items) >= limit:
            return
        budget[0] -= 1
        try:
            role = obj.get_role_name() or ""
            states = obj.get_state_set()
        except Exception:
            return
        if not states.contains(S.SHOWING):
            return  # hidden subtree: closed menus, other stack pages
        if role not in CONTAINERS and states.contains(S.SENSITIVE):
            primary = [a for a in action_names(obj) if a in PRIMARY]
            editable = states.contains(S.EDITABLE) and role in EDITABLE_ROLES
            if primary or editable:
                item = {"role": role, "name": label_of(obj), "path": path,
                        "actions": primary, "editable": editable,
                        "multi_line": states.contains(S.MULTI_LINE)}
                if editable and role != "password text":  # never read a password field
                    item["text"] = read_text(obj)
                if item["name"] or editable:
                    items.append(item)
        for k, child in children(obj):
            walk(child, path + [k])

    walk(win, [win_index])
    out({"ok": True, "snapshot": {
        "app": app.get_name() or "", "pid": app.get_process_id(),
        "title": win.get_name() or "", "elements": items}})


READ_STATES = {"checked": S.CHECKED, "pressed": S.PRESSED, "selected": S.SELECTED,
               "sensitive": S.SENSITIVE, "focused": S.FOCUSED}


def text_near_cursor(obj, limit):
    # (text, truncated): a long text is cut around the cursor (a terminal's is at the end)
    try:
        count = Atspi.Text.get_character_count(obj)
        if count <= limit:
            return Atspi.Text.get_text(obj, 0, count), False
        start = max(0, min(Atspi.Text.get_caret_offset(obj) - limit // 2, count - limit))
        return Atspi.Text.get_text(obj, start, start + limit), True
    except Exception:
        return None, False


def collapsed(obj):
    # a closed revealer still counts as SHOWING; its size gives it away
    try:
        size = obj.get_component_iface().get_size()
        return size.x <= 0 or size.y <= 0
    except Exception:
        return False  # no size known: keep it


def read():
    app, _, win = pick_window()
    if app is None:
        out({"ok": True, "window": None})
    limit, budget = int(req.get("text_max", 4000)), [int(req.get("max_nodes", 2500))]
    nodes, cut = [], [False]

    def walk(obj):
        if budget[0] <= 0:
            cut[0] = True
            return
        budget[0] -= 1
        try:
            role, states = obj.get_role_name() or "", obj.get_state_set()
        except Exception:
            return
        if not states.contains(S.SHOWING) or collapsed(obj):
            return
        node = {"role": role, "name": " ".join((obj.get_name() or "").split())[:NAME_MAX],
                "states": [k for k, s in READ_STATES.items() if states.contains(s)]}
        if role != "password text":  # never read a password field
            node["text"], long = text_near_cursor(obj, limit)
            cut[0] = cut[0] or long
        if node["name"] or node.get("text"):
            nodes.append(node)
        for _, child in children(obj):
            walk(child)

    walk(win)
    out({"ok": True, "window": {"app": app.get_name() or "", "title": win.get_name() or "",
                                "nodes": nodes, "truncated": cut[0]}})


def locate():
    pid, path = req["pid"], req["path"]
    app = next((a for a in apps() if a.get_process_id() == pid), None)
    if app is None:
        out({"ok": False, "error": "the application is gone"})
    obj = app
    for k in path:
        obj = obj.get_child_at_index(k) if k < obj.get_child_count() else None
        if obj is None:
            out({"ok": False, "error": "the element is gone"})
    if (obj.get_role_name() or "") != req["role"] or label_of(obj) != req["name"]:
        out({"ok": False, "error": "the window changed; the element no longer matches"})
    return obj


def press():
    obj = locate()
    names = action_names(obj)
    index = next((names.index(a) for a in PRIMARY if a in names), None)
    if index is None:
        out({"ok": False, "error": "the element has no press action"})
    ok = obj.get_action_iface().do_action(index)
    out({"ok": bool(ok)} if ok else {"ok": False, "error": "the press action failed"})


def set_text():
    obj = locate()
    if obj.get_role_name() == "password text":
        out({"ok": False, "error": "refusing to fill a password field"})
    if obj.get_editable_text_iface() is None:
        out({"ok": False, "error": "the element has no editable text"})
    text = req["text"]
    if not Atspi.EditableText.set_text_contents(obj, text):
        out({"ok": False, "error": "setting the text failed"})
    back = read_text(obj)
    if back is not None and back != text[:TEXT_MAX]:
        out({"ok": False, "error": "the text did not stick"})
    out({"ok": True})


{"snapshot": snapshot, "read": read, "press": press, "set_text": set_text}[req["cmd"]]()
"""


def parse_snapshot(data: Any) -> UiSnapshot | None:
    """Turn the helper's snapshot dict into a UiSnapshot with ids 1..N (None if unusable)."""
    if not isinstance(data, dict):
        return None
    try:
        app, pid = str(data["app"]), int(data["pid"])
        elements = tuple(
            UiElement(
                id=n,
                role=str(item["role"]),
                name=str(item.get("name") or ""),
                app=app,
                pid=pid,
                path=tuple(int(k) for k in item["path"]),
                actions=tuple(str(a) for a in item.get("actions") or ()),
                editable=bool(item.get("editable")),
                text=None if item.get("text") is None else str(item["text"]),
                multi_line=bool(item.get("multi_line")),
            )
            for n, item in enumerate(data.get("elements") or (), start=1)
        )
    except (KeyError, TypeError, ValueError):
        return None
    return UiSnapshot(app=app, title=str(data.get("title") or ""), elements=elements)


def parse_window(data: Any) -> WindowText | None:
    """Turn the helper's window dict into a WindowText (None if unusable)."""
    if not isinstance(data, dict):
        return None
    try:
        nodes = tuple(
            WindowNode(
                role=str(item["role"]),
                name=str(item.get("name") or ""),
                text=None if item.get("text") is None else str(item["text"]),
                states=tuple(str(s) for s in item.get("states") or ()),
            )
            for item in data["nodes"]
        )
        return WindowText(app=str(data["app"]), title=str(data.get("title") or ""), nodes=nodes,
                          truncated=bool(data.get("truncated")))
    except (KeyError, TypeError, AttributeError):
        return None


class AtspiUiTree(UiTree):
    def __init__(
        self,
        python: str = SYSTEM_PYTHON,
        timeout: float = 3.0,
        max_elements: int = 60,
        skip_apps: tuple[str, ...] = SKIP_APPS,
    ) -> None:
        self._python = python
        self._timeout = timeout
        self._max_elements = max_elements
        self._skip_apps = skip_apps

    @staticmethod
    def available(python: str = SYSTEM_PYTHON) -> bool:
        return shutil.which(python) is not None

    async def snapshot(self, app_hint: str | None = None) -> UiSnapshot | None:
        try:
            reply = await self._call({
                "cmd": "snapshot", "app_hint": app_hint,
                "max_elements": self._max_elements, "skip_apps": list(self._skip_apps),
            })
        except PlatformError as exc:
            log.debug("AT-SPI snapshot failed: %s", exc)
            return None
        return parse_snapshot(reply.get("snapshot"))

    async def read_window(
        self, app_hint: str | None = None, title_hint: str | None = None
    ) -> WindowText | None:
        try:
            reply = await self._call(
                {"cmd": "read", "app_hint": app_hint, "title_hint": title_hint,
                 "skip_apps": list(self._skip_apps)})
        except PlatformError as exc:
            log.debug("AT-SPI read failed: %s", exc)
            return None
        return parse_window(reply.get("window"))

    async def press(self, element: UiElement) -> None:
        await self._call({"cmd": "press", **_locator(element)})

    async def set_text(self, element: UiElement, text: str) -> None:
        await self._call({"cmd": "set_text", "text": text, **_locator(element)})

    async def _call(self, request: dict[str, Any]) -> dict[str, Any]:
        """Run the helper with one JSON request. Raises PlatformError unless it says ok."""
        try:
            proc = await asyncio.create_subprocess_exec(
                self._python, "-I", "-c", _HELPER,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise PlatformError(f"AT-SPI helper could not start: {exc}") from exc
        payload = json.dumps(request, ensure_ascii=False).encode()
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(payload), self._timeout)
        except asyncio.TimeoutError:
            raise PlatformError("AT-SPI helper timed out") from None
        finally:
            await end_process(proc)
        return parse_reply(stdout, stderr, proc.returncode)


def parse_reply(stdout: bytes, stderr: bytes, returncode: int | None) -> dict[str, Any]:
    """The helper's JSON reply; PlatformError for a crash, bad JSON or ``ok: false``."""
    if returncode != 0:
        tail = stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no output"]
        raise PlatformError(f"AT-SPI helper failed: {tail[0][:200]}")
    try:
        reply = json.loads(stdout.decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise PlatformError("AT-SPI helper returned invalid output") from exc
    if not isinstance(reply, dict):
        raise PlatformError("AT-SPI helper returned invalid output")
    if not reply.get("ok"):
        raise PlatformError(str(reply.get("error") or "AT-SPI action failed"))
    return reply


def _locator(element: UiElement) -> dict[str, Any]:
    return {"pid": element.pid, "path": list(element.path), "role": element.role, "name": element.name}
