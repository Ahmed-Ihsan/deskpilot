"""Brings the engine and the models onto the computer, and tells how far it is."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass

from deskpilot.setup.engine import Engine, SetupError
from deskpilot.setup.plan import GB, SIZES, Machine, Plan, download_gb, enough_space, is_installed

log = logging.getLogger(__name__)

_LOOK_AGAIN_S = 2.0


@dataclass
class Part:
    """One line in the window. ``key`` is "engine", "model", "voice", "embed" or "special"."""

    key: str
    name: str = ""
    done: int = 0
    total: int = 0
    ready: bool = False

    @property
    def share(self) -> float:
        return 1.0 if self.ready else self.done / self.total if self.total else 0.0


def parts_of(plan: Plan) -> list[Part]:
    """Without repeating a model that does two jobs."""
    parts, seen = [Part("engine")], set()
    for key, name in (("model", plan.model), ("voice", plan.voice_model), *(("special", s) for s in plan.special),
                      ("embed", plan.embed_model)):
        if name and name not in seen:
            seen.add(name)
            parts.append(Part(key, name, total=round(SIZES.get(name, 1.0) * GB)))
    return parts


class Installer:
    def __init__(self, engine: Engine, plan: Plan, machine: Machine, changed: Callable[[list[Part]], None],
                 waiting: Callable[[str], None]) -> None:
        """``waiting``: the user has to install Ollama by hand ("engine_page"), or no longer has to ("")."""
        self._engine, self._plan, self._machine = engine, plan, machine
        self._changed, self._waiting = changed, waiting
        self.parts = parts_of(plan)

    async def run(self) -> None:
        """Raises SetupError. Can be run again; what is there already is not downloaded twice."""
        await self._start_engine()
        installed = await self._engine.installed()
        wanted = [part.name for part in self.parts if part.name]
        if not enough_space(self._machine, wanted, installed):
            raise SetupError("disk", f"{download_gb(wanted, installed) + 5:.0f}")
        for part in self.parts:
            part.ready = part.ready or (bool(part.name) and is_installed(part.name, installed))
        self._tell()
        for part in self.parts:
            if part.ready:
                continue
            try:
                async for part.done, part.total in self._engine.pull(part.name):
                    self._tell()
            except SetupError as exc:
                if part.key != "special" or exc.kind == "network":
                    raise
                log.warning("without the special model: %s", exc)  # the usual one does its work
            part.ready = True
            self._tell()

    async def _start_engine(self) -> None:
        engine = self.parts[0]
        if not await self._engine.start():
            def progress(done: int, total: int) -> None:
                engine.done, engine.total = done, total
                self._tell()

            try:
                await self._engine.fetch(progress)
            except SetupError as exc:
                if exc.kind != "engine_page":
                    raise
                self._waiting("engine_page")
                while not await self._engine.start():
                    await asyncio.sleep(_LOOK_AGAIN_S)
                self._waiting("")
            else:
                await self._engine.start()
        engine.ready = True
        self._tell()

    def _tell(self) -> None:
        self._changed(self.parts)
