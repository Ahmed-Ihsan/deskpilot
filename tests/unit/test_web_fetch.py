"""Downloading a web source: only public addresses, within limits, and only readable text."""

import asyncio
import stat
import time

import httpx
import pytest

from deskpilot.core.documents import DocumentError
from deskpilot.platform import web_fetch
from deskpilot.platform.web_fetch import WebFetcher

PUBLIC = "93.184.215.14"
PAGE = "<title>A page</title><p>" + "words of the page " * 60 + "</p>"


class Web:
    """``names``: addresses by name; ``answer``: what a site sends."""

    def __init__(self, folder, answer=None, names=None):
        self.requests = []
        self.folder = folder / "web"
        self.names = names or {}
        self.answer = answer or (lambda request: httpx.Response(200, html=PAGE))
        self.fetcher = WebFetcher(self.folder, resolve=self.resolve, transport=httpx.MockTransport(self.handle))

    async def resolve(self, name, port):
        return self.names.get(name, [PUBLIC])

    def handle(self, request):
        self.requests.append(request)
        return self.answer(request)

    async def refused(self, url="https://example.org/a"):
        with pytest.raises(DocumentError) as error:
            await self.fetcher.fetch(url)
        assert " / " in str(error.value) and not list(self.folder.glob("*"))
        return str(error.value)


async def test_a_page_is_saved_privately_with_its_title(tmp_path):
    web = Web(tmp_path)
    found = await web.fetcher.fetch("https://example.org/a")
    assert found.title == "A page" and found.url == "https://example.org/a" and found.path.suffix == ".html"
    assert "words of the page" in found.path.read_text("utf-8") and stat.S_IMODE(found.path.stat().st_mode) == 0o600
    assert (await web.fetcher.fetch("https://example.org/a")).path == found.path
    [first, _] = web.requests
    assert first.headers["user-agent"].startswith("DeskPilot") and "cookie" not in first.headers


@pytest.mark.parametrize("addresses", [
    ["127.0.0.1"], ["10.0.0.1"], ["192.168.1.1"], ["169.254.1.1"], ["::1"], ["fd00::1"], ["::ffff:127.0.0.1"], ["0.0.0.0"],
    ["64:ff9b::7f00:1"], ["2002:7f00:1::"], ["fec0::1"], ["::127.0.0.1"], ["::5db8:d70e"], ["224.0.0.1"], [PUBLIC, "192.168.1.1"], []])
async def test_local_addresses_are_refused(tmp_path, addresses):
    web = Web(tmp_path, names={"trick.example": addresses})
    await web.refused("https://trick.example/")
    assert web.requests == []


async def test_a_redirect_to_a_local_address_is_refused(tmp_path):
    web = Web(tmp_path, lambda r: httpx.Response(302, headers={"location": "http://router.example/"}),
              {"router.example": ["192.168.1.1"]})
    await web.refused()
    assert len(web.requests) == 1


async def test_six_redirects_are_too_many(tmp_path):
    web = Web(tmp_path, lambda r: httpx.Response(302, headers={"location": "/again"}))
    await web.refused()
    assert len(web.requests) == 6


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.org/a", "https:///a", "nonsense", "http://example.org:99999/"])
async def test_file_and_ftp_are_refused(tmp_path, url):
    web = Web(tmp_path)
    await web.refused(url)
    assert web.requests == []


async def test_the_checked_address_is_the_one_connected_to(tmp_path):
    web = Web(tmp_path)
    await web.fetcher.fetch("https://user:secret@example.org:8443/a?b=c")
    [request] = web.requests
    assert request.url.host == PUBLIC and request.url.port == 8443 and request.url.raw_path == b"/a?b=c"
    assert request.headers["host"] == "example.org:8443" and request.extensions["sni_hostname"] == "example.org"
    assert "authorization" not in request.headers


async def test_the_next_address_is_tried_if_one_does_not_answer(tmp_path):
    def answer(request):
        if ":" in request.url.host:
            raise httpx.ConnectError("no route", request=request)
        return httpx.Response(200, html=PAGE)
    web = Web(tmp_path, answer, {"example.org": ["2606:2800:21f:cb07::1", PUBLIC]})
    assert (await web.fetcher.fetch("https://example.org/a")).title == "A page"


