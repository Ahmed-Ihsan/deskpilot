"""Live check of the GNOME/Wayland platform layer (needs an unlocked screen).

Starts the combined RemoteDesktop + ScreenCast portal session (GNOME asks once), grabs
one frame, and injects only harmless input: a pointer move to the screen centre and a
Shift tap. No clicks, no typing. Run:  .venv/bin/python scripts/live_check.py
"""

from __future__ import annotations

import asyncio
import sys
import time

from deskpilot.config import RestoreTokenStore
from deskpilot.core.coords import prepare_frame
from deskpilot.platform.gnome_wayland.capture import PortalScreenSource
from deskpilot.platform.gnome_wayland.input import PortalInputSink
from deskpilot.platform.gnome_wayland.portal import PortalConnection
from deskpilot.platform.gnome_wayland.portal_session import RemoteDesktopSession


async def main() -> int:
    conn = PortalConnection()
    session = RemoteDesktopSession(conn, RestoreTokenStore())
    print("Starting portal session — approve the GNOME dialog if it appears…", flush=True)
    t = time.monotonic()
    await session.start()
    print(f"✔ session started in {time.monotonic() - t:.1f}s: {session.streams}")

    screen = PortalScreenSource(session)
    for i in range(3):
        t = time.monotonic()
        raw = await screen.grab()
        print(f"✔ frame {i + 1}: buffer {raw.image.size}, logical {raw.logical_size}, {time.monotonic() - t:.2f}s")
    frame = prepare_frame(raw)
    print(f"✔ prepared for the model: {frame.size}, scale {frame.scale:.3f}")

    sink = PortalInputSink(session)
    w, h = session.stream(0).logical_size
    await sink._move(w / 2, h / 2)  # noqa: SLF001 - harmless motion only
    await sink.key("shift")
    print(f"✔ pointer moved to the centre ({w // 2}, {h // 2}) and Shift tapped")

    await session.close()
    await conn.close()
    print("✔ restore token saved:", bool(RestoreTokenStore().load()))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
