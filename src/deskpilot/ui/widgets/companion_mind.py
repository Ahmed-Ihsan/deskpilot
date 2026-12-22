"""What the companion does and when: moods, small idle acts, and the pose at each moment.

No Qt here. The mind is advanced with ``tick`` and read through ``pose``; the drawing lives in
``companion.py``. Every value moves smoothly towards its target, so moods blend into each other.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, fields, replace
from enum import Enum


class Mood(Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    TALKING = "talking"
    WAITING = "waiting"  # for the user's approval
    WORKING = "working"
    ASLEEP = "asleep"


class Act(Enum):
    """Short things it does on its own, or in answer to something."""

    LOOK_AROUND = "look around"
    WAVE = "wave"
    STRETCH = "stretch"
    HOP = "hop"
    TILT = "tilt"
    PREEN = "preen"  # tucks its beak into a wing
    HAPPY = "happy"
    SAD = "sad"
    SHY = "shy"  # looks away and blushes
    LOVE = "love"
    PROUD = "proud"


IDLE_ACTS = (Act.LOOK_AROUND, Act.WAVE, Act.STRETCH, Act.HOP, Act.TILT, Act.PREEN)
_DURATION = {Act.LOOK_AROUND: 2.6, Act.WAVE: 1.9, Act.STRETCH: 1.8, Act.HOP: 1.0, Act.TILT: 1.7, Act.PREEN: 2.2,
             Act.HAPPY: 1.6, Act.SAD: 2.4, Act.SHY: 2.4, Act.LOVE: 2.6, Act.PROUD: 2.0}
#: Seconds between idle acts, between blinks, and until it falls asleep.
ACT_EVERY = (5.0, 10.0)
BLINK_EVERY = (2.2, 5.5)
SLEEP_AFTER = 75.0
_BLINK = 0.16


@dataclass(frozen=True)
class Pose:
    """Positions are in the drawing's 100x100 space; the rest runs from 0 to 1 or -1 to 1."""

    lift: float = 0.0  # above the perch
    lean: float = 0.0  # degrees, positive towards the right
    stretch: float = 0.0  # taller and thinner; negative is flatter
    look_x: float = 0.0
    look_y: float = 0.0
    eyes: float = 1.0  # openness; above 1 is wide open
    smile: float = 0.0  # eyes turn into arcs
    frown: float = 0.0
    beak: float = 0.0
    left_wing: float = 0.0  # 0 folded, 1 fully raised
    right_wing: float = 0.0
    sleep: float = 0.0
    hearing: float = 0.0  # sound waves next to the head
    scarf: float = 0.35  # how much it flutters
    blush: float = 0.0
    heart: float = 0.0  # little hearts rising


#: How fast each value follows its target, per second. The rest use the default.
_SPEED = {"beak": 28.0, "eyes": 26.0, "hearing": 16.0, "left_wing": 14.0, "right_wing": 14.0, "lift": 18.0}
_DEFAULT_SPEED = 9.0


