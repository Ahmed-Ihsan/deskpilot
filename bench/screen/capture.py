"""Stage each benchmark scene on the real desktop and save its fixture (needs an unlocked screen).

For every scene this script:
1. opens a blank full-screen backdrop, so no window of the user's is ever in a capture;
2. starts the scene's apps, each in its own private D-Bus session and with throwaway
   config/data/cache dirs: a fresh instance that cannot reach the user's open windows,
   documents or recent files (Text Editor, Files and Calculator are single-instance apps);
3. grabs the screen through the portal session the user already approved (restore token,
   so no dialog), exactly as DeskPilot does, and saves the full-resolution PNG;
4. dumps the AT-SPI tree of the processes it started, and only those, to ``tree.json``;
5. closes every process it started, and only those.

Run with the machine idle (a notification would end up in the capture):

    .venv/bin/python -m bench.screen.capture            # all scenes
    .venv/bin/python -m bench.screen.capture invoice_pdf

Review the saved PNGs before using them.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONTENT = HERE / "content"
FIXTURES = HERE / "fixtures"
SYSTEM_PYTHON = "/usr/bin/python3"

BACKDROP = (
    "from PySide6.QtWidgets import QApplication, QWidget\n"
    "app = QApplication([]); app.setApplicationName('deskpilot-bench-backdrop')\n"
    "w = QWidget(); w.setStyleSheet('background:#26282b'); w.showFullScreen(); app.exec()\n"
)


#: Replaced by the sandbox root. Content is shown from a neutral home folder, so neither the
#: user's paths nor the word "bench" are on screen.
SBX = "{sbx}"
DOCS = f"{SBX}/home/Documents"

#: Private settings (keyfile backend, never the user's dconf): windows large enough to show
#: everything the expected answers rely on.
KEYFILE = """[org/gnome/Ptyxis]
default-columns=uint32 120
default-rows=uint32 34
restore-session=false
restore-window-size=false

[org/gnome/Papers/Default]
window-width=1150
window-height=1100
sizing-mode='fit-page'

[org/gnome/TextEditor]
spellcheck=false
"""


@dataclass(frozen=True)
class Launch:
    argv: tuple[str, ...]
    settle_s: float = 3.0


@dataclass(frozen=True)
class Stage:
    launches: tuple[Launch, ...]
    #: AT-SPI button names to press in the scene's own app after launch (e.g. "=")
    press: tuple[str, ...] = ()
    extra_settle_s: float = 1.0
    notes: str = ""


def _chrome(page: str) -> Launch:
    # A throwaway profile; accessibility is left as the user has it (off: no tree), on purpose.
    return Launch(("google-chrome", "--user-data-dir={sbx}/chrome", "--no-first-run",
                   "--no-default-browser-check", "--password-store=basic", "--disable-sync",
                   "--start-maximized", "--new-window", f"file://{DOCS}/{page}"), settle_s=6.0)


def _editor(path: str) -> Launch:
    # The size comes from the saved session written by Sandbox (Text Editor has no size setting).
    return Launch(("gnome-text-editor", path), settle_s=4.0)


def _terminal(transcript: str) -> Launch:
    script = f"cat {DOCS}/{transcript}; exec sleep infinity"
    return Launch(("ptyxis", "--standalone", "--new-window", "--", "bash", "--norc", "-c", script),
                  settle_s=4.0)


STAGES: dict[str, Stage] = {
    "files_atlas": Stage((Launch(("nautilus", "--new-window", f"{DOCS}/project-atlas"), 4.0),)),
    "dialog_unsaved": Stage((
        _editor(f"{DOCS}/Q4-plan.txt"),
        Launch(("zenity", "--question", "--title=Unsaved Changes", "--width=420",
                "--text=Save changes to “Q4-plan.txt” before closing?\n\n"
                "If you don't save, changes from the last 12 minutes will be permanently lost.",
                "--ok-label=Save", "--cancel-label=Close without Saving", "--extra-button=Cancel"), 2.0),
    )),
    "calculator": Stage((Launch(("gnome-calculator", "--mode=basic", "--equation=1499*0.85"), 3.0),),
                        press=("=",)),
    "editor_code": Stage((_editor(f"{DOCS}/stock/inventory.py"),)),
    "terminal_traceback": Stage((_terminal("dev-session.txt"),)),
    "log_editor": Stage((_editor(f"{DOCS}/api-gateway.log"),)),
    "ops_terminal": Stage((_terminal("ops-session.txt"),)),
    "dashboard_browser": Stage((_chrome("dashboard.html"),)),
    "policy_pdf": Stage((Launch(("papers", f"{DOCS}/retention-policy.pdf"), 4.0),)),
    "invoice_pdf": Stage((Launch(("papers", f"{DOCS}/invoice.pdf"), 4.0),)),
    "minutes_ar": Stage((_editor(f"{DOCS}/meeting-minutes-ar.txt"),)),
    "settings_ar_browser": Stage((_chrome("settings-ar.html"),)),
}

_EDITOR_SESSION = r"""
import sys
from gi.repository import GLib
window = {"size": GLib.Variant("(uu)", (1150, 1000)), "maximized": GLib.Variant("b", False),
          "active-page": GLib.Variant("u", 0), "pages": GLib.Variant("aa{sv}", [])}