async def test_more_than_30_mb_is_refused(tmp_path):
    async def endless():
        for _ in range(31):
            yield b"x" * 1_048_576
    assert "30" in await Web(tmp_path, lambda r: httpx.Response(200, content=endless())).refused()


async def test_a_trickling_site_ends_in_time(tmp_path, monkeypatch):
    async def trickle():
        while True:
            await asyncio.sleep(0.02)
            yield b"x"
    monkeypatch.setattr(web_fetch, "TIME_LIMIT_S", 0.1)
    await asyncio.wait_for(Web(tmp_path, lambda r: httpx.Response(200, content=trickle())).refused(), 2)


async def test_pdf_is_known_by_its_content(tmp_path):
    web = Web(tmp_path, lambda r: httpx.Response(200, content=b"%PDF-1.7 ...", headers={"content-type": "text/html"}))
    found = await web.fetcher.fetch("https://example.org/files/Data%20sheet.pdf?x=1")
    assert found.path.suffix == ".pdf" and found.path.read_bytes() == b"%PDF-1.7 ..." and found.title == "Data sheet.pdf"


async def test_a_page_without_text_says_browser_or_login(tmp_path):
    text = await Web(tmp_path, lambda r: httpx.Response(200, html="<nav>" + "menu " * 900 + "</nav><p>Turn on scripts</p>")).refused()
    assert "browser" in text and "login" in text


async def test_other_kinds_of_files_are_refused(tmp_path):
    web = Web(tmp_path, lambda r: httpx.Response(200, content=b"\x00\x01" * 900, headers={"content-type": "video/mp4"}))
    assert "example.org" in await web.refused()


async def test_403_names_the_site(tmp_path):
    text = await Web(tmp_path, lambda r: httpx.Response(403)).refused()
    assert "example.org" in text and "403" in text


async def test_a_broken_connection_is_told(tmp_path):
    def broken(request):
        raise httpx.ReadError("gone", request=request)
    assert "example.org" in await Web(tmp_path, broken).refused()


async def test_old_arabic_pages_are_kept_readable(tmp_path):
    body = PAGE.replace("A page", "مرحبا").encode("cp1256")
    for kind in ("text/html; charset=windows-1256", "text/html; charset=nonsense", "text/html"):
        web = Web(tmp_path, lambda r, kind=kind: httpx.Response(200, content=body, headers={"content-type": kind}))
        assert (await web.fetcher.fetch("https://example.org/a")).title == "مرحبا"


async def test_one_bad_byte_does_not_spoil_a_page(tmp_path):
    body = PAGE.replace("A page", "مرحبا").replace("words", "كلمات").encode()
    body = body.replace("كلمات".encode(), b"\xff", 1)
    for kind, page in (("text/html; charset=utf-8", body), ("text/html", b"<meta charset='utf-8'>" + body)):
        web = Web(tmp_path, lambda r, kind=kind, page=page: httpx.Response(200, content=page, headers={"content-type": kind}))
        found = await web.fetcher.fetch("https://example.org/a")
        assert found.title == "مرحبا" and "كلمات" in found.path.read_text("utf-8")


async def test_a_page_with_the_wrong_character_set_is_still_read(tmp_path):
    body = PAGE.replace("A page", "مرحبا").replace("words of the page", "هذه كلمات الصفحة").encode("cp1256")
    web = Web(tmp_path, lambda r: httpx.Response(200, content=body, headers={"content-type": "text/html; charset=utf-8"}))
    assert (await web.fetcher.fetch("https://example.org/a")).title == "مرحبا"


async def test_reading_a_page_is_within_the_time_limit_and_leaves_no_copy(tmp_path, monkeypatch):
    slow = web_fetch.page_parts
    monkeypatch.setattr(web_fetch, "page_parts", lambda html: (time.sleep(0.4), slow(html))[1])
    monkeypatch.setattr(web_fetch, "TIME_LIMIT_S", 0.1)
    web = Web(tmp_path)
    started = time.monotonic()
    assert "too long" in await web.refused()
    assert time.monotonic() - started < 0.35
    await asyncio.sleep(0.5)
    assert not list(web.folder.glob("*"))