class CompanionMind:
    def __init__(self, seed: int | None = None) -> None:
        self._random = random.Random(seed)
        self.time = 0.0
        self.mood = Mood.IDLE
        self.act: Act | None = None
        self.pose = Pose()
        self._act_started = 0.0
        self._last_act: Act | None = None
        self._quiet_since = 0.0
        self._next_act = self._random.uniform(*ACT_EVERY)
        self._next_blink = self._random.uniform(*BLINK_EVERY)
        self._voice = 0.0
        self._syllable = 0.0
        self._gaze: tuple[float, float] | None = None

    # ------------------------------------------------------------ what happens around it

    def set_mood(self, mood: Mood) -> None:
        if mood is self.mood:
            return
        self.mood = mood
        self.act = None
        self.notice()

    def notice(self) -> None:
        """The user did something: wake up and start waiting anew."""
        self._quiet_since = self.time
        if self.mood is Mood.ASLEEP:
            self.mood = Mood.IDLE
            self.play(Act.STRETCH)
        self._next_act = self.time + self._random.uniform(*ACT_EVERY)

    def play(self, act: Act) -> None:
        self.act, self._act_started = act, self.time
        self._last_act = act

    def hear(self, level: float) -> None:
        """Loudness of the user's voice, 0 to 1."""
        self._voice = max(0.0, min(1.0, level))

    def say(self) -> None:
        """A piece of the answer arrived: one beat of the beak."""
        self._syllable = 1.0

    def look_at(self, x: float, y: float) -> None:
        self._gaze = (max(-1.0, min(1.0, x)), max(-1.0, min(1.0, y)))

    def look_away(self) -> None:
        self._gaze = None

    # ------------------------------------------------------------ time

    def tick(self, seconds: float) -> Pose:
        seconds = min(seconds, 0.2)  # after a pause, go on instead of jumping
        self.time += seconds
        self._decide()
        target = self._target()
        moved = {}
        for field in fields(Pose):
            now, wanted = getattr(self.pose, field.name), getattr(target, field.name)
            step = 1.0 - math.exp(-_SPEED.get(field.name, _DEFAULT_SPEED) * seconds)
            moved[field.name] = now + (wanted - now) * step
        self.pose = Pose(**moved)
        self._syllable = max(0.0, self._syllable - seconds * 5.0)
        return self.pose

    def _decide(self) -> None:
        if self.act is not None and self.time - self._act_started >= _DURATION[self.act]:
            self.act = None
            self._next_act = self.time + self._random.uniform(*ACT_EVERY)
        if self.time >= self._next_blink + _BLINK:
            self._next_blink = self.time + self._random.uniform(*BLINK_EVERY)
        if self.mood is not Mood.IDLE or self.act is not None:
            return
        if self.time - self._quiet_since >= SLEEP_AFTER:
            self.mood = Mood.ASLEEP
        elif self.time >= self._next_act:
            self.play(self._random.choice([act for act in IDLE_ACTS if act is not self._last_act]))

    def _target(self) -> Pose:
        pose = getattr(self, f"_when_{self.mood.value}")()
        if self.act is not None:
            pose = self._during(self.act, (self.time - self._act_started) / _DURATION[self.act], pose)
        if self._gaze is not None and self.mood is not Mood.ASLEEP:
            pose = replace(pose, look_x=self._gaze[0], look_y=self._gaze[1], lean=pose.lean + self._gaze[0] * 5)
        if self.time >= self._next_blink and pose.smile < 0.5 and self.mood is not Mood.ASLEEP:
            pose = replace(pose, eyes=0.0)
        return pose

    def _wave(self, per_second: float, phase: float = 0.0) -> float:
        return math.sin(self.time * per_second * math.tau + phase)

    # -- moods

    def _when_idle(self) -> Pose:
        return Pose(lift=0.4 + 0.4 * self._wave(0.32), stretch=0.05 * self._wave(0.32), lean=1.2 * self._wave(0.14))

    def _when_listening(self) -> Pose:
        voice = self._voice
        return Pose(lean=8 + 5 * voice * self._wave(1.7), eyes=1.15, look_y=-0.15, right_wing=0.75 + 0.15 * voice,
                    hearing=0.25 + 0.75 * voice, lift=3 * voice, stretch=0.06 + 0.10 * voice, scarf=0.4 + 0.6 * voice)

    def _when_thinking(self) -> Pose:
        # Reads: along the line slowly, back quickly.
        along = (self.time * 0.9) % 1.0
        across = -0.8 + 1.6 * min(1.0, along / 0.8) if along < 0.8 else 0.8 - 1.6 * (along - 0.8) / 0.2
        return Pose(look_x=across, look_y=0.45, lean=-5, left_wing=0.38, eyes=0.9, scarf=0.5,
                    stretch=0.03 * self._wave(0.8))

    def _when_talking(self) -> Pose:
        beat = self._syllable
        return Pose(beak=0.15 + 0.85 * beat, lift=1.6 * beat, lean=4 * self._wave(0.55),
                    look_x=0.25 * self._wave(0.23), right_wing=0.18 + 0.14 * self._wave(0.8), scarf=0.55)

    def _when_waiting(self) -> Pose:
        # Looks down at the card, then up at the user, and lifts a wing.
        at_card = (self.time % 3.2) < 1.9
        return Pose(look_y=0.8 if at_card else -0.2, lean=9 if at_card else -4, eyes=1.1,
                    right_wing=0.15 if at_card else 0.7 + 0.1 * self._wave(2.2), scarf=0.5)

    def _when_working(self) -> Pose:
        return Pose(lift=1.5 + 1.5 * abs(self._wave(1.3)), look_y=0.3, eyes=0.8, scarf=1.0,
                    left_wing=0.25 + 0.2 * self._wave(2.6), right_wing=0.25 - 0.2 * self._wave(2.6))

    def _when_asleep(self) -> Pose:
        breath = self._wave(0.2)
        return Pose(eyes=0.0, sleep=1.0, lean=7 + breath, stretch=-0.10 + 0.05 * breath, look_y=0.4, scarf=0.12)

    # -- acts, over a mood; ``t`` runs from 0 to 1

    def _during(self, act: Act, t: float, pose: Pose) -> Pose:
        swell = math.sin(math.pi * min(1.0, max(0.0, t)))
        match act:
            case Act.LOOK_AROUND:
                side = -1.0 if t < 0.45 else (1.0 if t < 0.88 else 0.0)
                return replace(pose, look_x=side, look_y=-0.25, lean=side * 7)
            case Act.WAVE:
                return replace(pose, right_wing=(0.72 + 0.26 * self._wave(3.2)) * min(1.0, swell * 2.5), lean=-6 * swell,
                               smile=1.0 if swell > 0.35 else 0.0)
            case Act.STRETCH:
                return replace(pose, stretch=0.22 * swell, left_wing=swell, right_wing=swell, eyes=1.0 - swell,
                               beak=0.8 * swell)
            case Act.HOP:
                hop = abs(math.sin(math.tau * t))
                return replace(pose, lift=13 * hop, stretch=0.14 * hop - 0.05, left_wing=hop, right_wing=hop, scarf=1.0)
            case Act.TILT:
                return replace(pose, lean=17 * swell, eyes=1.12, look_x=0.3 * swell)
            case Act.PREEN:
                return replace(pose, look_x=-0.9 * swell, look_y=0.8 * swell, lean=-15 * swell, left_wing=0.35 * swell,
                               eyes=1.0 - 0.8 * swell, beak=0.35 * abs(self._wave(3.5)) * swell)
            case Act.HAPPY:
                hop = abs(math.sin(2 * math.tau * t)) * (1 - t)
                return replace(pose, smile=1.0, lift=8 * hop, left_wing=0.6 * hop, right_wing=0.6 * hop, scarf=0.9, beak=0.2)
            case Act.SHY:
                return replace(pose, blush=1.4 * swell, look_x=-1.0 * swell, look_y=0.75 * swell, lean=-11 * swell,
                               left_wing=0.0, right_wing=0.0, stretch=-0.12 * swell, eyes=1.0 - 0.12 * swell,
                               beak=0.0, scarf=0.15)
            case Act.LOVE:
                return replace(pose, heart=swell, smile=1.0 if swell > 0.3 else 0.0, blush=0.8 * swell,
                               lean=6 * self._wave(0.8) * swell, left_wing=0.3 * swell, right_wing=0.3 * swell)
            case Act.PROUD:
                return replace(pose, stretch=0.12 * swell, look_y=-0.4 * swell, left_wing=0.28 * swell,
                               right_wing=0.28 * swell, smile=1.0 if swell > 0.5 else 0.0, scarf=1.0)
            case Act.SAD:
                return replace(pose, frown=swell, look_y=0.6 * swell, stretch=-0.12 * swell, lean=-4 * swell, eyes=0.75)
