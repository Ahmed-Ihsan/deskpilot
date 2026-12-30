"""Windows: DeskPilot's own question before it looks at the screen, and the application in front."""

from __future__ import annotations

import ctypes
import os
from functools import cached_property
from pathlib import Path, PureWindowsPath
from typing import Any

from deskpilot.platform.base import WindowInfo
from deskpilot.platform.desktop.screen import FrontApp

_QUERY_LIMITED_INFORMATION = 0x1000
#: Hosts the windows of store applications such as Settings; the application is a child of it.
_HOST = "applicationframehost"
#: The taskbar and the box of hidden icons, in front while DeskPilot's own icon is clicked.
_TASKBAR = frozenset({"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
                      "TopLevelWindowsOverflowXamlIsland"})


class WindowsScreenAccess:
    """Windows lets every program see the screen, so DeskPilot asks by itself and remembers the answer."""

    needs_restart = False

    def __init__(self, path: Path) -> None:
        self._path = path

    def granted(self) -> bool:
        return self._path.exists()

    def request(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.touch()


class WindowsFrontApp(FrontApp):
    @cached_property
    def _api(self) -> tuple[Any, Any]:
        from ctypes import wintypes as w

        user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
        user.GetForegroundWindow.restype = w.HWND
        user.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        user.FindWindowExW.argtypes, user.FindWindowExW.restype = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR], w.HWND
        kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        kernel.CloseHandle.argtypes = [w.HANDLE]
        return user, kernel

    def _pid(self, window: Any) -> int:
        from ctypes import wintypes

        pid = wintypes.DWORD()
        self._api[0].GetWindowThreadProcessId(window, ctypes.byref(pid))
        return pid.value

    def _program(self, pid: int) -> str:
        from ctypes import wintypes

        kernel = self._api[1]
        process = kernel.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return ""
        try:
            path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            found = kernel.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
            return PureWindowsPath(path.value).stem if found else ""
        finally:
            kernel.CloseHandle(process)

    def read(self) -> WindowInfo | None:
        user, _ = self._api
        window = user.GetForegroundWindow()
        if not window:
            return None
        kind = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(window, kind, 256)
        if kind.value in _TASKBAR:  # not somewhere the user went: reported like our own window
            return WindowInfo("deskpilot", "")
        pid = self._pid(window)
        if pid == os.getpid():
            return WindowInfo("deskpilot", "")
        program = self._program(pid)
        if program.lower() == _HOST and (inner := user.FindWindowExW(window, None, "Windows.UI.Core.CoreWindow", None)):
            program = self._program(self._pid(inner)) or program
        title = ctypes.create_unicode_buffer(512)
        user.GetWindowTextW(window, title, 512)
        return WindowInfo(program, title.value) if program else None
