"""Ollama model gateway (HLD §4.6): the only place that talks to the model.

Only a local Ollama is allowed (HLD S6). Every chat request carries
``num_ctx``, ``keep_alive`` and ``think: false``; non-stream calls get one
transport retry; agent steps get one schema-correction retry.
"""

from __future__ import annotations

import base64
import json
import logging
import time
from collections.abc import AsyncIterator, Sequence
from types import TracebackType
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import ValidationError

from deskpilot.core.ports import (
    InvalidModelOutput,
    Message,
    ModelError,
    ModelMissing,
    OllamaUnavailable,
)
from deskpilot.core.prompts import build_transcribe_messages
from deskpilot.core.schemas import Step, step_json_schema

log = logging.getLogger(__name__)

LOCAL_HOSTNAMES: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


# ReadError/RemoteProtocolError: a kept-alive connection closed by the server; safe to retry once.
_TRANSPORT_ERRORS = (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError)
_MAX_ERROR_CHARS = 200
_ALL_LAYERS = 99
#: Longest answer about a project; with what it read before, it must fit into the context.
_TOOL_TOKENS = 1800
_EMBED_CTX = 2048  # a passage has at most about 500 tokens
_PAGE_TOKENS = 2500  # a full page has about 1200; more is the model repeating itself


def adapt_coordinates(model: str, step: Step, image_size: tuple[int, int]) -> Step:
    """Return a copy of ``step`` with x/y in the sent image's pixels (HLD §4.6)."""
    action = step.action
    width, height = image_size
    box = _box_center(action.box_2d)
    if box is not None:
        # box_2d is [ymin, xmin, ymax, xmax] on a 0-1000 grid; measured ~2.5x more
        # accurate than asking gemma4 for pixel x/y directly (45px vs 112px mean error).
        x, y = round(box[0] / 1000 * width), round(box[1] / 1000 * height)
    elif action.x is None or action.y is None:
        return step.model_copy(deep=True)
    else:
        x, y = action.x, action.y
    if box is None and "qwen" in model.lower() and x <= 1000 and y <= 1000:
        x = round(x / 1000 * width)
        y = round(y / 1000 * height)
    x = max(0, min(x, width - 1))
    y = max(0, min(y, height - 1))
    return step.model_copy(update={"action": action.model_copy(update={"x": x, "y": y})}, deep=True)


def _box_center(box: list[int] | None) -> tuple[float, float] | None:
    """Center (x, y) on the 0-1000 grid of a [ymin, xmin, ymax, xmax] box, or None if unusable."""
    if not box or len(box) != 4:
        return None
    y0, x0, y1, x1 = (max(0, min(1000, v)) for v in box)
    if y1 < y0 or x1 < x0:
        return None
    return (x0 + x1) / 2, (y0 + y1) / 2


def _validate_host(host: str) -> None:
    hostname = urlparse(host).hostname
    if hostname not in LOCAL_HOSTNAMES:
        raise ValueError(f"Only a local Ollama is allowed (127.0.0.1/localhost/::1), got {host!r}")


def _short_validation_error(exc: ValidationError) -> str:
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(part) for part in first.get("loc", ()))
    text = f"{loc}: {first.get('msg', 'invalid')}" if loc else str(first.get("msg", "invalid"))
    return text[:_MAX_ERROR_CHARS]


def _message_content(data: dict[str, Any]) -> str:
    message = data.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return content if isinstance(content, str) else ""


def _raise_for_status(status: int, body: str, model: str) -> None:
    if status < 400:
        return
    if status == 404:
        raise ModelMissing(f"Model '{model}' not found. Run: ollama pull {model}")
    raise ModelError(f"Ollama returned HTTP {status}: {body}")


