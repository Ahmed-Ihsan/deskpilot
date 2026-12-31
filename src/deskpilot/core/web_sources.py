"""Web search as the user meets it: sources are offered, and those the user ticks become documents."""

from __future__ import annotations

import asyncio
import datetime
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from deskpilot.core.documents import Document, DocumentError, Library
from deskpilot.core.ports import Fetched, WebSearch
from deskpilot.core.web_search import Completing, Source, find_sources, one_line
from deskpilot.events import AgentEvent, ErrorEvent, SourcesAdded, SourcesFound, WebSetupNeeded, WebStep

log = logging.getLogger(__name__)

Publish = Callable[[AgentEvent], None]
Note = Callable[[dict[str, Any]], None]


class WebSources:
    """``ready``: the user set web search up. Before that, nothing is started, searched or downloaded."""

    def __init__(self, web: WebSearch, fetch: Callable[[str], Awaitable[Fetched]], ready: bool = False,
                 became_ready: Callable[[], None] = lambda: None) -> None:
        self._web = web
        self._fetch = fetch
        self.ready = ready
        self._became_ready = became_ready
        self._request = ""
        self._offered: tuple[Source, ...] = ()

    def forget(self) -> None:
        self._request, self._offered = "", ()

    async def set_up(self, publish: Publish) -> None:
        publish(WebStep("setup"))
        await self._web.set_up()
        self.ready = True
        self._became_ready()
        publish(WebStep("ready"))

    async def update(self, publish: Publish) -> None:
        publish(WebStep("setup"))
        await self._web.update()
        publish(WebStep("ready"))

    async def search(self, request: str, model: Completing, publish: Publish, note: Note) -> None:
        if not self.ready:
            publish(WebSetupNeeded(request))
            return
        await self._web.start()

        def tell_phrase(phrase: str) -> None:
            self.forget()  # the window puts the earlier list away now, not before
            publish(WebStep("phrase", phrase))

        results = None
        try:
            sources, refused = await find_sources(request, model, self._web.search, tell_phrase)
            results = len(sources)
        finally:  # also what fails or is stopped can have left the computer
            note({"event": "web_search", "results": results})
        if refused:
            publish(WebStep("refused", ", ".join(refused)))
        self._request, self._offered = request, tuple(sources)
        publish(SourcesFound(request, self._offered))

    async def add(self, numbers: Sequence[int], read: Callable[[Path], Document], library: Library, publish: Publish,
                  note: Note) -> None:
        """One after the other. What was added stays, also if this is stopped."""
        chosen = [self._offered[n] for n in dict.fromkeys(numbers) if 0 <= n < len(self._offered)]
        if not chosen:
            publish(ErrorEvent("other", "this list is no longer there, please search again / لم تعد هذه القائمة متاحة، أعد البحث"))
        added = 0
        for source in chosen:
            publish(WebStep("fetch", source.site))
            ok = False
            try:
                await self._add(source, read, library)
                ok = True
            except DocumentError as exc:
                publish(ErrorEvent("other", str(exc)))
            except Exception:  # noqa: BLE001 - one source must not stop the others
                log.exception("adding a web source failed")
                publish(ErrorEvent("other", f"{source.site}: could not be read / تعذرت قراءته"))
            finally:
                note({"event": "web_download", "site": source.site, "ok": ok})
            added += ok
        if chosen:
            publish(SourcesAdded(self._request, added, len(chosen) - added))

    async def _add(self, source: Source, read: Callable[[Path], Document], library: Library) -> None:
        copy = await self._fetch(source.url)
        try:
            document = await asyncio.to_thread(read, copy.path)
            name = one_line(copy.title, 120) or source.site
            library.add(replace(document, name=name, url=source.url, fetched=datetime.date.today().isoformat()))
        except DocumentError as exc:
            raise DocumentError(str(exc).replace(copy.path.name, source.site)) from exc  # the copy's name says nothing
        finally:
            # A copy that no document uses would stay for ever.
            if all(Path(document.path).resolve() != copy.path.resolve() for document in library.documents):
                copy.path.unlink(missing_ok=True)
