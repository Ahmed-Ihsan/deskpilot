"""The server for linked phones, asked the way the app asks it."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import socket
import ssl
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from deskpilot.core.phone import PhoneEvent
from deskpilot.phone import discovery, server as server_module
from deskpilot.phone.discovery import Beacon
from deskpilot.phone.identity import load_or_create
from deskpilot.phone.registry import Registry
from deskpilot.phone.server import PhoneServer
from test_voice import tone, wav


class FakeDesk:
    """Answers "Hello" in two parts; with ``slow`` it waits for ``go`` in between."""

    def __init__(self) -> None:
        self.questions, self.cancelled = [], asyncio.Event()
        self.slow, self.busy = False, False
        self.started, self.go = asyncio.Event(), asyncio.Event()
        self.error: Exception | None = None

    def document_names(self):
        return ("عقد.pdf",)

    async def ask_from_phone(self, question, tell):
        self.questions.append(question)
        if self.busy:
            tell(PhoneEvent("error", "busy", kind="busy"))
            return
        if self.error:
            raise self.error
        self.busy = True
        try:
            tell(PhoneEvent("chunk", "Hel"))
            self.started.set()
            if self.slow:
                await self.go.wait()
            tell(PhoneEvent("sources", sources=(("A", "عقد.pdf", 2),)))
            tell(PhoneEvent("done", "Hello"))
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        finally:
            self.busy = False


class Rig:
    def __init__(self, folder) -> None:
        self.desk, self.registry, self.identity = FakeDesk(), Registry(folder), load_or_create(folder)
        self.paired = []
        self.server = PhoneServer(self.desk, self.registry, self.identity, 0, computer="desk", hears=lambda: True,
                                  version="1.2.3", on_paired=self.paired.append, host="127.0.0.1")

    def client(self, token="") -> httpx.AsyncClient:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.load_verify_locations(self.identity.cert)
        return httpx.AsyncClient(verify=context, base_url=f"https://127.0.0.1:{self.server.port}", trust_env=False, timeout=10,
                                 headers={"Authorization": f"Bearer {token}"} if token else {})

    def link(self, name="Pixel"):
        return self.registry.pair(self.registry.new_code(), name)


@pytest.fixture
async def rig(tmp_path):
    rig = Rig(tmp_path / "phone")
    await rig.server.start()
    yield rig
    await rig.server.close()


@pytest.fixture
async def phone(rig):
    linked, token = rig.link()
    async with rig.client(token) as client:
        client.phone = linked
        yield client


async def lines(client, **body) -> list[dict]:
    reply = await client.post("/v1/ask", json=body)
    assert reply.status_code == 200, reply.text
    return [json.loads(line) for line in reply.text.splitlines()]


async def soon(condition) -> None:
    async with asyncio.timeout(2):
        while not condition():
            await asyncio.sleep(0.01)


# ---------------------------------------------------------------- the foundation: TLS and a stream inside the Qt loop

UNDER_QT = """
import asyncio, json, sys, pathlib, tempfile
from PySide6.QtWidgets import QApplication
import qasync
from test_phone_server import Rig
from deskpilot.phone.discovery import Beacon

app = QApplication([])
loop = qasync.QEventLoop(app)
asyncio.set_event_loop(loop)

async def main():
    rig = Rig(pathlib.Path(tempfile.mkdtemp()))
    rig.desk.slow = True
    await rig.server.start()
    beacon = Beacon(rig.identity.fingerprint, 0, rig.server.port, host="127.0.0.1")
    await beacon.start()
    beacon.close()
    _, token = rig.link()
    async with rig.client(token) as client, client.stream("POST", "/v1/ask", json={"text": "hi"}) as reply:
        got = []
        async for line in reply.aiter_lines():
            got.append(json.loads(line)["type"])
            if got == ["chunk"]:
                print("first", flush=True)
                rig.desk.go.set()
    print(*got, flush=True)
    await rig.server.close()

with loop:
    loop.run_until_complete(asyncio.wait_for(main(), 20))
