"""macOS and Windows: seeing the screen, after permission, and knowing the application in front.

Nothing here clicks or types: controlling the desktop works on GNOME only.
"""

from __future__ import annotations

from pathlib import Path

from deskpilot.platform import SYSTEM
from deskpilot.platform.desktop.screen import DesktopScreen, FrontAppText, FrontAppWatcher, ScreenAccess

__all__ = ["DesktopScreen", "FrontAppText", "FrontAppWatcher", "ScreenAccess", "front_app", "screen_access"]


def screen_access(state: Path) -> ScreenAccess:
    if SYSTEM == "darwin":
        from deskpilot.platform.desktop.macos import MacScreenAccess

        return MacScreenAccess()
    from deskpilot.platform.desktop.windows import WindowsScreenAccess

    return WindowsScreenAccess(state / "screen_allowed")


def front_app():
    """The source of the application in front, for this system."""
    if SYSTEM == "darwin":
        from deskpilot.platform.desktop.macos import MacFrontApp

        return MacFrontApp()
    from deskpilot.platform.desktop.windows import WindowsFrontApp

    return WindowsFrontApp()
