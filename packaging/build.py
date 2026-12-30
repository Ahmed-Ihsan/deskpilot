"""Make the file people download: DeskPilot.dmg on macOS, DeskPilot-Setup.exe on Windows, a folder on Linux.

    python packaging/build.py

Needs PyInstaller, and on Windows Inno Setup 6. The result is not signed: macOS and Windows warn before the
first start until it is signed with a certificate (Apple Developer ID and notarisation, or a code signing
certificate for Windows).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "packaging"
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def run(*argv: str) -> None:
    subprocess.run(argv, check=True, cwd=ROOT)


def draw_icon() -> None:
    """Luna, drawn by the program itself."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT / "src"))
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
    from PySide6.QtWidgets import QApplication

    from deskpilot.ui.widgets import Companion

    app = QApplication.instance() or QApplication([])
    size = 1024
    picture = QImage(size, size, QImage.Format.Format_ARGB32)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    sky = QLinearGradient(0, 0, 0, size)
    sky.setColorAt(0, QColor("#232a5a"))
    sky.setColorAt(1, QColor("#6d4a7e"))
    painter.setBrush(sky)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(60, 60, size - 120, size - 120), 200, 200)
    painter.translate(118, 60)
    painter.scale(7.9, 7.9)
    luna = Companion()
    luna._draw(painter, luna._pose)
    painter.end()
    picture.save(str(HERE / "luna.png"))
    app.processEvents()

    from PIL import Image

    image = Image.open(HERE / "luna.png")
    image.save(HERE / "luna.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    image.save(HERE / "luna.icns")


def main() -> int:
    draw_icon()
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(HERE / "deskpilot.spec"))
    dist = ROOT / "dist"
    if sys.platform == "darwin":
        stage = dist / "dmg"
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir()
        run("ditto", str(dist / "DeskPilot.app"), str(stage / "DeskPilot.app"))
        (stage / "Applications").symlink_to("/Applications")
        run("hdiutil", "create", "-volname", "DeskPilot", "-srcfolder", str(stage), "-ov", "-format", "UDZO",
            str(dist / "DeskPilot.dmg"))
    elif sys.platform == "win32":
        compiler = shutil.which("iscc") or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
        run(compiler, f"/DAppVersion={VERSION}", str(HERE / "windows.iss"))
    print(f"done: {dist}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
