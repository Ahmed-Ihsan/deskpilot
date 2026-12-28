"""Headless commands: run the core against real Ollama without the popup or portals.

These are the end-to-end checks that need no permission dialog.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from deskpilot.agents import CliAgents
from deskpilot.audit import AuditLog
from deskpilot.config import Config, state_dir
from deskpilot.core.coords import frame_to_png_b64, image_to_logical, prepare_frame
from deskpilot.core.orchestrator import LoopLimits, Orchestrator
from deskpilot.core.policy import SafetyPolicy
from deskpilot.core.ports import ModelError
from deskpilot.core.prompts import build_agent_messages, describe_action
from deskpilot.core.window_memory import MemoryStore, WindowMemory
from deskpilot.events import (
    AgentTarget,
    AnswerChunk, AnswerDone, AudioIntent, ErrorEvent, EventBus, TaskFinished, TextIntent, TranscriptReady,
)
from deskpilot.models.gateway import OllamaGateway
from deskpilot.platform import SYSTEM
from deskpilot.platform.base import APP_ID, PlatformError
from deskpilot.platform.files import FileScreenSource

DESKTOP_FILE = """[Desktop Entry]
Type=Application
Name=DeskPilot
Comment=Local voice-and-vision desktop assistant
Exec={exe} run
TryExec={exe}
Icon=dialog-information
Terminal=false
Categories=Utility;
StartupNotify=false
"""


def make_gateway(cfg: Config) -> OllamaGateway:
    m = cfg.model
    return OllamaGateway(model=m.name, host=m.host, num_ctx=m.num_ctx, keep_alive=m.keep_alive,
                         temperature_agent=m.temperature_agent, temperature_chat=m.temperature_chat,
                         timeout_s=m.timeout_s, voice_model=cfg.voice.model, embed_model=cfg.documents.embed_model)


def make_limits(cfg: Config) -> LoopLimits:
    a, c = cfg.agent, cfg.capture
    return LoopLimits(max_steps=a.max_steps, max_seconds=a.max_seconds, max_failures=a.max_failures,
                      history_steps=a.history_steps, verify_retries=a.verify_retries,
                      settle_ms=c.settle_ms, max_side=c.max_side)


def make_agents(cfg: Config) -> CliAgents:
    return CliAgents(timeout_s=cfg.agents.timeout_s)


def agent_targets(cfg: Config) -> list[AgentTarget]:
    """The outside agents to offer: those installed here, by configured model."""
    runner = make_agents(cfg)
    models = {"claude": cfg.agents.claude_models, "opencode": cfg.agents.opencode_models}
    return [AgentTarget(kind, model) for kind, names in models.items() if runner.available(kind)
            for model in names]


def make_memory(cfg: Config, clock: Callable[[], float] = time.time) -> WindowMemory | None:
    if not cfg.memory.enabled:
        return None
    store = MemoryStore(state_dir() / "memory.json") if cfg.memory.persist else None
    return WindowMemory(store, days=cfg.memory.days, clock=clock)


def make_policy(cfg: Config) -> SafetyPolicy:
    if not cfg.agent.approve_every_step:
        # Rules now see the text under the point, but not the window title (needs AT-SPI, P3).
        logging.getLogger(__name__).warning(
            "approve_every_step=false: only risky steps ask for approval; window titles are not checked")
    return SafetyPolicy(approve_every_step=cfg.agent.approve_every_step,
                        type_confirm_chars=cfg.agent.type_confirm_chars)


async def ask(cfg: Config, question: str, image: str | None, audio: str | None) -> int:
    if not question and not audio:
        print("give a question or --audio", file=sys.stderr)
        return 2
    screen = FileScreenSource(image) if image else None
    try:
        if screen:
            await screen.start()
        intent = AudioIntent(Path(audio).read_bytes()) if audio else TextIntent(question)
    except (PlatformError, OSError) as exc:
        print(f"cannot read the file: {exc}", file=sys.stderr)
        return 1
    bus = EventBus()
    status = {"code": 0}

    def show(event) -> None:
        if isinstance(event, TranscriptReady):
            print(f"[heard] {event.text}", file=sys.stderr)
        elif isinstance(event, AnswerChunk):
            print(event.text, end="", flush=True)
        elif isinstance(event, AnswerDone):
            print()
        elif isinstance(event, ErrorEvent):
            print(f"[error:{event.kind}] {event.message}", file=sys.stderr)
            status["code"] = 1
        elif isinstance(event, TaskFinished) and event.reason == "error":
            status["code"] = 1

    bus.subscribe(show)
    started = time.monotonic()
    async with make_gateway(cfg) as gateway:
        orch = Orchestrator(bus, gateway, make_policy(cfg), AuditLog(), screen=screen,
                            limits=make_limits(cfg))
        await orch.handle(intent)
        await orch.wait_idle()
    print(f"[{time.monotonic() - started:.2f}s]", file=sys.stderr)
    return status["code"]


async def plan(cfg: Config, goal: str, image: str) -> int:
    """One Observe→Plan step plus the policy verdict. Nothing is executed."""
    source = FileScreenSource(image)
    try:
        await source.start()
        raw = await source.grab()
    except (PlatformError, OSError) as exc:
        print(f"cannot read the file: {exc}", file=sys.stderr)
        return 1
    frame = prepare_frame(raw, cfg.capture.max_side)
    messages = build_agent_messages(goal, [], frame_to_png_b64(frame), frame.size, cfg.agent.history_steps)
    started = time.monotonic()
    try:
        async with make_gateway(cfg) as gateway:
            step = await gateway.plan_step(messages, frame.size)
    except ModelError as exc:
        print(f"model error: {exc}", file=sys.stderr)
        return 1
    verdict = make_policy(cfg).evaluate(step)
    out = {
        "step": step.model_dump(exclude_none=True),
        "describe": describe_action(step.action),
        "decision": verdict.decision.value,
        "reason": verdict.reason,
        "image_size": frame.size,
        "seconds": round(time.monotonic() - started, 2),
    }
    if step.action.x is not None and step.action.y is not None:
        out["screen_xy"] = [round(v) for v in image_to_logical(frame, step.action.x, step.action.y)]
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


async def doctor(cfg: Config) -> int:
    ok = True

    def line(passed: bool, label: str, detail: str = "") -> None:
        nonlocal ok
        ok &= passed
        print(f"{'✔' if passed else '✘'} {label}{': ' + detail if detail else ''}")

    async with make_gateway(cfg) as gateway:
        try:
            await gateway.health()
            caps = await gateway.capabilities()
            line(True, f"Ollama + {cfg.model.name}", ", ".join(caps))
            line("vision" in caps, "vision capability")
            line(True, "audio capability" if "audio" in caps else "no audio (voice needs STT, deferred)")
        except ModelError as exc:
            line(False, "Ollama", str(exc))
    if SYSTEM != "linux":
        _doctor_desktop(line)
        return 0 if ok else 1
    gst = Path("/usr/bin/gst-inspect-1.0")
    has_pw = gst.exists() and subprocess.run([str(gst), "pipewiresrc"], capture_output=True).returncode == 0
    line(has_pw, "GStreamer pipewiresrc", str(gst))
    line(shutil.which("wl-copy") is not None, "wl-copy (clipboard typing)")
    line(shutil.which("gtk-launch") is not None, "gtk-launch (open_app)")
    _doctor_microphone(line)
    try:
        from deskpilot.platform.gnome_wayland.portal import PortalConnection

        conn = PortalConnection()
        await conn.connect()
        for iface in ("RemoteDesktop", "ScreenCast", "GlobalShortcuts"):
            try:
                reply = await conn.call("org.freedesktop.DBus.Properties", "Get", "ss",
                                        [f"org.freedesktop.portal.{iface}", "version"])
                line(True, f"portal {iface}", f"v{reply.body[0].value}")
            except Exception as exc:  # noqa: BLE001
                line(False, f"portal {iface}", str(exc))
        await conn.close()
    except Exception as exc:  # noqa: BLE001
        line(False, "session bus", str(exc))
    desktop = Path.home() / ".local/share/applications" / f"{APP_ID}.desktop"
    line(desktop.exists(), ".desktop file", str(desktop) if desktop.exists() else "run: deskpilot install-desktop")
    return 0 if ok else 1


def _doctor_microphone(line: Callable[..., None]) -> None:
    try:
        from deskpilot.audio.capture import mic_available

        line(mic_available(), "microphone")
    except Exception as exc:  # noqa: BLE001
        line(False, "microphone", str(exc))


def _doctor_desktop(line: Callable[..., None]) -> None:
    from deskpilot.platform.desktop import screen_access

    _doctor_microphone(line)
    try:
        seen = screen_access(state_dir()).granted()
        line(seen, "permission to see the screen", "" if seen else "start DeskPilot and press Allow")
    except Exception as exc:  # noqa: BLE001
        line(False, "permission to see the screen", str(exc))


def install_desktop() -> int:
    if SYSTEM != "linux":
        print("only needed on Linux", file=sys.stderr)
        return 0
    target = Path.home() / ".local/share/applications" / f"{APP_ID}.desktop"
    target.parent.mkdir(parents=True, exist_ok=True)
    # GLib ignores a .desktop file whose Exec is not found, and the portal then rejects
    # the app id, so write the absolute path of this installation's launcher.
    exe = shutil.which("deskpilot") or str(Path(sys.argv[0]).resolve())
    target.write_text(DESKTOP_FILE.format(exe=exe), encoding="utf-8")
    print(f"installed {target}")
    return 0
