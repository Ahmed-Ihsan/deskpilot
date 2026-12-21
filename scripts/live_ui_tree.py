"""Live check of the AT-SPI element layer with the real model (needs an unlocked screen).

Stages its own test screen, so no window of the user's is ever touched:
a blank full-screen window that hides everything, then a fresh gnome-calculator on top.
It refuses to run if a calculator is already open (it would act on that one).

The agent sees real screen captures, but input never reaches the pointer or keyboard:
only press / set_text (on the calculator, through AT-SPI) and done are approved,
every other step is rejected. Run:

    .venv/bin/python scripts/live_ui_tree.py "Compute 7+1 in the calculator"
    DP_MODEL=qwen3.5:9b .venv/bin/python scripts/live_ui_tree.py "Compute 9*8 in the calculator"
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time

from deskpilot.config import RestoreTokenStore, load_config
from deskpilot.core.orchestrator import Orchestrator
from deskpilot.events import (
    ActionExecuted,
    ActionProposed,
    AgentState,
    ApprovalIntent,
    EventBus,
    StateChanged,
    TaskFinished,
    TextIntent,
)
from deskpilot.headless import make_gateway, make_limits, make_policy
from deskpilot.platform.base import FakeInputSink
from deskpilot.platform.gnome_wayland.atspi_tree import AtspiUiTree
from deskpilot.platform.gnome_wayland.capture import PortalScreenSource
from deskpilot.platform.gnome_wayland.portal import PortalConnection
from deskpilot.platform.gnome_wayland.portal_session import RemoteDesktopSession

ALLOWED = {"press", "set_text", "done"}
BLANK = (
    "from PySide6.QtWidgets import QApplication, QWidget\n"
    "app = QApplication([]); w = QWidget(); w.setStyleSheet('background:#1e1e1e')\n"
    "w.showFullScreen(); app.exec()\n"
)


class NullAudit:
    def write(self, record) -> None:
        return None


async def run_goal(goal: str, calc_pid: int) -> str | None:
    tree = AtspiUiTree()
    first = await tree.snapshot(app_hint="calculator")
    if first is None or not first.elements or first.elements[0].pid != calc_pid:
        raise SystemExit("the calculator on the AT-SPI bus is not the one this script started")

    cfg = load_config()
    if os.environ.get("DP_MODEL"):
        cfg.model.name = os.environ["DP_MODEL"]
    conn = PortalConnection()
    session = RemoteDesktopSession(conn, RestoreTokenStore())
    await session.start()
    bus, sink = EventBus(), FakeInputSink()
    started, proposals = time.monotonic(), []
    try:
        async with make_gateway(cfg) as gateway:
            orch = Orchestrator(bus, gateway, make_policy(cfg), NullAudit(),
                                screen=PortalScreenSource(session), input_sink=sink,
                                limits=make_limits(cfg), ui_tree=tree)

            def on_event(event) -> None:
                elapsed = time.monotonic() - started
                if isinstance(event, ActionProposed):
                    proposals.append(event)
                    verdict = "approve" if event.step.action.type in ALLOWED else "REJECT"
                    print(f"{elapsed:5.1f}s {event.step.action.model_dump(exclude_none=True)} "
                          f"target={event.target} {event.decision.value} -> {verdict}")
                elif isinstance(event, StateChanged) and event.state is AgentState.AWAITING_APPROVAL:
                    ok = proposals[-1].step.action.type in ALLOWED
                    asyncio.get_running_loop().create_task(orch.handle(ApprovalIntent(ok)))
                elif isinstance(event, ActionExecuted) and not event.ok:
                    print(f"       failed: {event.detail}")
                elif isinstance(event, TaskFinished):
                    print(f"{elapsed:5.1f}s finished {event.reason}: {event.summary}")

            bus.subscribe(on_event)
            await orch.handle(TextIntent(goal, mode="agent"))
            await orch.wait_idle()
    finally:
        await session.close()
        await conn.close()
    assert not sink.calls, "pointer/keyboard input must never be used here"
    last = await tree.snapshot(app_hint="calculator")
    return next((e.text for e in last.elements if e.editable), None) if last else None


def main() -> int:
    goal = sys.argv[1] if len(sys.argv) > 1 else "Compute 7+1 in the calculator"
    if subprocess.run(["pgrep", "-x", "gnome-calculato"], capture_output=True).returncode == 0:
        print("a calculator is already open; close it first", file=sys.stderr)
        return 1
    blank = subprocess.Popen([sys.executable, "-I", "-c", BLANK], stderr=subprocess.DEVNULL)
    calc = None
    try:
        time.sleep(1.5)
        calc = subprocess.Popen(["gnome-calculator"], stderr=subprocess.DEVNULL)
        time.sleep(3)
        display = asyncio.run(run_goal(goal, calc.pid))
        print(f"calculator display: {display!r}")
    finally:
        for proc in (calc, blank):
            if proc is not None:
                proc.terminate()
                proc.wait(timeout=5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
