"""SearXNG, the program that asks the search engines, in a container on this computer.

It listens on 127.0.0.1 only, runs from the first search until DeskPilot quits, and is only downloaded
when the user sets it up or updates it. No other container is touched.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx

from deskpilot.core.ports import Hit, SearchError
from deskpilot.platform.process import end_process

log = logging.getLogger(__name__)

IMAGE = "docker.io/searxng/searxng:latest"
NAME = "deskpilot-searxng"
READY_S = 30.0
_SEARCH_S = 25.0
_PORT_TAKEN = ("already in use", "already allocated", "listen on requested ports", "ports are not available")
_NAME_TAKEN = "container name"
_NO_IMAGE = ("image not known", "no such image", "unable to find image", "not present locally", "does not exist locally")

#: Arguments of a command to its exit code and output
Run = Callable[..., Awaitable[tuple[int, str]]]


class SearxNG:
    def __init__(self, folder: Path, port: int, run: Run | None = None, transport: httpx.AsyncBaseTransport | None = None,
                 which: Callable[[str], str | None] = shutil.which) -> None:
        self._private = folder
        self._folder = folder / "searxng"
        self._port = port
        self._run = run or _run
        self._which = which
        self._started = False
        self._starting = asyncio.Lock()
        self._client = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=_SEARCH_S, trust_env=False,
                                         transport=transport)

    async def set_up(self) -> None:
        await self._pull()
        await self.start()

    async def update(self) -> None:
        old, _ = await self._image(IMAGE)
        await self._pull()
        if self._started:
            self._started = False
            await self.start()  # removes the old one
        await self._remove_image(old)

    async def clean_up(self) -> None:
        """Remove what a crash of an earlier run left running."""
        async with self._starting:
            if self._started:
                return
            try:
                await self._remove()
            except SearchError:
                log.info("neither Podman nor Docker is there, so no search service is left running")

    async def start(self) -> None:
        """Make sure it answers."""
        async with self._starting:
            await self._start()

    async def _start(self) -> None:
        if self._started and await self._ready():
            return
        program = self._program()
        await asyncio.to_thread(self._write_settings)
        await self._remove()  # one that an earlier run left behind
        self._started = True  # also if this is cancelled now, it has to be stopped at the end
        code, output = await self._run(
            program, "run", "-d", "--rm", "--name", NAME, "--pull=never", "-p", f"127.0.0.1:{self._port}:8080",
            # Read-only, or the container takes the folder over and the user can no longer delete it.
            "-v", f"{self._folder}:/etc/searxng:ro,Z", IMAGE)
        if code:
            self._started = False
            raise self._why(output)
        try:
            async with asyncio.timeout(READY_S):
                while not await self._ready():
                    await asyncio.sleep(0.3)
        except TimeoutError:
            await self._remove()
            raise SearchError("the search service does not start / خدمة البحث لا تعمل") from None

    async def close(self) -> None:
        if self._started:
            await self._remove()
        await self._client.aclose()

    async def search(self, phrase: str) -> tuple[list[Hit], tuple[str, ...]]:
        try:
            # Not a GET: the address of a request ends up in the log of the container.
            response = await self._client.post("/search", data={"q": phrase, "format": "json"})
            response.raise_for_status()
            data = response.json()
            hits = [Hit(str(item.get("title") or item["url"]), str(item["url"]), str(item.get("content") or ""))
                    for item in data.get("results") or () if isinstance(item, dict) and item.get("url")]
            refused = tuple(dict.fromkeys(str(engine[0]) for engine in data.get("unresponsive_engines") or ()))
        except (httpx.HTTPError, ValueError, AttributeError, LookupError, TypeError) as exc:
            log.warning("web search failed: %s", type(exc).__name__)
            raise SearchError("the search service gave no usable answer / لم تعطِ خدمة البحث جواباً صالحاً") from exc
        if refused and not hits:
            names = ", ".join(refused)
            raise SearchError(f"the search engines did not answer ({names}), try again in a few minutes / "
                              f"لم تجب محركات البحث ({names})، حاول بعد دقائق", tuple(refused))
        return hits, refused

    # ------------------------------------------------------------ the container

    def _program(self) -> str:
        if program := self._which("podman") or self._which("docker"):
            return program
        raise SearchError("web search needs Podman or Docker, please install one / "
                          "يحتاج البحث في الويب إلى Podman أو Docker، ثبّت أحدهما")

    async def _pull(self) -> None:
        code, output = await self._run(self._program(), "pull", "-q", IMAGE)
        if code:
            log.warning("the download of SearXNG failed: %s", output[-300:])
            raise SearchError("the download of the search service failed / تعذر تنزيل خدمة البحث")

    async def _image(self, name: str) -> tuple[str, int]:
        """Its id and how many names it has; ("", 0) if it is not there."""
        code, output = await self._run(self._program(), "image", "inspect", "--format", "{{.Id}} {{len .RepoTags}}", name)
        found = output.split()
        return (found[0], int(found[1])) if not code and len(found) == 2 and found[1].isdecimal() else ("", 0)

    async def _remove_image(self, old: str) -> None:
        """Free the space of a download that a newer one replaced, unless something else uses it."""
        if not old or (await self._image(IMAGE))[0] in ("", old) or await self._image(old) != (old, 0):
            return
        code, output = await self._run(self._program(), "rmi", old)
        if code:
            log.warning("the old search service was not deleted: %s", output[-300:])

    async def _remove(self) -> None:
        program = self._program()
        soon = ("-t", "2") if Path(program).stem == "podman" else ()  # Docker does not wait at all
        await self._run(program, "rm", "-f", *soon, NAME)
        self._started = False

    async def _ready(self) -> bool:
        try:
            return (await self._client.get("/healthz", timeout=3)).status_code == 200
        except httpx.HTTPError:
            return False

    def _write_settings(self) -> None:
        # The container reads this as another user, so what keeps it private is the folder around it.
        self._private.mkdir(parents=True, exist_ok=True)
        self._private.chmod(0o700)
        self._folder.mkdir(exist_ok=True)
        self._folder.chmod(0o755)
        settings = self._folder / "settings.yml"
        settings.write_text(
            "use_default_settings: true\nserver:\n"
            f'  secret_key: "{secrets.token_hex(32)}"\n  limiter: false\n  image_proxy: false\n'
            "search:\n  formats: [html, json]\n", encoding="utf-8")
        settings.chmod(0o644)

    def _why(self, output: str) -> SearchError:
        log.warning("SearXNG did not start: %s", output[-300:])
        said = output.lower()
        if _NAME_TAKEN in said:  # before the port, which is "already in use" too
            return SearchError(f'the container "{NAME}" is in the way, remove it and try again / '
                               f"الحاوية «{NAME}» تعيق البدء، ⟨احذفيها وحاولي|احذفها وحاول⟩ مجدداً")
        if any(words in said for words in _PORT_TAKEN):
            return SearchError(f"port {self._port} is taken by another program, set another one under [web] in the config / "
                               f"المنفذ {self._port} يستعمله برنامج آخر، حدّد غيره تحت [web] في الإعدادات")
        if any(words in said for words in _NO_IMAGE):
            return SearchError('the search service was deleted, choose "Update web search" in the settings menu / '
                               "حُذفت خدمة البحث، اختر «تحديث البحث في الويب» من قائمة الإعدادات")
        return SearchError("the search service does not start / خدمة البحث لا تعمل")


async def _run(*argv: str) -> tuple[int, str]:
    # The packaged program puts its own libraries first, which break other programs.
    env = {key: value for key, value in os.environ.items() if key not in ("LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH")}
    quiet = {"creationflags": 0x08000000} if os.name == "nt" else {}  # no console window
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env=env, **quiet)
    except OSError as exc:
        return 127, str(exc)
    try:
        output, _ = await proc.communicate()
        return proc.returncode or 0, output.decode(errors="replace")
    finally:
        await end_process(proc)
