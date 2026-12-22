"""Interfaces the orchestrator depends on, so it can be tested with fakes."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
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

    def chat_stream(self, messages: list[Message], voice: bool = False) -> AsyncIterator[str]:
        """Stream answer text chunks. ``voice``: answer with the model that heard the question."""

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


class TargetReader(Protocol):
    """Optional ModelClient extra (HLD §4.8): what is under a proposed click point."""

    async def read_target(self, marked_png: bytes) -> str:
        """Return the label/text at the red marker of a small screen crop.

        Password inputs are returned as ``"password field: <label>"``; "" if nothing readable.
        """


class AuditSink(Protocol):
    def write(self, record: dict[str, Any]) -> None: ...
