"""Ollama, the program that runs the models: find it, start it, or fetch the official release.

Only a loopback address is ever used. A download comes from Ollama's own releases on GitHub over HTTPS
and has to match the SHA-256 that GitHub publishes for the file; otherwise nothing of it is run. If
that is not possible, the user is sent to ollama.com and the setup goes on as soon as Ollama answers.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

RELEASE = "https://api.github.com/repos/ollama/ollama/releases/latest"
DOWNLOAD_PAGE = "https://ollama.com/download"
_HOSTS = ("https://github.com/ollama/ollama/releases/download/",)
_START_S = 30.0
_BLOCK = 1 << 20
Progress = Callable[[int, int], None]


class SetupError(RuntimeError):
    """``kind`` names the words the window has for it."""

    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(detail or kind)
        self.kind = kind


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int
    sha256: str


def asset_name(system: str = sys.platform, machine: str | None = None) -> str | None:
    """The file of a release that fits this computer; None if there is none we can unpack."""
    machine = (machine or platform.machine()).lower()
    if system == "darwin":
        return "ollama-darwin.tgz"
    if system == "win32":
        return "ollama-windows-arm64.zip" if machine in ("arm64", "aarch64") else "ollama-windows-amd64.zip"
    return None


def pick_asset(release: dict, name: str | None) -> Asset | None:
    for item in release.get("assets", ()):
        digest = str(item.get("digest") or "")
        url = str(item.get("browser_download_url") or "")
        if item.get("name") == name and digest.startswith("sha256:") and url.startswith(_HOSTS):
            return Asset(name, url, int(item.get("size") or 0), digest.removeprefix("sha256:").lower())
    return None


class Engine:
    def __init__(self, folder: Path, host: str = "http://127.0.0.1:11434",
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._folder = folder / "engine"
        self._host = host
        # trust_env=False: nothing for the local server may go through a proxy.
        self._local = httpx.AsyncClient(base_url=host, timeout=10, trust_env=False, transport=transport)
        self._transport = transport
        self._process: subprocess.Popen | None = None

    async def aclose(self) -> None:
        """Also ends an Ollama that was started here."""
        await self._local.aclose()
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            try:
                await asyncio.to_thread(self._process.wait, 5)
            except subprocess.TimeoutExpired:
                self._process.kill()
        self._process = None

    # ------------------------------------------------------------ running

    async def running(self) -> bool:
        try:
            return (await self._local.get("/api/version")).status_code == 200
        except httpx.HTTPError:
            return False

    def program(self) -> Path | None:
        """An Ollama on this computer: its own installation, or the one fetched before."""
        found = shutil.which("ollama")
        places = [Path(found)] if found else []
        places += [Path("/Applications/Ollama.app/Contents/Resources/ollama"),
                   Path.home() / "Applications/Ollama.app/Contents/Resources/ollama",
                   Path("/opt/homebrew/bin/ollama"), Path("/usr/local/bin/ollama")]
        if local := os.environ.get("LOCALAPPDATA"):
            places.append(Path(local) / "Programs/Ollama/ollama.exe")
        places += [self._folder / "ollama.exe", self._folder / "ollama", self._folder / "bin/ollama"]
        return next((place for place in places if place.is_file()), None)

    async def start(self) -> bool:
        """Make sure a server answers. False: there is no Ollama on this computer."""
        if await self.running():
            return True
        program = self.program()
        if program is None:
            return False
        host = httpx.URL(self._host)
        quiet = {"creationflags": 0x08000000} if sys.platform == "win32" else {"start_new_session": True}  # no console
        try:
            self._process = subprocess.Popen(
                [str(program), "serve"], env={**os.environ, "OLLAMA_HOST": f"127.0.0.1:{host.port or 11434}"},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **quiet)
        except OSError as exc:
            raise SetupError("engine_start", str(exc)) from exc
        for _ in range(int(_START_S / 0.3)):
            if await self.running():
                return True
            if self._process.poll() is not None:
                break
            await asyncio.sleep(0.3)
        raise SetupError("engine_start", "Ollama did not answer")

    # ------------------------------------------------------------ fetching

    async def fetch(self, progress: Progress) -> None:
        """Download the official release, check it, and unpack it. SetupError("engine_page"): not possible here."""
        name = asset_name()
        if name is None:
            raise SetupError("engine_page")
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True, transport=self._transport) as web:
                reply = await web.get(RELEASE, headers={"Accept": "application/vnd.github+json"})
                asset = pick_asset(reply.json(), name) if reply.status_code == 200 else None
                if asset is None:
                    raise SetupError("engine_page", f"no usable release file (HTTP {reply.status_code})")
                self._folder.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=self._folder.parent) as work:
                    archive = Path(work) / asset.name
                    await self._download(web, asset, archive, progress)
                    await asyncio.to_thread(self._unpack, archive, Path(work) / "engine")
        except (httpx.HTTPError, ValueError) as exc:
            raise SetupError("network", str(exc)) from exc
        except OSError as exc:
            raise SetupError("disk", str(exc)) from exc

    @staticmethod
    async def _download(web: httpx.AsyncClient, asset: Asset, target: Path, progress: Progress) -> None:
        seen, digest = 0, hashlib.sha256()
        async with web.stream("GET", asset.url) as reply:
            reply.raise_for_status()
            with target.open("wb") as out:
                async for block in reply.aiter_bytes(_BLOCK):
                    out.write(block)
                    digest.update(block)
                    seen += len(block)
                    progress(seen, max(asset.size, seen))
        if digest.hexdigest() != asset.sha256:
            raise SetupError("engine_check", f"{asset.name} does not match its checksum")

    def _unpack(self, archive: Path, fresh: Path) -> None:
        """Into a new folder that then takes the place of the old one."""
        fresh.mkdir()
        try:
            if archive.suffix == ".zip":
                with zipfile.ZipFile(archive) as packed:
                    for entry in packed.namelist():
                        if not (fresh / entry).resolve().is_relative_to(fresh.resolve()):
                            raise SetupError("engine_check", f"unexpected path {entry!r}")
                    packed.extractall(fresh)
            else:
                with tarfile.open(archive) as packed:
                    packed.extractall(fresh, filter="data")
        except (tarfile.TarError, zipfile.BadZipFile) as exc:
            raise SetupError("engine_check", str(exc)) from exc
        for program in (fresh / "ollama", fresh / "bin/ollama"):
            if program.is_file():
                program.chmod(program.stat().st_mode | stat.S_IXUSR)
        shutil.rmtree(self._folder, ignore_errors=True)
        os.replace(fresh, self._folder)

    # ------------------------------------------------------------ models

    async def installed(self) -> list[str]:
        try:
            reply = await self._local.get("/api/tags")
            return [str(model["name"]) for model in reply.json().get("models", ())]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise SetupError("engine_start", str(exc)) from exc

    async def pull(self, model: str) -> AsyncIterator[tuple[int, int]]:
        """(bytes done, bytes in all) while ``model`` is downloaded. Stopping is fine: Ollama goes on where it was."""
        import json

        layers: dict[str, tuple[int, int]] = {}
        try:
            async with self._local.stream("POST", "/api/pull", json={"model": model}, timeout=httpx.Timeout(30, read=300)) as reply:
                if reply.status_code >= 400:
                    raise SetupError("model", f"{model}: HTTP {reply.status_code}")
                finished = False
                async for line in reply.aiter_lines():
                    if not line.strip():
                        continue
                    news = json.loads(line)
                    if news.get("error"):
                        raise SetupError("model", f"{model}: {news['error']}")
                    if news.get("digest") and news.get("total"):
                        layers[news["digest"]] = (int(news.get("completed") or 0), int(news["total"]))
                        yield sum(done for done, _ in layers.values()), sum(total for _, total in layers.values())
                    finished = finished or news.get("status") == "success"
                if not finished:
                    raise SetupError("network", f"{model}: the download ended early")
        except (httpx.HTTPError, ValueError) as exc:
            raise SetupError("network", str(exc)) from exc
