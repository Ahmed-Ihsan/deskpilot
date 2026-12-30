"""Missions with graded hints, and how far a child is. Everything a child reads is written here by people.

A mission never shows its whole solution. The hints go from a question, over a nudge and a similar
example, to the one step the child is stuck at; the oldest children stop at the example.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from deskpilot.core.grammar import Gender

log = logging.getLogger(__name__)

#: 6 to 8, 9 to 11 and 12 to 15 years. Only this is kept, never the age itself.
Level = Literal["small", "middle", "big"]
LEVELS: tuple[Level, ...] = ("small", "middle", "big")
CATEGORIES = frozenset({"event", "motion", "looks", "control", "sensing", "operator", "variable", "mine"})


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Hint(_Frozen):
    kind: Literal["question", "hint", "example", "step"]
    text: str = Field(min_length=2, max_length=160)
    #: [category, words] or [category, words, [inside], "else", [inside]]; {x} is a field in the block
    blocks: list[Any] = []


class Check(_Frozen):
    """A question that is easy for whoever tried the mission."""

    question: str
    options: list[str] = Field(min_length=2, max_length=3)
    right: int
    why: str

    @model_validator(mode="after")
    def _one_is_right(self) -> Check:
        if not 0 <= self.right < len(self.options):
            raise ValueError("no option is right")
        return self


class Mission(_Frozen):
    id: str = Field(pattern=r"^[a-z0-9_]{1,30}$")
    title: str = Field(max_length=30)
    #: which little film shows the result
    scene: str
    goal: str = Field(max_length=160)
    idea: str
    extra: str = ""
    hints: list[Hint] = Field(min_length=3, max_length=4)
    check: Check


class Course(_Frozen):
    id: str
    title: str
    #: not yet read by the teachers of the course
    draft: bool = False
    levels: dict[Level, list[Mission]]


def load_course(name: str = "scratch") -> Course:
    path = Path(__file__).parent / "missions" / f"{name}.json"
    return Course(**json.loads(path.read_text(encoding="utf-8")))


@dataclass(frozen=True)
class Child:
    """What is remembered: no name, no age, nothing that was written or said."""

    companion: Literal["luna", "leo"] = "luna"
    address: Gender = "f"
    level: Level | None = None
    done: tuple[str, ...] = field(default=())  # "small/walk"

    @property
    def voice(self) -> Gender:
        return "m" if self.companion == "leo" else "f"

    @property
    def feathers(self) -> int:
        return len(self.done)

    def finished(self, level: Level, mission: Mission) -> bool:
        return f"{level}/{mission.id}" in self.done

    def finish(self, level: Level, mission: Mission) -> Child:
        key = f"{level}/{mission.id}"
        return self if key in self.done else replace(self, done=(*self.done, key))

    def open_missions(self, missions: list[Mission], level: Level) -> int:
        """How many can be entered: all finished ones and the next."""
        first = next((i for i, mission in enumerate(missions) if not self.finished(level, mission)), len(missions) - 1)
        return first + 1


class ChildStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Child:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return Child("leo" if data.get("companion") == "leo" else "luna", "m" if data.get("address") == "m" else "f",
                         data["level"] if data.get("level") in LEVELS else None, tuple(map(str, data.get("done", ()))))
        except FileNotFoundError:
            return Child()
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            log.warning("starting again, the saved progress cannot be read: %s", exc)
            return Child()

    def save(self, child: Child) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fresh = self._path.with_suffix(".new")
            fresh.write_text(json.dumps({"companion": child.companion, "address": child.address, "level": child.level,
                                         "done": list(child.done)}), encoding="utf-8")
            os.replace(fresh, self._path)
        except OSError as exc:
            log.warning("could not save the progress: %s", exc)
