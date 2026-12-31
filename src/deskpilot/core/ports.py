"""Interfaces the orchestrator depends on, so it can be tested with fakes."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from deskpilot.core.schemas import Step

#: Ollama chat message: {"role": "system"|"user"|"assistant", "content": str, "images": [base64 str]}
Message = dict[str, Any]


class ModelError(RuntimeError):
    """Base class for model gateway failures."""


class OllamaUnavailable(ModelError):
    """Ollama is not reachable at the configured host."""


class ModelMissing(ModelError):
    """The configured model is not pulled."""


class InvalidModelOutput(ModelError):
    """The model returned output that does not match the step schema, even after a retry."""


class SearchError(RuntimeError):
    """The web cannot be searched now; the message is shown to the user ("English / عربي").

    ``refused``: the search engines that did not answer."""

    def __init__(self, message: str, refused: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.refused = refused


@dataclass(frozen=True)
class Hit:
    """One result of a web search. All of it comes from the web: untrusted."""

    title: str
    url: str
    extract: str


@dataclass(frozen=True)
class Fetched:
    """The copy of a web page or PDF on this computer."""

    path: Path
    title: str
    url: str


class WebSearch(Protocol):
    async def set_up(self) -> None:
        """Download the search service and start it."""

    async def start(self) -> None: ...

    async def search(self, phrase: str) -> tuple[list[Hit], tuple[str, ...]]:
        """Results, best first, and the search engines that refused."""

    async def update(self) -> None: ...

    async def close(self) -> None: ...


class ModelClient(Protocol):
    model: str

    async def health(self) -> None:
        """Raise OllamaUnavailable / ModelMissing if not usable."""

    async def preload(self) -> None:
        """Load the model into memory with keep_alive, without generating."""

    async def supports_audio(self) -> bool: ...

    async def transcribe(self, wav: bytes, names: Sequence[str] = ()) -> str:
        """Call 1 of the voice path: WAV → the user's request as text.

        ``names`` are names on the screen that may be spoken.
        """

    def chat_stream(
        self, messages: list[Message], voice: bool = False, temperature: float | None = None, model: str = ""
    ) -> AsyncIterator[str]:
        """Stream answer text chunks. ``voice``: answer with the model that heard the question.

        ``temperature`` replaces the configured one, for talk that may wander; ``model`` replaces the model.
        """

    async def complete(self, messages: list[Message], schema: dict[str, Any], voice: bool = False,
                       max_tokens: int = 300) -> str:
        """A JSON reply that follows ``schema``. One longer than ``max_tokens`` is cut off and cannot be read."""

    async def chat_with_tools(self, messages: list[Message], tools: list[dict[str, Any]]) -> Message:
        """The model's next message: an answer in ``content``, or ``tool_calls``."""

    async def embed(self, texts: Sequence[str], many: bool = False) -> list[list[float]]:
        """A vector for the meaning of each text. ``many``: use the GPU, which the chat model then leaves."""

    async def release_embedder(self) -> None:
        """Give the GPU back after many texts."""

    async def read_page(self, png: bytes, prompt: str) -> str:
        """The text on a picture of a page."""

    async def plan_step(self, messages: list[Message], image_size: tuple[int, int]) -> Step:
        """Ask for one agent step with the step schema as ``format``.

        Coordinates in the returned step are in the sent image's pixels
        (the gateway applies the per-model coordinate adapter).
        Raises InvalidModelOutput after one retry.
        """


class HeadStart(Protocol):
    """Optional ModelClient extra: work done while the user is still talking or typing."""

    async def prefill(self, messages: list[Message], voice: bool = False) -> None:
        """Evaluate a prompt so a request that starts with it answers sooner."""

    async def preload_voice(self) -> None:
        """Load the model that hears and answers spoken questions."""


class AgentError(Exception):
    """An outside agent could not answer; the message is shown to the user."""


@dataclass(frozen=True)
class AgentRequest:
    kind: str
    model: str
    prompt: str
    image_b64: str | None = field(default=None, repr=False)
    #: the only folder whose files the agent may read (None: none)
    folder: Path | None = None
    allow_edits: bool = False


@dataclass(frozen=True)
class AgentText:
    text: str


@dataclass(frozen=True)
class AgentActivity:
    """Something the agent did on the way, such as reading a file."""

    text: str


class AgentRunner(Protocol):
    """Outside agents (Claude Code, OpenCode) that can answer a question."""

    def run(self, request: AgentRequest) -> AsyncIterator[AgentText | AgentActivity]:
        """Stream the answer. Raises AgentError."""


class TargetReader(Protocol):
    """Optional ModelClient extra (HLD §4.8): what is under a proposed click point."""

    async def read_target(self, marked_png: bytes) -> str:
        """Return the label/text at the red marker of a small screen crop.

        Password inputs are returned as ``"password field: <label>"``; "" if nothing readable.
        """


class AuditSink(Protocol):
    def write(self, record: dict[str, Any]) -> None: ...
