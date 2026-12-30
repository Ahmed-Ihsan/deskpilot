# PyInstaller: one folder (Windows, Linux) or one .app (macOS) that needs no Python.
# Build with packaging/build.py, on the system the program is for.
import sys
from pathlib import Path

root = Path(SPECPATH).parent
version = (root / "VERSION").read_text().strip()
linux_only = [] if sys.platform.startswith("linux") else ["dbus_fast"]

a = Analysis(
    [str(root / "packaging" / "start.py")],
    pathex=[str(root / "src")],
    datas=[(str(root / "src/deskpilot/ui/fonts"), "deskpilot/ui/fonts"),
           (str(root / "src/deskpilot/kids"), "deskpilot/kids")],
    hiddenimports=["PySide6.QtMultimedia", "PySide6.QtSvg", "PySide6.QtTextToSpeech", "PySide6.QtNetwork", "sounddevice"],
    # Parts of Qt that are never used and would double the size.
    excludes=["tkinter", "pytest", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
              "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtCharts", "PySide6.QtDataVisualization", *linux_only],
)
pyz = PYZ(a.pure)
icon = {"darwin": "luna.icns", "win32": "luna.ico"}.get(sys.platform)
icon_path = str(root / "packaging" / icon) if icon else None
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="DeskPilot", console=False, icon=icon_path)
folder = COLLECT(exe, a.binaries, a.datas, name="DeskPilot")
if sys.platform == "darwin":
    app = BUNDLE(
        folder, name="DeskPilot.app", icon=icon_path, bundle_identifier="io.github.deskpilot", version=version,
        info_plist={
            "NSMicrophoneUsageDescription": "To hear your question while you hold the microphone button.",
            "NSScreenCaptureUsageDescription": "To answer questions about what is on your screen. Nothing leaves this computer.",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "14.0",  # Ollama needs it
        })
