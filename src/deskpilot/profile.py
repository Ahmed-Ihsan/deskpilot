"""What the user chose in the window: companion, form of address, specialty, models.

Kept apart from ``config.toml``, which belongs to the user and is never written by the program. A value
the user set there wins.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from deskpilot.config import Config, ModelConfig, UIConfig, VoiceConfig
from deskpilot.core.grammar import Gender
from deskpilot.core.specialties import Specialty, find

log = logging.getLogger(__name__)

CompanionName = Literal["luna", "leo"]


@dataclass(frozen=True)
class Profile:
    companion: CompanionName = "luna"
    address: Gender = "f"
    language: str = "auto"
    specialty: str = "general"
    #: written by the model and approved by the user
    custom: tuple[Specialty, ...] = ()
    #: models chosen for this computer; empty: those of the configuration
    model: str = ""
    voice_model: str = ""
    #: DeskPilot may look at the screen
    see_screen: bool = True
    #: web search was set up
    web: bool = False
    #: the first start is over
    ready: bool = False

    @property
    def voice(self) -> Gender:
        """The grammar of the companion."""
        return "m" if self.companion == "leo" else "f"

    @property
    def pack(self) -> Specialty:
        return find(self.specialty, self.custom)

    def with_pack(self, pack: Specialty) -> Profile:
        kept = tuple(known for known in self.custom if known.id != pack.id)
        return replace(self, specialty=pack.id, custom=(*kept, pack) if pack.custom else self.custom)

    def without_pack(self, pack_id: str) -> Profile:
        return replace(self, custom=tuple(p for p in self.custom if p.id != pack_id),
                       specialty="general" if self.specialty == pack_id else self.specialty)


class ProfileStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Profile:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            custom = tuple(Specialty(**{**pack, "custom": True}) for pack in data.get("custom", ()))
            return Profile(
                companion="leo" if data.get("companion") == "leo" else "luna",
                address="m" if data.get("address") == "m" else "f",
                language=data["language"] if data.get("language") in ("ar", "en") else "auto",
                specialty=str(data.get("specialty", "general")), custom=custom,
                model=str(data.get("model", "")), voice_model=str(data.get("voice_model", "")),
                see_screen=bool(data.get("see_screen", True)), web=bool(data.get("web")), ready=bool(data.get("ready")))
        except FileNotFoundError:
            return Profile()
        except (OSError, ValueError, TypeError, AttributeError, ValidationError) as exc:
            log.warning("ignoring the saved choices: %s", exc)
            return Profile()

    def save(self, profile: Profile) -> None:
        data = {**asdict(profile), "custom": [pack.model_dump() for pack in profile.custom]}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fresh = self._path.with_suffix(".new")
            fresh.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(fresh, self._path)
        except OSError as exc:
            log.warning("could not save the choices: %s", exc)


def apply(profile: Profile, cfg: Config) -> Config:
    """``cfg`` with the choices of the window, where the user's own file does not say otherwise."""
    if profile.language != "auto" and cfg.ui.language == UIConfig().language:
        cfg = replace(cfg, ui=replace(cfg.ui, language=profile.language))
    if profile.model and cfg.model.name == ModelConfig().name:
        cfg = replace(cfg, model=replace(cfg.model, name=profile.model))
    if profile.voice_model and cfg.voice.model == VoiceConfig().model:
        cfg = replace(cfg, voice=replace(cfg.voice, model=profile.voice_model))
    return cfg

