"""DeskPilot command line.

    deskpilot [run]                 start the popup app (default)
    deskpilot kids                  the missions of the Little Engineer course
    deskpilot toggle | stop | quit  control the running app over its Unix socket
    deskpilot ask QUESTION [--image F] [--audio F]   one question, headless, streamed to stdout
    deskpilot plan GOAL --image F   one agent planning step, headless (nothing is executed)
    deskpilot doctor                check Ollama, the model, GStreamer and the portals
    deskpilot install-desktop       install the .desktop file (gives the portals an app id)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from deskpilot.config import ConfigError, load_config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="deskpilot", description="Local voice-and-vision desktop assistant")
    parser.add_argument("--config", type=Path, help="config file (default ~/.config/deskpilot/config.toml)")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="start the popup app")
    sub.add_parser("kids", help="missions of the Little Engineer course, for children")
    for name in ("toggle", "stop", "quit"):
        sub.add_parser(name, help=f"send '{name}' to the running app")
    ask = sub.add_parser("ask", help="ask one question headless")
    ask.add_argument("question", nargs="?", default="")
    ask.add_argument("--image", help="screenshot file to ask about")
    ask.add_argument("--audio", help="WAV file with the spoken question")
    plan = sub.add_parser("plan", help="one agent planning step on a screenshot (no execution)")
    plan.add_argument("goal")
    plan.add_argument("--image", required=True)
    sub.add_parser("doctor", help="environment checks")
    sub.add_parser("install-desktop", help="install the .desktop file for the portal app id")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    if not args.verbose:  # it logs every address, also those of the web sources
        logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    command = args.command or "run"
    if command in ("toggle", "stop", "quit"):
        return _control(command)
    if command == "kids":
        from deskpilot.kids.window import run_kids

        return run_kids()
    if command == "run":
        from deskpilot.app import run_gui

        return run_gui(cfg)

    from deskpilot import headless

    if command == "ask":
        return asyncio.run(headless.ask(cfg, args.question, args.image, args.audio))
    if command == "plan":
        return asyncio.run(headless.plan(cfg, args.goal, args.image))
    if command == "doctor":
        return asyncio.run(headless.doctor(cfg))
    if command == "install-desktop":
        return headless.install_desktop()
    return 2


def _control(command: str) -> int:
    from deskpilot.ipc import NotRunning, send_command_sync

    try:
        reply = send_command_sync(command)
    except NotRunning:
        print("DeskPilot is not running (start it with: deskpilot)", file=sys.stderr)
        return 1
    print(reply)
    return 0 if reply == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