state = GLib.Variant("a{sv}", {"version": GLib.Variant("u", 1), "drafts": GLib.Variant("aa{sv}", []),
                               "windows": GLib.Variant("aa{sv}", [window])})
open(sys.argv[1], "wb").write(state.get_data_as_bytes().get_data())
"""

# --------------------------------------------------------------------- AT-SPI helper

_DUMP_HELPER = r"""
import json, sys, warnings
warnings.simplefilter("ignore")
import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi

S = Atspi.StateType
req = json.loads(sys.stdin.read())
pids = set(req["pids"])
STATES = {"focused": S.FOCUSED, "selected": S.SELECTED, "checked": S.CHECKED,
          "pressed": S.PRESSED, "editable": S.EDITABLE, "expanded": S.EXPANDED,
          "active": S.ACTIVE, "sensitive": S.SENSITIVE}
budget = [int(req.get("max_nodes", 4000))]
TEXT_MAX = int(req.get("text_max", 6000))


def kids(obj):
    try:
        n = obj.get_child_count()
    except Exception:
        return []
    out = []
    for k in range(n):
        try:
            c = obj.get_child_at_index(k)
        except Exception:
            c = None
        if c is not None:
            out.append(c)
    return out


def text_of(obj):
    try:
        n = Atspi.Text.get_character_count(obj)
    except Exception:
        return None
    if not n:
        return None
    try:
        return Atspi.Text.get_text(obj, 0, min(n, TEXT_MAX))
    except Exception:
        return None


def value_of(obj):
    try:
        v = obj.get_value_iface()
        return None if v is None else v.get_current_value()
    except Exception:
        return None


def walk(obj, depth, nodes):
    if budget[0] <= 0:
        return
    budget[0] -= 1
    try:
        role = obj.get_role_name() or ""
        st = obj.get_state_set()
    except Exception:
        return
    if not st.contains(S.SHOWING):
        return
    node = {"d": depth, "role": role, "name": " ".join((obj.get_name() or "").split())[:300]}
    desc = (obj.get_description() or "").strip()
    if desc:
        node["desc"] = desc[:300]
    if role != "password text":
        t = text_of(obj)
        if t:
            node["text"] = t
    v = value_of(obj)
    if v is not None:
        node["value"] = v
    flags = [k for k, s in STATES.items() if st.contains(s)]
    if flags:
        node["states"] = flags
    nodes.append(node)
    for c in kids(obj):
        walk(c, depth + 1, nodes)


