"""Search the web for real: SearXNG in its container, the local model, downloads, and a library of its own.

    .venv/bin/python scripts/web_check.py [number of requests]

Nothing of yours is touched: the library and the copies are in a temporary folder. SearXNG has to be
downloaded already (the window does that), and it is stopped at the end. Requests are 6 s apart, because
search engines refuse many at once.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import time
from pathlib import Path

from deskpilot.config import load_config
from deskpilot.core.documents import Library
from deskpilot.core.web_sources import WebSources
from deskpilot.events import ErrorEvent, SourcesFound, WebStep
from deskpilot.headless import make_gateway
from deskpilot.platform.read_documents import read_document
from deskpilot.platform.searxng import SearxNG
from deskpilot.platform.web_fetch import WebFetcher

REQUESTS = (
    "تاريخ بيت الحكمة في بغداد", "DHT22 datasheet and accuracy limits", "معايرة حساس الرطوبة والحرارة DHT22",
    "retrieval augmented generation chunk size comparison study", "أعراض نقص فيتامين د وعلاجه عند البالغين",
    "PLA vs PETG print temperature and strength", "شرح قانون أوم مع أمثلة محلولة للمبتدئين",
    "how GNOME Wayland global shortcuts portal works", "طريقة ضبط أول طبقة في الطباعة ثلاثية الأبعاد",
    "PyInstaller reduce bundle size with PySide6",
)
_APART_S = 6


async def main(count: int) -> int:
    config = load_config()
    model = make_gateway(config)
    good = 0
    with tempfile.TemporaryDirectory() as folder:
        searx = SearxNG(Path(folder) / "web-search", config.web.port)
        web = WebSources(searx, WebFetcher(Path(folder) / "web").fetch, ready=True)
        try:
            for request in REQUESTS[:count]:
                started, events = time.monotonic(), []
                library = Library(web_folder=Path(folder) / "web")
                await web.search(request, model, events.append, lambda record: None)
                found = next(e for e in events if isinstance(e, SourcesFound)).sources
                searched = time.monotonic() - started
                ticked = [n for n, source in enumerate(found) if source.ticked]
                await web.add(ticked, read_document, library, events.append, lambda record: None)
                good += bool(library.documents)
                print(f"\n## {request}: {len(found)} found, {len(ticked)} ticked, {len(library.documents)} added; "
                      f"search {searched:.1f} s, all {time.monotonic() - started:.1f} s")
                for event in events:
                    if isinstance(event, WebStep) and event.kind != "fetch":
                        print(f"   {event.kind}: {event.what}")
                    elif isinstance(event, ErrorEvent):
                        print(f"   failed: {event.message.split(' / ')[0]}")
                for document in library.documents:
                    print(f"   + {document.characters} characters, {document.name[:70]} | {document.pages[0][:90]!r}")
                await asyncio.sleep(max(0.0, _APART_S - (time.monotonic() - started)))
        finally:
            await searx.close()
            await model.aclose()
    print(f"\n{good} of {count} requests brought at least one source into the library")
    return 0 if good >= 0.7 * count else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else len(REQUESTS))))
