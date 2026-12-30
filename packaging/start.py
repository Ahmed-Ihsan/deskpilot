"""Entry point of the packaged program. People start it by its icon, so there is no console."""

import multiprocessing
import os
import sys


def _give_output() -> None:
    """Windows gives a program without a console no output at all; messages go to a small file instead."""
    if sys.stderr is not None and sys.stdout is not None:
        return
    from deskpilot.config import state_dir

    try:
        state_dir().mkdir(parents=True, exist_ok=True)
        out = open(state_dir() / "log.txt", "w", encoding="utf-8", buffering=1)
    except OSError:
        out = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stdout or out
    sys.stderr = sys.stderr or out


def _already_open() -> bool:
    """A second click on the icon brings the window back."""
    from deskpilot.ipc import IPCError, send_command_sync

    try:
        return send_command_sync("toggle") == "ok"
    except (IPCError, OSError):
        return False


def start() -> int:
    from deskpilot.platform.read_documents import READ_PDF

    if sys.argv[1:2] == [READ_PDF]:
        from deskpilot.platform.pdf_text import main as read_pdf

        with open(sys.argv[2], "wb") as out:
            return read_pdf(sys.argv[3:], out)
    _give_output()
    if len(sys.argv) == 1 and _already_open():
        return 0
    from deskpilot.__main__ import main

    return main()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(start())
