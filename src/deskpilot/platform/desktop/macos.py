"""macOS: the Screen Recording permission and the application in front, through the system's own libraries."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
import subprocess
from functools import cached_property

from deskpilot.core.window_memory import is_private
from deskpilot.platform.base import WindowInfo
from deskpilot.platform.desktop.screen import FrontApp

log = logging.getLogger(__name__)

_CORE_GRAPHICS = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
_APP_KIT = "/System/Library/Frameworks/AppKit.framework/AppKit"
_SETTINGS = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"


class MacScreenAccess:
    """macOS asks once by itself; afterwards the switch is in System Settings."""

    needs_restart = True

    @cached_property
    def _graphics(self) -> ctypes.CDLL:
        library = ctypes.CDLL(_CORE_GRAPHICS)
        for name in ("CGPreflightScreenCaptureAccess", "CGRequestScreenCaptureAccess"):
            function = getattr(library, name)
            function.restype, function.argtypes = ctypes.c_bool, []
        return library

    def granted(self) -> bool:
        return bool(self._graphics.CGPreflightScreenCaptureAccess())

    def request(self) -> None:
        if not self._graphics.CGRequestScreenCaptureAccess():
            subprocess.Popen(["/usr/bin/open", _SETTINGS], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)


class MacFrontApp(FrontApp):
    """``NSWorkspace.frontmostApplication``. Window titles would need more permission and are not read."""

    @cached_property
    def _objc(self) -> ctypes.CDLL:
        ctypes.CDLL(_APP_KIT)  # makes NSWorkspace known
        objc = ctypes.CDLL(ctypes.util.find_library("objc") or "/usr/lib/libobjc.A.dylib")
        objc.objc_getClass.restype, objc.objc_getClass.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
        objc.sel_registerName.restype, objc.sel_registerName.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
        return objc

    def _send(self, target: int | None, message: bytes, result=ctypes.c_void_p):
        if not target:
            return None
        # The call must have the exact type of the method: arm64 passes arguments differently otherwise.
        call = ctypes.CFUNCTYPE(result, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", self._objc))
        return call(target, self._objc.sel_registerName(message))

    def _text(self, target: int | None, message: bytes) -> str:
        found = self._send(self._send(target, message), b"UTF8String", ctypes.c_char_p)
        return found.decode("utf-8", "replace") if found else ""

    def read(self) -> WindowInfo | None:
        workspace = self._send(self._objc.objc_getClass(b"NSWorkspace"), b"sharedWorkspace")
        app = self._send(workspace, b"frontmostApplication")
        if not app:
            return None
        if self._send(app, b"processIdentifier", ctypes.c_int) == os.getpid():
            return WindowInfo("deskpilot", "")
        # The shown name is translated ("كلمات السر"), so private applications are known by their id.
        name, identifier = self._text(app, b"localizedName"), self._text(app, b"bundleIdentifier")
        return WindowInfo(identifier if is_private(identifier) or not name else name, "")