def dump():
    desktop = Atspi.get_desktop(0)
    apps = []
    for app in kids(desktop):
        try:
            pid = app.get_process_id()
        except Exception:
            continue
        if pid not in pids:
            continue
        windows = []
        for win in kids(app):
            st = win.get_state_set()
            if not st.contains(S.SHOWING):
                continue
            nodes = []
            walk(win, 0, nodes)
            windows.append({"title": win.get_name() or "", "role": win.get_role_name(),
                            "active": st.contains(S.ACTIVE), "nodes": nodes})
        apps.append({"app": app.get_name() or "", "pid": pid, "windows": windows})
    return apps


def press(names):
    pressed = []
    for app in kids(Atspi.get_desktop(0)):
        if app.get_process_id() not in pids:
            continue
        stack = [app]
        while stack:
            obj = stack.pop()
            if (obj.get_role_name() == "button" and (obj.get_name() or "").strip() in names
                    and obj.get_action_iface() is not None):
                obj.get_action_iface().do_action(0)
                pressed.append(obj.get_name())
            stack.extend(kids(obj))
    return pressed


if req["cmd"] == "dump":
    print(json.dumps({"apps": dump()}, ensure_ascii=False))
else:
    print(json.dumps({"pressed": press(set(req["names"]))}, ensure_ascii=False))
