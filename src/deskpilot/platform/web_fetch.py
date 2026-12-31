"""Downloads one page or PDF that the user chose as a source.

The address comes from a search engine, so it is not trusted: it must be public, also after a redirect,
and the connection goes to the very address that was checked. Nothing is remembered between downloads.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import os
import re
import socket
from collections.abc import Awaitable, Callable
from importlib import metadata
from pathlib import Path
from urllib.parse import unquote

import httpx

from deskpilot.core.documents import DocumentError
from deskpilot.core.ports import Fetched
from deskpilot.platform.read_documents import page_parts

MAX_BYTES = 30 * 1024 * 1024
TIME_LIMIT_S = 30.0
_CONNECT_S = 6.0
_REDIRECTS = 5
#: A page with less text needs scripts or a login, or is only a video.
_LEAST_TEXT = 600
_META_CHARSET = re.compile(rb"<meta[^>]+charset=[\"']?([\w-]+)", re.I)
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
#: An old way to write IPv4 addresses, no longer in use
_IPV4_COMPATIBLE = ipaddress.ip_network("::/96")

#: (name, port) to addresses
Resolve = Callable[[str, int], Awaitable[list[str]]]


def user_agent() -> str:
    """Sites such as Wikipedia only answer programs that say who they are."""
    try:
        version = "/" + metadata.version("deskpilot")
    except metadata.PackageNotFoundError:  # the packaged program
        version = ""
    return f"DeskPilot{version} (+https://github.com/Ahmed-Ihsan/deskpilot)"


class WebFetcher:
    def __init__(self, folder: Path, resolve: Resolve | None = None,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._folder = folder
        self._resolve = resolve or _look_up
        self._transport = transport

    async def fetch(self, url: str) -> Fetched:
        """Raises DocumentError with the reason in both languages."""
        site = _site(url)
        try:
            async with asyncio.timeout(TIME_LIMIT_S):
                body, kind = await self._download(url)
                # Not in the thread: that goes on after a stop, and would leave a copy behind.
                suffix, title, body = await asyncio.to_thread(_look_into, url, site, body, kind)
        except TimeoutError:
            raise DocumentError(f"{site}: took too long / استغرق وقتاً طويلاً") from None
        except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError):
            raise DocumentError(f"{site}: could not be reached / تعذر الوصول إليه") from None
        return Fetched(self._save(url, site, suffix, body), title, url)

    async def _download(self, url: str) -> tuple[bytes, str]:
        target = httpx.URL(url)
        # A client for this download alone, so no cookies pass from one site to another.
        async with httpx.AsyncClient(transport=self._transport, trust_env=False, headers={"User-Agent": user_agent()},
                                     timeout=httpx.Timeout(TIME_LIMIT_S, connect=_CONNECT_S)) as client:
            for _ in range(_REDIRECTS + 1):
                response = await self._open(client, target)
                try:
                    if response.is_redirect:
                        target = target.join(response.headers["location"])
                        continue
                    if response.status_code != 200:
                        raise DocumentError(f"{target.host}: refused the download ({response.status_code}) / "
                                            f"رفض التنزيل ({response.status_code})")
                    body = bytearray()
                    async for block in response.aiter_bytes():
                        body += block
                        if len(body) > MAX_BYTES:
                            raise DocumentError(f"{target.host}: larger than 30 MB / أكبر من 30 ميغابايت")
                    return bytes(body), response.headers.get("content-type", "")
                finally:
                    await response.aclose()
        raise DocumentError(f"{target.host}: sends from page to page without end / يحوّل من صفحة إلى أخرى بلا نهاية")

    async def _open(self, client: httpx.AsyncClient, target: httpx.URL) -> httpx.Response:
        if target.scheme not in ("http", "https") or not target.host:
            raise DocumentError(f"{target.host or target}: not a web address / ليس عنوان ويب")
        name = target.raw_host.decode("ascii")
        port = target.port or (443 if target.scheme == "https" else 80)
        if port > 65535:
            raise DocumentError(f"{target.host}: not a web address / ليس عنوان ويب")
        addresses = await self._resolve(name, port)
        if not addresses or not all(map(_is_public, addresses)):
            raise DocumentError(f"{target.host}: not a public web address / ليس عنواناً عاماً على الويب")
        for left, address in enumerate(addresses, start=1 - len(addresses)):
            request = client.build_request(
                "GET", target.copy_with(host=address, username=None, password=None),
                headers={"Host": target.netloc.decode("ascii")}, extensions={"sni_hostname": name})
            try:
                return await client.send(request, stream=True, auth=None)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if not left:
                    raise
        raise AssertionError("unreachable")  # pragma: no cover

    def _save(self, url: str, site: str, suffix: str, body: bytes) -> Path:
        path = self._folder / (hashlib.sha256(url.encode()).hexdigest()[:12] + suffix)
        try:
            self._folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            fresh = path.with_suffix(".new")
            fresh.unlink(missing_ok=True)
            with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                out.write(body)
            os.replace(fresh, path)
        except OSError as exc:
            raise DocumentError(f"{site}: could not be saved / تعذر حفظه ({exc.strerror})") from exc
        return path


def _look_into(url: str, site: str, body: bytes, kind: str) -> tuple[str, str, bytes]:
    """(suffix, title, what to save), if it is something that can be read."""
    if body.startswith(b"%PDF-"):
        return ".pdf", unquote(httpx.URL(url).path.rstrip("/").rpartition("/")[2]) or site, body
    if "html" not in kind.lower() and b"<html" not in body[:2000].lower():
        raise DocumentError(f"{site}: neither a page nor a PDF / ليس صفحة ولا ملف PDF")
    html = _decode(body, kind)
    title, text = page_parts(html)
    if len(text) < _LEAST_TEXT:
        raise DocumentError(f"{site}: no text without a browser or a login / لا نص فيه دون متصفح أو تسجيل دخول")
    return ".html", title or site, html.encode("utf-8", "replace")


def _site(url: str) -> str:
    try:
        return httpx.URL(url).host or url[:80]
    except (httpx.InvalidURL, ValueError):
        return url[:80]


async def _look_up(name: str, port: int) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(name, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(entry[4][0] for entry in found))


def _is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.is_site_local or ip in _IPV4_COMPATIBLE:  # Python calls both global
            return False
        # Some IPv6 addresses only wrap an IPv4 one, which may be local.
        inner = ip.ipv4_mapped or ip.sixtofour or (ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF) if ip in _NAT64 else None)
        if inner is not None:
            ip = inner
    return ip.is_global and not ip.is_multicast


def _decode(body: bytes, kind: str) -> str:
    """By the character set the site or the page names, then like any other text file."""
    named = re.search(r"charset=[\"']?([\w-]+)", kind, re.I)
    in_page = _META_CHARSET.search(body[:4096])
    said = [charset for charset in (named and named[1], in_page and in_page[1].decode("ascii")) if charset]
    for charset in (*said, "utf-8"):
        try:
            return body.decode(charset)
        except (LookupError, UnicodeDecodeError):
            continue
    for charset in said:  # a few damaged bytes are no reason to doubt it
        try:
            text = body.decode(charset, "replace")
        except LookupError:
            continue
        if text.count("\ufffd") * 100 < len(text):
            return text
    return body.decode("cp1256", "replace")