class OllamaGateway:
    """ModelClient implementation backed by a local Ollama server."""

    def __init__(
        self,
        *,
        model: str = "qwen3.5:9b",
        host: str = "http://127.0.0.1:11434",
        num_ctx: int = 16384,
        keep_alive: str = "15m",
        temperature_agent: float = 0.1,
        temperature_chat: float = 0.2,
        timeout_s: float = 60.0,
        voice_model: str = "gemma4:e4b",
        embed_model: str = "bge-m3",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        _validate_host(host)
        self.model = model
        self._host = host
        self._num_ctx = num_ctx
        self._keep_alive = keep_alive
        self._temperature_agent = temperature_agent
        self._temperature_chat = temperature_chat
        self._voice_model = voice_model
        self._embed_model = embed_model
        self._capabilities: list[str] | None = None
        # trust_env=False: with HTTP_PROXY set, screenshots would travel through the proxy (HLD S6).
        self._client = httpx.AsyncClient(base_url=host, timeout=timeout_s, transport=transport, trust_env=False)

    def use_models(self, model: str, voice_model: str) -> None:
        """Other models from the next request on."""
        self.model, self._voice_model = model, voice_model
        self._capabilities = None

    # --- lifecycle -------------------------------------------------------

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> OllamaGateway:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    # --- low-level transport ---------------------------------------------

    def _unavailable(self) -> OllamaUnavailable:
        return OllamaUnavailable(f"Ollama is not running at {self._host}")

    async def _post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        """POST with one retry on timeout/connect failure; maps HTTP errors."""
        for attempt in (1, 2):
            try:
                response = await self._client.post(path, json=body)
            except _TRANSPORT_ERRORS as exc:
                log.warning("Ollama POST %s failed (attempt %d/2): %s", path, attempt, exc)
                if attempt == 1:
                    continue
                raise self._transport_failure(exc) from exc
            _raise_for_status(response.status_code, response.text, body.get("model", self.model))
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    def _transport_failure(self, exc: Exception) -> ModelError:
        if isinstance(exc, httpx.ConnectError):
            return self._unavailable()
        return ModelError(f"Ollama request timed out: {exc!r}")

    async def _post_json(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        response = await self._post(path, body)
        try:
            data = response.json()
        except ValueError as exc:
            raise ModelError(f"Ollama returned a non-JSON response from {path}") from exc
        if not isinstance(data, dict):
            raise ModelError(f"Unexpected response shape from {path}")
        if data.get("error"):
            raise ModelError(str(data["error"]))
        return data

    def _chat_body(
        self,
        messages: list[Message],
        *,
        temperature: float,
        stream: bool,
        voice: bool = False,
        response_format: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._voice_model if voice else self.model,
            "messages": messages,
            "stream": stream,
            "think": False,
            "keep_alive": self._keep_alive,
            "options": {"num_ctx": self._num_ctx, "temperature": temperature},
        }
        if response_format is not None:
            body["format"] = response_format
        return body

    # --- health / capabilities -------------------------------------------

    async def health(self) -> None:
        await self._check_version()
        await self._load_capabilities()

    async def _check_version(self) -> None:
        try:
            response = await self._client.get("/api/version")
        except _TRANSPORT_ERRORS as exc:
            raise self._unavailable() from exc
        if response.status_code >= 400:
            raise ModelError(f"Ollama returned HTTP {response.status_code}: {response.text}")

    async def _load_capabilities(self) -> list[str]:
        try:
            response = await self._client.post("/api/show", json={"model": self.model})
        except _TRANSPORT_ERRORS as exc:
            raise self._transport_failure(exc) from exc
        _raise_for_status(response.status_code, response.text, self.model)
        caps = response.json().get("capabilities") or []
        self._capabilities = [str(cap) for cap in caps]
        return self._capabilities

    async def capabilities(self) -> list[str]:
        if self._capabilities is None:
            await self._load_capabilities()
        assert self._capabilities is not None
        return self._capabilities

    async def supports_audio(self) -> bool:
        return "audio" in await self.capabilities()

    # --- model residency -------------------------------------------------

    async def preload(self) -> None:
        await self._post_json("/api/chat", self._residency_body(self._keep_alive))

    async def unload(self) -> None:
        await self._post_json("/api/chat", self._residency_body(0))

    def _residency_body(self, keep_alive: str | int) -> dict[str, Any]:
        # Without the same num_ctx, Ollama loads the model again for the first real request.
        return {"model": self.model, "messages": [], "keep_alive": keep_alive, "stream": False,
                "options": {"num_ctx": self._num_ctx}}

    # --- voice call 1 ----------------------------------------------------

    async def preload_voice(self) -> None:
        """Load the voice model while the user is still talking."""
        await self._post_json("/api/chat", {**self._residency_body(self._keep_alive), "model": self._voice_model})

    async def transcribe(self, wav: bytes, names: Sequence[str] = ()) -> str:
        """The user's words. ``names``: names on the screen, to get their spelling right."""
        body = self._chat_body(build_transcribe_messages(wav, names), temperature=0.0, stream=False, voice=True)
        started = time.monotonic()
        data = await self._post_json("/api/chat", body)
        text = _message_content(data).strip()
        log.info("transcribed %d audio bytes in %.2fs", len(wav), time.monotonic() - started)
        if not text:
            raise ModelError("model returned an empty transcription")
        return text

    # --- plain chat ------------------------------------------------------

    async def prefill(self, messages: list[Message], voice: bool = False) -> None:
        """Let the model read ``messages`` ahead of the real question.

        Ollama keeps the evaluated prompt, so a following request that starts the same way only
        pays for what is new (first token 0.4 s instead of 1.6 s with a screenshot).
        """
        body = self._chat_body(messages, temperature=self._temperature_chat, stream=False, voice=voice)
        body["options"]["num_predict"] = 1
        await self._post_json("/api/chat", body)

    async def chat_stream(
        self, messages: list[Message], voice: bool = False, temperature: float | None = None, model: str = ""
    ) -> AsyncIterator[str]:
        body = self._chat_body(
            messages, temperature=self._temperature_chat if temperature is None else temperature, stream=True,
            voice=voice)
        if model:
            body["model"] = model
        for attempt in (1, 2):
            yielded = False
            try:
                async with self._client.stream("POST", "/api/chat", json=body) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        _raise_for_status(response.status_code, response.text, body["model"])
                    done = False
                    # Read to the end even after "done": leaving early keeps the connection half open.
                    async for line in response.aiter_lines():
                        if done:
                            continue
                        chunk, done = self._parse_stream_line(line)
                        if chunk:
                            yielded = True
                            yield chunk
                return
            except _TRANSPORT_ERRORS as exc:
                log.warning("Ollama chat stream failed (attempt %d/2): %s", attempt, exc)
                if attempt == 1 and not yielded:
                    continue
                raise self._transport_failure(exc) from exc

    @staticmethod
    def _parse_stream_line(line: str) -> tuple[str, bool]:
        if not line.strip():
            return "", False
        try:
            data = json.loads(line)
        except ValueError as exc:
            raise ModelError("Ollama sent a malformed stream line") from exc
        if data.get("error"):
            raise ModelError(str(data["error"]))
        return _message_content(data), bool(data.get("done"))

    async def complete(self, messages: list[Message], schema: dict[str, Any], voice: bool = False,
                       max_tokens: int = 300) -> str:
        """A JSON reply that follows ``schema``. One longer than ``max_tokens`` is cut off and cannot be read."""
        body = self._chat_body(messages, temperature=0.0, stream=False, voice=voice, response_format=schema)
        body["options"]["num_predict"] = max_tokens
        return _message_content(await self._post_json("/api/chat", body))

    async def chat_with_tools(self, messages: list[Message], tools: list[dict[str, Any]]) -> Message:
        """The model's next message: an answer in ``content``, or ``tool_calls``.

        Streamed, so the timeout is for the wait between two pieces and not for a whole long answer.
        """
        body = self._chat_body(messages, temperature=self._temperature_agent, stream=True)
        body["options"]["num_predict"] = _TOOL_TOKENS
        if tools:
            body["tools"] = tools
        for attempt in (1, 2):
            content, calls = "", []
            try:
                async with self._client.stream("POST", "/api/chat", json=body) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        if "does not support tools" in response.text:
                            raise ModelError(f"{self.model} cannot look into files; choose another model / "
                                             f"الموديل {self.model} لا يستطيع البحث في الملفات، ويلزم موديل آخر")
                        _raise_for_status(response.status_code, response.text, self.model)
                    async for line in response.aiter_lines():
                        content += self._parse_stream_line(line)[0]
                        data = json.loads(line) if line.strip() else {}
                        calls += (data.get("message") or {}).get("tool_calls") or []
                        if data.get("done"):
                            log.info("tool step: %s tokens read, %s written", data.get("prompt_eval_count"), data.get("eval_count"))
                return {"role": "assistant", "content": content, **({"tool_calls": calls} if calls else {})}
            except _TRANSPORT_ERRORS as exc:
                log.warning("Ollama tool step failed (attempt %d/2): %s", attempt, exc)
                if attempt == 2 or content:
                    raise self._transport_failure(exc) from exc
        raise AssertionError("unreachable")  # pragma: no cover

    # --- documents -------------------------------------------------------

    async def embed(self, texts: Sequence[str], many: bool = False) -> list[list[float]]:
        # On the CPU a question takes 0.04 s and the chat model stays on the GPU. A whole book would
        # take minutes there (0.25 s a passage against 0.02 s), so that borrows the GPU.
        # The GPU must be named: without it Ollama goes on with a copy that is loaded on the CPU.
        options = {"num_ctx": _EMBED_CTX, "num_gpu": _ALL_LAYERS if many else 0}
        data = await self._post_json("/api/embed", {
            "model": self._embed_model, "input": list(texts), "truncate": True, "options": options,
            "keep_alive": self._keep_alive})
        vectors = data.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ModelError("the embedding model returned an unexpected number of vectors")
        return vectors

    async def release_embedder(self) -> None:
        await self._post_json("/api/embed", {"model": self._embed_model, "input": [], "keep_alive": 0})

    async def read_page(self, png: bytes, prompt: str) -> str:
        message: Message = {"role": "user", "content": prompt, "images": [base64.b64encode(png).decode("ascii")]}
        body = self._chat_body([message], temperature=0.0, stream=False)
        body["options"]["num_predict"] = _PAGE_TOKENS
        return _message_content(await self._post_json("/api/chat", body))

    # --- agent step ------------------------------------------------------

    async def plan_step(self, messages: list[Message], image_size: tuple[int, int]) -> Step:
        schema = step_json_schema()
        raw = await self._request_step(messages, schema)
        try:
            step = Step.model_validate_json(raw)
        except ValidationError as first_error:
            log.warning("invalid step JSON, retrying once: %s", _short_validation_error(first_error))
            retry_messages = [*messages, *self._correction(raw, first_error)]
            raw = await self._request_step(retry_messages, schema)
            try:
                step = Step.model_validate_json(raw)
            except ValidationError as second_error:
                raise InvalidModelOutput(
                    f"Model returned an invalid step twice: {_short_validation_error(second_error)}"
                ) from second_error
        return adapt_coordinates(self.model, step, image_size)

    async def read_target(self, marked_png: bytes) -> str:
        """Text under the red marker of a crop, for the safety policy (HLD §4.8)."""
        schema = {
            "type": "object",
            "properties": {"text": {"type": "string"}, "password_field": {"type": "boolean"}},
            "required": ["text", "password_field"],
        }
        message: Message = {
            "role": "user",
            "content": (
                "This is a small crop of a screen. A red ring marks one point. Reply with JSON: "
                '"text" = the visible label or text of the UI element under the ring (exactly as '
                'shown, "" if none); "password_field" = true only if that element is a password input.'
            ),
            "images": [base64.b64encode(marked_png).decode("ascii")],
        }
        body = self._chat_body([message], temperature=0.0, stream=False, response_format=schema)
        data = await self._post_json("/api/chat", body)
        try:
            parsed = json.loads(_message_content(data))
        except ValueError:
            return ""
        text = str(parsed.get("text") or "").strip()[:120]
        return f"password field: {text}" if parsed.get("password_field") else text

    async def _request_step(self, messages: list[Message], schema: dict[str, Any]) -> str:
        body = self._chat_body(
            messages, temperature=self._temperature_agent, stream=False, response_format=schema
        )
        data = await self._post_json("/api/chat", body)
        return _message_content(data)

    @staticmethod
    def _correction(raw: str, error: ValidationError) -> list[Message]:
        return [
            {"role": "assistant", "content": raw},
            {
                "role": "user",
                "content": (
                    "Your last reply was not valid JSON for the required schema "
                    f"({_short_validation_error(error)}). Reply again with only the JSON object."
                ),
            },
        ]