"""


def atspi(request: dict) -> dict:
    proc = subprocess.run([SYSTEM_PYTHON, "-I", "-c", _DUMP_HELPER], input=json.dumps(request),
                          capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"AT-SPI helper failed: {proc.stderr.strip()[-400:]}")
    return json.loads(proc.stdout)


# --------------------------------------------------------------------- processes


def descendants(root_pids: set[int]) -> set[int]:
    parent: dict[int, int] = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
            parent[int(entry.name)] = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
    found, frontier = set(root_pids), set(root_pids)
    while frontier:
        frontier = {pid for pid, ppid in parent.items() if ppid in frontier} - found
        found |= frontier
    return found


def _running(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def a11y_address() -> str:
    out = subprocess.run(["gdbus", "call", "--session", "--dest", "org.a11y.Bus", "--object-path",
                          "/org/a11y/bus", "--method", "org.a11y.Bus.GetAddress"],
                         capture_output=True, text=True, check=True).stdout
    return out.strip().removeprefix("('").removesuffix("',)")


def screen_locked() -> bool:
    out = subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.ScreenSaver",
                          "--object-path", "/org/gnome/ScreenSaver", "--method",
                          "org.gnome.ScreenSaver.GetActive"], capture_output=True, text=True)
    return "true" in out.stdout


@dataclass
class Sandbox:
    root: Path
    a11y: str
    procs: list[subprocess.Popen] = field(default_factory=list)

    def env(self) -> dict[str, str]:
        env = dict(os.environ, HOME=str(self.root / "home"), GSETTINGS_BACKEND="keyfile")
        for name in ("CONFIG", "DATA", "CACHE", "STATE"):
            path = self.root / name.lower()
            path.mkdir(parents=True, exist_ok=True)
            env[f"XDG_{name}_HOME"] = str(path)
        env["AT_SPI_BUS_ADDRESS"] = self.a11y
        env.pop("DBUS_SESSION_BUS_ADDRESS", None)  # dbus-run-session sets a private one
        return env

    def prepare(self) -> None:
        shutil.copytree(CONTENT, self.root / "home" / "Documents",
                        ignore=shutil.ignore_patterns("*.html.bak"))
        keyfile = self.root / "config" / "glib-2.0" / "settings" / "keyfile"
        keyfile.parent.mkdir(parents=True)
        keyfile.write_text(KEYFILE, encoding="utf-8")
        session = self.root / "data" / "org.gnome.TextEditor" / "session.gvariant"
        session.parent.mkdir(parents=True)
        subprocess.run([SYSTEM_PYTHON, "-I", "-c", _EDITOR_SESSION, str(session)], check=True)

    def launch(self, launch: Launch) -> subprocess.Popen:
        argv = [a.replace("{sbx}", str(self.root)) for a in launch.argv]
        proc = subprocess.Popen(["dbus-run-session", "--", *argv], env=self.env(),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        self.procs.append(proc)
        return proc

    def pids(self) -> set[int]:
        return descendants({p.pid for p in self.procs})

    def close(self) -> None:
        started = self.pids() if self.procs else set()
        for proc in reversed(self.procs):
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for proc in self.procs:
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
        deadline = time.monotonic() + 5  # Chrome's helpers outlive it and keep writing its profile
        while (alive := {p for p in started if _running(p)}) and time.monotonic() < deadline:
            time.sleep(0.1)
        for pid in alive:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.procs.clear()


async def grab_png(path: Path, mask: list[int] | None) -> dict:
    from deskpilot.config import RestoreTokenStore
    from deskpilot.platform.gnome_wayland.capture import PortalScreenSource
    from deskpilot.platform.gnome_wayland.portal import PortalConnection
    from deskpilot.platform.gnome_wayland.portal_session import RemoteDesktopSession

    conn = PortalConnection()
    session = RemoteDesktopSession(conn, RestoreTokenStore())
    await session.start()
    try:
        await asyncio.sleep(0.5)  # let the stream deliver a frame of the settled screen
        raw = await PortalScreenSource(session).grab()
    finally:
        await session.close()
        await conn.close()
    image = raw.image.convert("RGB")
    if mask:
        image.paste((0, 0, 0), tuple(mask))
    image.save(path)
    return {"mask": mask, "image_size": list(raw.image.size), "logical_size": list(raw.logical_size)}


def capture_scene(scene_id: str, a11y: str, mask: list[int] | None) -> None:
    stage = STAGES[scene_id]
    out = FIXTURES / scene_id
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="session-", ignore_cleanup_errors=True) as tmp:
        sbx = Sandbox(Path(tmp), a11y)
        try:
            sbx.prepare()
            for launch in stage.launches:
                sbx.launch(launch)
                time.sleep(launch.settle_s)
            pressed = atspi({"cmd": "press", "pids": sorted(sbx.pids()), "names": list(stage.press)}) \
                if stage.press else {"pressed": []}
            time.sleep(stage.extra_settle_s)
            frame = asyncio.run(grab_png(out / "screen.png", mask))
            tree = atspi({"cmd": "dump", "pids": sorted(sbx.pids())})
        finally:
            sbx.close()
    (out / "tree.json").write_text(json.dumps(tree, ensure_ascii=False, indent=1), encoding="utf-8")
    meta = {"scene": scene_id, "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **frame,
            "launches": [list(l.argv) for l in stage.launches], "pressed": pressed["pressed"],
            "tree_apps": [{"app": a["app"], "windows": [w["title"] for w in a["windows"]],
                           "nodes": sum(len(w["nodes"]) for w in a["windows"])} for a in tree["apps"]]}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{scene_id}: {frame['image_size']} tree={meta['tree_apps']}")


def main(argv: list[str]) -> int:
    if screen_locked():
        print("the screen is locked: unlock it and leave the machine idle", file=sys.stderr)
        return 1
    if not shutil.which("dbus-run-session"):
        print("dbus-run-session is missing", file=sys.stderr)
        return 1
    mask = None
    if argv and argv[0].startswith("--mask="):  # black out a notification: --mask=x0,y0,x1,y1
        mask = [int(v) for v in argv.pop(0).removeprefix("--mask=").split(",")]
    scenes = argv or list(STAGES)
    unknown = [s for s in scenes if s not in STAGES]
    if unknown:
        print(f"unknown scenes: {unknown}", file=sys.stderr)
        return 1
    a11y = a11y_address()
    backdrop = subprocess.Popen([sys.executable, "-I", "-c", BACKDROP], stderr=subprocess.DEVNULL,
                                start_new_session=True)
    try:
        time.sleep(2.0)
        for scene_id in scenes:
            capture_scene(scene_id, a11y, mask)
            time.sleep(1.0)
    finally:
        backdrop.terminate()
        backdrop.wait(timeout=5)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
