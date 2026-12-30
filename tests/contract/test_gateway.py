"""Contract tests for OllamaGateway against a fake Ollama (httpx.MockTransport)."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from deskpilot.core.ports import InvalidModelOutput, ModelError, ModelMissing, OllamaUnavailable
from deskpilot.core.schemas import Action, Step, step_json_schema
from deskpilot.core.prompts import TRANSCRIBE_PROMPT
from deskpilot.core.specialties import build_pack
from deskpilot.models.gateway import OllamaGateway, adapt_coordinates

VALID_STEP = {"thought": "open it", "action": {"type": "click", "x": 100, "y": 50}, "risk": "low"}


class FakeOllama:
    """Records requests and answers like Ollama; override ``chat`` per test."""

    def __init__(self, capabilities: list[str] | None = None) -> None:
        self.capabilities = ["completion", "vision", "audio"] if capabilities is None else capabilities
        self.requests: list[httpx.Request] = []
        self.chat: Callable[[dict[str, Any]], httpx.Response] = lambda body: chat_response("ok")
        self.show_status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.12.0"})
        if request.url.path == "/api/show":
            if self.show_status != 200:
                return httpx.Response(self.show_status, json={"error": "model not found"})
            return httpx.Response(200, json={"capabilities": self.capabilities})
        if request.url.path == "/api/chat":
            return self.chat(json.loads(request.content))
        return httpx.Response(404)

    def bodies(self, path: str) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.url.path == path and r.content]

    def count(self, path: str) -> int:
        return sum(1 for r in self.requests if r.url.path == path)


def chat_response(content: str) -> httpx.Response:
    return httpx.Response(200, json={"message": {"role": "assistant", "content": content}, "done": True})


def ndjson(*lines: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, content="\n".join(json.dumps(line) for line in lines) + "\n")


@pytest.fixture
def fake() -> FakeOllama:
    return FakeOllama()


@pytest.fixture
async def gateway(fake: FakeOllama):
    async with OllamaGateway(transport=httpx.MockTransport(fake.handler)) as gw:
        yield gw


# --- host validation ---------------------------------------------------------


@pytest.mark.parametrize("host", ["http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"])
async def test_local_hosts_accepted(host: str) -> None:
    async with OllamaGateway(host=host):
        pass


@pytest.mark.parametrize("host", ["http://192.168.1.5:11434", "https://example.com", "http://ollama.local:11434", "nonsense"])
def test_remote_hosts_rejected(host: str) -> None:
    with pytest.raises(ValueError):
        OllamaGateway(host=host)


# --- health / capabilities ---------------------------------------------------


async def test_health_ok_caches_capabilities(gateway: OllamaGateway, fake: FakeOllama) -> None:
    await gateway.health()
    assert await gateway.capabilities() == ["completion", "vision", "audio"]
    assert fake.count("/api/show") == 1
    assert fake.bodies("/api/show") == [{"model": "qwen3.5:9b"}]


async def test_health_ollama_down() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with OllamaGateway(transport=httpx.MockTransport(down)) as gw:
        with pytest.raises(OllamaUnavailable, match="Ollama is not running at"):
            await gw.health()


async def test_health_model_missing(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.show_status = 404
    with pytest.raises(ModelMissing, match="ollama pull qwen3.5:9b"):
        await gateway.health()


async def test_capabilities_called_once(gateway: OllamaGateway, fake: FakeOllama) -> None:
    assert await gateway.supports_audio() is True
    await gateway.capabilities()
    await gateway.supports_audio()
    assert fake.count("/api/show") == 1


async def test_supports_audio_false_without_audio(fake: FakeOllama) -> None:
    fake.capabilities = ["completion", "vision"]
    async with OllamaGateway(transport=httpx.MockTransport(fake.handler)) as gw:
        assert await gw.supports_audio() is False


# --- request shape -----------------------------------------------------------


async def test_every_chat_body_has_fixed_options(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: chat_response(json.dumps(VALID_STEP)) if "format" in body else chat_response("hello")
    await gateway.preload()
    await gateway.unload()
    await gateway.transcribe(b"RIFF")
    await gateway.plan_step([{"role": "user", "content": "hi"}], (1280, 720))
    [_ async for _ in gateway.chat_stream([{"role": "user", "content": "hi"}])]
    bodies = fake.bodies("/api/chat")
    assert len(bodies) == 5
    assert [b["model"] for b in bodies] == ["qwen3.5:9b"] * 2 + ["gemma4:e4b"] + ["qwen3.5:9b"] * 2
    for body in bodies:
        assert "keep_alive" in body
        if body["messages"]:
            assert body["think"] is False
            assert body["options"]["num_ctx"] == 16384
            assert "temperature" in body["options"]


async def test_preload_and_unload_bodies(gateway: OllamaGateway, fake: FakeOllama) -> None:
    await gateway.preload()
    await gateway.unload()
    preload, unload = fake.bodies("/api/chat")
    assert preload == {"model": "qwen3.5:9b", "messages": [], "keep_alive": "15m", "stream": False,
                       "options": {"num_ctx": 16384}}
    assert unload["keep_alive"] == 0 and unload["messages"] == [] and unload["stream"] is False


# --- transcribe --------------------------------------------------------------


async def test_transcribe_sends_audio_in_images(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: chat_response("  open the browser \n")
    wav = b"RIFF\x00\x01wavdata"
    assert await gateway.transcribe(wav) == "open the browser"
    body = fake.bodies("/api/chat")[0]
    assert body["stream"] is False
    assert body["options"]["temperature"] == 0.0
    [message] = body["messages"]
    assert message["role"] == "user"
    assert message["content"] == TRANSCRIBE_PROMPT
    assert message["images"] == [base64.b64encode(wav).decode()]


async def test_the_voice_model_hears_and_answers_without_a_reload(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: chat_response("hi")
    await gateway.preload_voice()
    await gateway.prefill([{"role": "user", "content": "?"}], voice=True)
    await gateway.transcribe(b"RIFF", names=["nginx", "stock.json"])
    [_ async for _ in gateway.chat_stream([{"role": "user", "content": "hi"}], voice=True)]
    bodies = fake.bodies("/api/chat")
    assert [b["model"] for b in bodies] == ["gemma4:e4b"] * 4
    assert {b["options"]["num_ctx"] for b in bodies} == {16384}  # another size would reload it
    assert bodies[2]["messages"][0]["content"].endswith("for spelling only: nginx, stock.json.")


async def test_a_new_specialty_has_room_for_the_whole_pack(gateway: OllamaGateway, fake: FakeOllama) -> None:
    # Real packs took 518 to 594 tokens. Cut short, the JSON cannot be read and no specialty could be made.
    fake.chat = lambda body: chat_response("{}")
    with pytest.raises(InvalidModelOutput):
        await build_pack("a pharmacist", gateway)
    await gateway.complete([{"role": "user", "content": "hi"}], {"type": "object"})
    pack, short = (body["options"]["num_predict"] for body in fake.bodies("/api/chat"))
    assert pack >= 1200 and short == 300


async def test_prefill_asks_for_one_token_with_the_chat_options(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: chat_response("x")
    await gateway.prefill([{"role": "user", "content": "hi"}])
    options = fake.bodies("/api/chat")[0]["options"]
    assert options == {"num_ctx": 16384, "temperature": 0.2, "num_predict": 1}


async def test_transcribe_empty_result(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: chat_response("   ")
    with pytest.raises(ModelError):
        await gateway.transcribe(b"RIFF")


# --- chat_stream -------------------------------------------------------------


async def test_chat_stream_yields_in_order_and_stops_at_done(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: ndjson(
        {"message": {"content": "Hel"}, "done": False},
        {"message": {"content": ""}, "done": False},
        {"message": {"content": "lo"}, "done": False},
        {"message": {"content": ""}, "done": True},
        {"message": {"content": "IGNORED"}, "done": False},
    )
    chunks = [c async for c in gateway.chat_stream([{"role": "user", "content": "hi"}])]
    assert chunks == ["Hel", "lo"]
    body = fake.bodies("/api/chat")[0]
    assert body["stream"] is True
    assert body["options"]["temperature"] == 0.2


async def test_chat_stream_error_line(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: ndjson({"message": {"content": "a"}, "done": False}, {"error": "out of memory"})
    seen: list[str] = []
    with pytest.raises(ModelError, match="out of memory"):
        async for chunk in gateway.chat_stream([{"role": "user", "content": "hi"}]):
            seen.append(chunk)
    assert seen == ["a"]


async def test_chat_stream_404_is_model_missing(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: httpx.Response(404, json={"error": "model not found"})
    with pytest.raises(ModelMissing, match="ollama pull"):
        [_ async for _ in gateway.chat_stream([{"role": "user", "content": "hi"}])]


async def test_chat_stream_http_error(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: httpx.Response(500, text="boom")
    with pytest.raises(ModelError, match="500.*boom"):
        [_ async for _ in gateway.chat_stream([{"role": "user", "content": "hi"}])]


async def test_chat_stream_retries_once_before_first_chunk(fake: FakeOllama) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("slow")
        return ndjson({"message": {"content": "ok"}, "done": True})

    async with OllamaGateway(transport=httpx.MockTransport(handler)) as gw:
        assert [c async for c in gw.chat_stream([{"role": "user", "content": "hi"}])] == ["ok"]
    assert calls == 2


# --- plan_step ---------------------------------------------------------------


async def test_plan_step_valid(gateway: OllamaGateway, fake: FakeOllama) -> None:
    gateway.model = "gemma4:e4b"  # answers in image pixels; Qwen's 0-1000 grid is tested below
    fake.chat = lambda body: chat_response(json.dumps(VALID_STEP))
    step = await gateway.plan_step([{"role": "user", "content": "go"}], (1280, 720))
    assert step.action.type == "click" and (step.action.x, step.action.y) == (100, 50)
    body = fake.bodies("/api/chat")[0]
    assert body["format"] == step_json_schema()
    assert body["options"]["temperature"] == 0.1
    assert body["stream"] is False


async def test_plan_step_invalid_then_valid(gateway: OllamaGateway, fake: FakeOllama) -> None:
    replies = iter(["not json at all", json.dumps(VALID_STEP)])
    fake.chat = lambda body: chat_response(next(replies))
    original = [{"role": "user", "content": "go"}]
    step = await gateway.plan_step(original, (1280, 720))
    assert step.thought == "open it"
    first, second = fake.bodies("/api/chat")
    assert first["messages"] == original
    assert second["messages"][:1] == original
    assert second["messages"][1] == {"role": "assistant", "content": "not json at all"}
    correction = second["messages"][2]
    assert correction["role"] == "user"
    assert "not valid JSON for the required schema" in correction["content"]
    assert correction["content"].endswith("Reply again with only the JSON object.")
    assert original == [{"role": "user", "content": "go"}]  # caller's list untouched


async def test_plan_step_invalid_twice(gateway: OllamaGateway, fake: FakeOllama) -> None:
    fake.chat = lambda body: chat_response('{"thought": "x"}')
    with pytest.raises(InvalidModelOutput):
        await gateway.plan_step([{"role": "user", "content": "go"}], (1280, 720))
    assert fake.count("/api/chat") == 2


async def test_plan_step_adapts_qwen_coordinates(fake: FakeOllama) -> None:
    step = {"thought": "t", "action": {"type": "click", "x": 500, "y": 500}}
    fake.chat = lambda body: chat_response(json.dumps(step))
    async with OllamaGateway(model="qwen3.5:9b", transport=httpx.MockTransport(fake.handler)) as gw:
        result = await gw.plan_step([{"role": "user", "content": "go"}], (1280, 720))
    assert (result.action.x, result.action.y) == (640, 360)


# --- transport retry ---------------------------------------------------------


async def test_timeout_retried_once_then_success() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("slow")
        return chat_response(json.dumps(VALID_STEP))

    async with OllamaGateway(transport=httpx.MockTransport(handler)) as gw:
        step = await gw.plan_step([{"role": "user", "content": "go"}], (1280, 720))
    assert calls == 2 and step.action.type == "click"


async def test_timeout_twice_raises_model_error() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("slow")

    async with OllamaGateway(transport=httpx.MockTransport(handler)) as gw:
        with pytest.raises(ModelError):
            await gw.preload()
    assert calls == 2


async def test_connect_error_after_retry_is_unavailable() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("refused")

    async with OllamaGateway(transport=httpx.MockTransport(handler)) as gw:
        with pytest.raises(OllamaUnavailable):
            await gw.preload()
    assert calls == 2


# --- adapt_coordinates -------------------------------------------------------


def click(x: int | None, y: int | None) -> Step:
    return Step(thought="t", action=Action(type="click", x=x, y=y))


def test_adapt_gemma_unchanged() -> None:
    original = click(300, 200)
    adapted = adapt_coordinates("gemma4:e4b", original, (1280, 720))
    assert (adapted.action.x, adapted.action.y) == (300, 200)
    assert adapted is not original


def test_adapt_gemma_clamps() -> None:
    adapted = adapt_coordinates("gemma4:e4b", click(5000, -20), (1280, 720))
    assert (adapted.action.x, adapted.action.y) == (1279, 0)


def test_adapt_qwen_normalized_grid() -> None:
    adapted = adapt_coordinates("qwen3.5:9b", click(500, 500), (1280, 720))
    assert (adapted.action.x, adapted.action.y) == (640, 360)


def test_adapt_qwen_pixels_when_over_1000() -> None:
    adapted = adapt_coordinates("Qwen3-VL", click(1200, 300), (1280, 720))
    assert (adapted.action.x, adapted.action.y) == (1200, 300)


def test_adapt_qwen_full_scale_clamped() -> None:
    adapted = adapt_coordinates("qwen3.5:9b", click(1000, 1000), (1280, 720))
    assert (adapted.action.x, adapted.action.y) == (1279, 719)


def test_adapt_without_point_is_copy() -> None:
    step = Step(thought="t", action=Action(type="type", text="hi"))
    adapted = adapt_coordinates("qwen3.5:9b", step, (1280, 720))
    assert adapted == step and adapted is not step


# --- box_2d grounding (added after measuring gemma4 on real targets) ---------

def _box_step(box):
    from deskpilot.core.schemas import Action, Step
    return Step(thought="t", action=Action(type="click", box_2d=box))


def test_adapt_box_2d_center_to_pixels():
    out = adapt_coordinates("gemma4:e4b", _box_step([400, 200, 600, 300]), (1280, 720))
    assert (out.action.x, out.action.y) == (320, 360)


def test_adapt_box_2d_wins_over_qwen_normalization():
    out = adapt_coordinates("qwen3.5:9b", _box_step([0, 0, 1000, 1000]), (1000, 500))
    assert (out.action.x, out.action.y) == (500, 250)


def test_adapt_box_2d_invalid_falls_back_to_xy():
    from deskpilot.core.schemas import Action, Step
    step = Step(thought="t", action=Action(type="click", x=10, y=20, box_2d=[5, 5]))
    out = adapt_coordinates("gemma4:e4b", step, (100, 100))
    assert (out.action.x, out.action.y) == (10, 20)


async def test_read_target_parses_text_and_password_flag():
    fake = FakeOllama()
    replies = iter(['{"text": "Send", "password_field": false}', '{"text": "Password", "password_field": true}', "not json"])
    fake.chat = lambda body: chat_response(next(replies))
    async with OllamaGateway(transport=httpx.MockTransport(fake.handler)) as gw:
        assert await gw.read_target(b"\x89PNGfake") == "Send"
        assert await gw.read_target(b"\x89PNGfake") == "password field: Password"
        assert await gw.read_target(b"\x89PNGfake") == ""
    body = fake.bodies("/api/chat")[0]
    assert body["format"]["required"] == ["text", "password_field"]
    assert body["options"]["temperature"] == 0.0 and body["messages"][0]["images"]


async def test_a_proxy_from_the_environment_never_sees_the_requests(monkeypatch):
    seen: list[bytes] = []

    async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        seen.append(await reader.read(100))
        writer.close()

    server = await asyncio.start_server(proxy, "127.0.0.1", 0)
    address = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, address)
    async with server, OllamaGateway(host="http://127.0.0.1:9") as gateway:  # nothing listens there
        with pytest.raises(OllamaUnavailable):
            await gateway.preload()
    assert seen == []


# --- tools -------------------------------------------------------------------

async def test_tools_are_offered_and_calls_come_back(fake, gateway):
    call = {"function": {"name": "search", "arguments": {"text": "pay"}}}
    fake.chat = lambda body: httpx.Response(200, json={"message": {"role": "assistant", "content": "", "tool_calls": [call]}})
    tools = [{"type": "function", "function": {"name": "search"}}]
    message = await gateway.chat_with_tools([{"role": "user", "content": "q"}], tools)
    assert message == {"role": "assistant", "content": "", "tool_calls": [call]}
    body = fake.bodies("/api/chat")[-1]
    assert body["tools"] == tools and body["options"]["num_ctx"] == 16384 and body["options"]["num_predict"]


async def test_a_long_answer_arrives_in_pieces(fake, gateway):
    fake.chat = lambda body: ndjson({"message": {"content": "It is "}}, {"message": {"content": "here"}}, {"done": True})
    assert (await gateway.chat_with_tools([{"role": "user", "content": "q"}], []))["content"] == "It is here"
    assert fake.bodies("/api/chat")[-1]["stream"] is True


async def test_a_model_without_tools_is_named(fake, gateway):
    fake.chat = lambda body: httpx.Response(400, json={"error": "qwen does not support tools"})
    with pytest.raises(ModelError, match="cannot look into files"):
        await gateway.chat_with_tools([{"role": "user", "content": "q"}], [{}])


async def test_without_tools_the_model_can_only_answer(fake, gateway):
    message = await gateway.chat_with_tools([{"role": "user", "content": "q"}], [])
    assert message == {"role": "assistant", "content": "ok"}
    assert "tools" not in fake.bodies("/api/chat")[-1]
