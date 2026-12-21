"""Agent step schema (HLD §4.7). Sent to Ollama as ``format`` in agent mode."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ActionType = Literal[
    "click", "double_click", "right_click", "type", "key", "scroll",
    "open_app", "wait", "answer", "ask_user", "done",
    "press", "set_text",
]

#: Actions that need a point on the screen.
POINTER_ACTIONS: frozenset[str] = frozenset({"click", "double_click", "right_click"})
#: Actions that end the agent loop.
TERMINAL_ACTIONS: frozenset[str] = frozenset({"answer", "ask_user", "done"})
#: Actions on an element of the UI list (accessibility tree), by id, with no coordinates.
ELEMENT_ACTIONS: frozenset[str] = frozenset({"press", "set_text"})


class Action(BaseModel):
    type: ActionType
    x: int | None = Field(default=None, description="x in the sent image's pixels")
    y: int | None = Field(default=None, description="y in the sent image's pixels")
    box_2d: list[int] | None = Field(
        default=None,
        description="target element box [ymin, xmin, ymax, xmax] normalized to 0-1000 "
        "(Gemma's native grounding format; the gateway turns it into x, y)",
    )
    element: int | None = Field(
        default=None,
        description="id of an element from the UI elements list (press and set_text)",
    )
    text: str | None = Field(default=None, description="text to type, answer, question or summary")
    keys: str | None = Field(default=None, description="key combo such as ctrl+l or Return")
    direction: Literal["up", "down"] | None = None
    app: str | None = Field(default=None, description="application name or desktop id")


class Step(BaseModel):
    thought: str = Field(description="short reason shown to the user")
    action: Action
    risk: Literal["low", "high"] = Field(
        default="low", description="model's own estimate; display only, the policy decides"
    )


def step_json_schema() -> dict[str, Any]:
    """JSON Schema passed as Ollama's ``format`` for structured output."""
    return Step.model_json_schema()