"""


def test_streams_over_tls_under_qasync():
    run = subprocess.run([sys.executable, "-c", UNDER_QT], capture_output=True, text=True, timeout=40,
                         env={**os.environ, "PYTHONPATH": str(Path(__file__).parent)})
    assert run.stdout.splitlines() == ["first", "chunk sources done"], run.stderr


# ---------------------------------------------------------------- linking

async def test_linking_a_phone(rig):
    code = rig.registry.new_code()
    async with rig.client() as client:
        reply = await client.post("/v1/pair", json={"code": code, "name": "Pixel"})
        assert reply.status_code == 200 and reply.json()["computer"] == "desk"
        token = reply.json()["token"]
        assert rig.paired == [rig.registry.find(token)] and reply.json()["id"] == rig.paired[0].id
        again = await client.post("/v1/pair", json={"code": code, "name": "Pixel"})
        assert (again.status_code, again.json()) == (403, {"error": "bad_code"})
        hello = await client.get("/v1/hello", headers={"Authorization": f"Bearer {token}"})
    assert hello.json() == {"api": 1, "version": "1.2.3", "computer": "desk", "hears": True, "documents": ["عقد.pdf"]}


@pytest.mark.parametrize("body", [{"code": 5, "name": "x"}, [], {"code": "x", "name": 3}])
async def test_a_damaged_request_to_link(rig, body):
    async with rig.client() as client:
        assert (await client.post("/v1/pair", json=body)).status_code == 400


async def test_a_long_request_to_link(rig):
    async with rig.client() as client:
        assert (await client.post("/v1/pair", content=b"x" * 5000)).status_code == 413


@pytest.mark.parametrize("token", ["", "wrong", "ü"])
async def test_unknown_phones_get_nothing(rig, token):
    async with rig.client() as client:
        headers = {"Authorization": f"Bearer {token}".encode()} if token else {}
        for method, path in (("GET", "/v1/hello"), ("POST", "/v1/ask"), ("POST", "/v1/stop")):
            reply = await client.request(method, path, headers=headers, json={"text": "hi"} if method == "POST" else None)
            assert (reply.status_code, reply.json()) == (401, {"error": "unknown_phone"})
    assert rig.desk.questions == []


async def test_an_unknown_phone_with_a_large_photo_is_still_told(rig):
    async with rig.client("wrong") as client:
        assert (await client.post("/v1/ask", content=b"x" * 3_000_000)).status_code == 401


# ---------------------------------------------------------------- asking

async def test_the_whole_question_arrives_and_the_answer_comes_in_lines(rig, phone):
    spoken, photo = wav(tone(0.5)), b"any bytes"
    got = await lines(phone, text="كم؟", audio=base64.b64encode(spoken).decode(), photo=base64.b64encode(photo).decode(),
                      documents=True, history=[["q", "a"]])
    assert got == [{"type": "chunk", "text": "Hel"},
                   {"type": "sources", "items": [{"label": "A", "document": "عقد.pdf", "page": 2}]},
                   {"type": "done", "text": "Hello"}]
    question = rig.desk.questions[0]
    assert (question.text, question.wav, question.photo, question.documents, question.history) == (
        "كم؟", spoken, photo, True, (("q", "a"),))


@pytest.mark.parametrize("body", [
    b"{", b"[]", b"\xff", b"[" * 100_000, b"{}", b'{"text": " "}', b'{"photo": "AAAA"}', b'{"text": 4}', b'{"text": "a", "documents": "yes"}',
    b'{"text": "a", "photo": "?"}', b'{"text": "a", "photo": 4}', b'{"text": "a", "history": [["q"]]}', b'{"text": "a", "history": [["q", 1]]}',
    b'{"text": "a", "history": 4}', json.dumps({"text": "a" * 8001}).encode()])
async def test_what_is_no_question_is_refused(rig, phone, body):
    reply = await phone.post("/v1/ask", content=body)
    assert (reply.status_code, reply.json()) == (400, {"error": "bad_request"})
    assert rig.desk.questions == []


async def test_a_question_that_is_too_large(rig, phone):
    assert (await phone.post("/v1/ask", content=b" " * (16 * 1024 * 1024 + 1))).status_code == 413

    async def pieces():
        for _ in range(17):
            yield b" " * 1024 * 1024

    assert (await phone.post("/v1/ask", content=pieces())).status_code == 413  # without a length


async def test_unknown_paths(phone):
    assert (await phone.get("/")).status_code == 404
    assert (await phone.get("/v1/ask")).status_code == 404


@pytest.mark.parametrize("recording", [b"no sound", wav(tone(0.1))[:30], wav(tone(125)),
                                       wav(tone(0.5)).replace((16000).to_bytes(4, "little"), (44100).to_bytes(4, "little"))])
async def test_recordings_of_another_kind(rig, phone, recording):
    got = await lines(phone, audio=base64.b64encode(recording).decode())
    assert [(line["type"], line["kind"]) for line in got] == [("error", "bad_audio")] and rig.desk.questions == []


async def test_silence_is_filled_and_the_end_is_told(rig, phone, monkeypatch):
    monkeypatch.setattr(server_module, "WAIT_SECONDS", 0.05)
    rig.desk.slow = True
    asyncio.get_running_loop().call_later(0.3, rig.desk.go.set)
    kinds = [line["type"] for line in await lines(phone, text="hi")]
    assert kinds[0] == "chunk" and kinds.count("wait") >= 2 and kinds[-1] == "done"


async def test_a_fault_of_the_desk_is_an_error_line(rig, phone):
    rig.desk.error = RuntimeError("odd")
    got = await lines(phone, text="hi")
    assert (got[-1]["type"], got[-1]["kind"]) == ("error", "other")


# ---------------------------------------------------------------- endings

async def test_a_phone_that_goes_away_stops_its_question(rig, phone):
    rig.desk.slow = True
    async with phone.stream("POST", "/v1/ask", json={"text": "hi"}):
        await rig.desk.started.wait()
    async with asyncio.timeout(1):
        await rig.desk.cancelled.wait()


async def test_a_removed_phone_is_cut_off(rig, phone):
    rig.desk.slow = True
    asking = asyncio.create_task(phone.post("/v1/ask", json={"text": "hi"}))
    await rig.desk.started.wait()
    rig.registry.remove(phone.phone.id)
    async with asyncio.timeout(1):
        await rig.server.drop(phone.phone.id)
        await asyncio.gather(asking, return_exceptions=True)
    assert rig.desk.cancelled.is_set()
    assert (await phone.get("/v1/hello")).status_code == 401


async def test_closing_ends_answers_and_frees_the_port(rig, phone):
    rig.desk.slow = True
    asking = asyncio.create_task(phone.post("/v1/ask", json={"text": "hi"}))
    await rig.desk.started.wait()
    port = rig.server.port
    async with asyncio.timeout(2):
        await rig.server.close()
        await asyncio.gather(asking, return_exceptions=True)
    assert rig.desk.cancelled.is_set()
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", port)) != 0


async def test_a_phone_stops_only_its_own_question(rig, phone):
    rig.desk.slow = True
    asking = asyncio.create_task(lines(phone, text="hi"))
    await rig.desk.started.wait()
    async with rig.client(rig.link("other")[1]) as other:
        assert [line["kind"] for line in await lines(other, text="me too")] == ["busy"]
        assert (await other.post("/v1/stop")).json() == {"stopped": False}
    assert not rig.desk.cancelled.is_set()
    assert (await phone.post("/v1/stop")).json() == {"stopped": True}
    last = (await asking)[-1]
    assert (last["type"], last["kind"]) == ("error", "stopped")
    assert (await phone.post("/v1/stop")).json() == {"stopped": False}


# ---------------------------------------------------------------- strangers and the impatient

async def refused(rig) -> bool:
    async with rig.client() as client:
        with contextlib.suppress(httpx.TransportError):
            await client.get("/v1/hello")
            return False
        return True


async def test_only_the_local_network_is_served(rig, monkeypatch):
    monkeypatch.setattr(server_module, "is_local", lambda address: False)
    assert await refused(rig)


async def opened(rig):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.load_verify_locations(rig.identity.cert)
    return await asyncio.open_connection("127.0.0.1", rig.server.port, ssl=context)


async def test_no_more_than_eight_connections(rig):
    held = [await opened(rig) for _ in range(12)]
    await soon(lambda: rig.server.connections == 8)
    for _, writer in held:
        writer.close()
    await soon(lambda: rig.server.connections == 0)


async def test_strangers_cannot_keep_a_linked_phone_out(rig, phone):
    held = [await opened(rig) for _ in range(8)]
    await soon(lambda: rig.server.connections == 8)
    assert (await phone.get("/v1/hello")).status_code == 200
    for _, writer in held:
        writer.close()


async def test_strangers_cannot_end_an_answer(rig, phone):
    rig.desk.slow = True
    asking = asyncio.create_task(lines(phone, text="hi"))
    await rig.desk.started.wait()
    held = [await opened(rig) for _ in range(12)]
    rig.desk.go.set()
    assert (await asking)[-1]["type"] == "done"
    for _, writer in held:
        writer.close()


async def test_a_slow_request_to_link_is_let_go(rig, monkeypatch):
    monkeypatch.setattr(server_module, "HEADER_SECONDS", 0.2)
    reader, writer = await opened(rig)
    writer.write(b"POST /v1/pair HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\n{")
    async with asyncio.timeout(2):
        assert await reader.read() == b""
    writer.close()


@pytest.mark.skipif(not hasattr(socket, "TCP_USER_TIMEOUT"), reason="only Linux has it")
async def test_a_phone_that_leaves_without_a_word_is_noticed(rig):
    """The kernel ends the connection when nothing is confirmed for this long; a test cannot cut the loopback."""
    _, writer = await opened(rig)
    await soon(lambda: rig.server.connections == 1)
    (connection,) = rig.server._open.values()
    kept = connection._writer.get_extra_info("socket").getsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT)
    assert kept == server_module.LOST_SECONDS * 1000
    writer.close()


async def test_who_says_nothing_is_let_go(rig, monkeypatch):
    monkeypatch.setattr(server_module, "HEADER_SECONDS", 0.1)
    reader, writer = await opened(rig)
    async with asyncio.timeout(2):
        assert await reader.read() == b""
    writer.close()


async def test_what_is_no_http_is_let_go(rig):
    reader, writer = await opened(rig)
    writer.write(b"\x00nonsense\r\n\r\n" * 3)
    async with asyncio.timeout(2):
        await reader.read()
    writer.close()
    await soon(lambda: rig.server.connections == 0)


async def test_nothing_private_is_logged(rig, caplog):
    caplog.set_level(logging.DEBUG)
    _, token = rig.link("SECRET-NAME")
    async with rig.client(token) as client:
        rig.desk.error = RuntimeError("odd")
        await lines(client, text="SECRET-QUESTION")
        await client.post("/v1/ask", content=b'{"text": "SECRET-QUESTION", "photo": 3}')
    ours = "".join(record.getMessage() for record in caplog.records if record.name.startswith("deskpilot"))
    assert "SECRET" not in ours and token not in ours


# ---------------------------------------------------------------- finding the computer again

@pytest.fixture
async def beacon():
    beacon = Beacon("ab" * 32, 0, 4711, host="127.0.0.1")
    await beacon.start()
    yield beacon
    beacon.close()


async def reply_to(beacon, data: bytes) -> bytes | None:
    loop = asyncio.get_running_loop()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        sock.bind(("127.0.0.1", 0))
        await loop.sock_sendto(sock, data, ("127.0.0.1", beacon.port))
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(0.3):
                return await loop.sock_recv(sock, 200)
    return None


async def test_the_computer_answers_who_knows_it(beacon):
    assert await reply_to(beacon, b"deskpilot?1 abababababababab") == b"deskpilot!1 abababababababab 4711"


@pytest.mark.parametrize("data", [b"deskpilot?1 cdcdcdcdcdcdcdcd", b"deskpilot?1 ab", b"deskpilot?1", b"\xff\x00", b""])
async def test_others_get_silence(beacon, data):
    assert await reply_to(beacon, data) is None


async def test_strangers_get_silence(beacon, monkeypatch):
    monkeypatch.setattr(discovery, "is_local", lambda address: False)
    assert await reply_to(beacon, b"deskpilot?1 abababababababab") is None
