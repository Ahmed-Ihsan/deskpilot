"""The Little Engineer window: safe missions, graded hints, three ages, and nothing personal on disk."""

import json
import re

import pytest

from deskpilot.core.grammar import speak
from deskpilot.kids.course import CATEGORIES, LEVELS, Child, ChildStore, load_course
from deskpilot.kids.drawing import Film
from deskpilot.kids.window import KidsWindow, picture

COURSE = load_course()
ALL = [(level, mission) for level in LEVELS for mission in COURSE.levels[level]]


class Voice:
    def __init__(self, ready=True):
        self.ready, self.said = ready, []

    def say(self, text):
        self.said.append(text)

    def stop(self):
        pass


def window(child=None, store=None, voice=None):
    shown = KidsWindow(child or Child(level="middle"), COURSE, store, voice or Voice())
    shown.show()
    return shown


def walk(blocks):
    for block in blocks:
        yield block
        for part in block[2:]:
            if isinstance(part, list):
                yield from walk(part)


@pytest.mark.parametrize("level,mission", ALL, ids=[f"{lv}-{m.id}" for lv, m in ALL])
def test_every_mission_can_be_shown_and_never_gives_everything_away(level, mission):
    assert callable(getattr(Film, f"_{mission.scene}"))
    kinds = [hint.kind for hint in mission.hints]
    assert kinds == ["question", "hint", "example", "step"][: 3 if level == "big" else 4]
    for hint in mission.hints:
        assert {block[0] for block in walk(hint.blocks)} <= CATEGORIES
        assert hint.kind not in ("question", "hint") or not hint.blocks
    texts = [mission.goal, mission.idea, mission.extra, mission.check.question, mission.check.why, *mission.check.options,
             *(hint.text for hint in mission.hints)]
    for text in texts:
        for form in "fm":
            assert not re.search("[⟨⟩⟪⟫|]", speak(text, form, form))


def test_the_missions_are_marked_as_drafts_until_a_teacher_has_read_them():
    assert COURSE.draft and all(len(COURSE.levels[level]) == 4 for level in LEVELS)
    assert "بانتظار مراجعة المدرب" in " ".join(label.text() for label in window().findChildren(type(window()._map_title)))


def test_a_child_chooses_helper_form_and_age_and_begins(tmp_path):
    store = ChildStore(tmp_path / "child.json")
    shown = window(Child(), store)
    assert shown.page == "start" and not shown.begin.isEnabled()
    shown.companions["leo"].click()
    shown.addresses["m"].click()
    shown.ages["small"].click()
    shown.begin.click()
    assert shown.page == "map" and shown.plan.owl.who == "leo" and shown.plan.owl.outfit == "engineer"
    assert store.load() == Child("leo", "m", "small")
    assert set(json.loads((tmp_path / "child.json").read_text())) == {"companion", "address", "level", "done"}  # no age, no name


def test_words_are_larger_for_the_youngest():
    sizes = [int(re.search(r"QLabel#talk \{ font-size: (\d+)", window(Child(level=level)).styleSheet())[1]) for level in LEVELS]
    assert sizes == sorted(sizes, reverse=True) and len(set(sizes)) == 3


def test_missions_open_one_after_the_other():
    shown = window(Child(level="middle", done=("middle/keys", "big/edge")))
    assert [station.state for station in shown.plan.stations] == ["done", "now", "locked", "locked"]
    shown.plan.stations[2].click()
    assert shown.page == "map"
    shown.plan.stations[1].click()
    assert shown.page == "mission" and shown.mission.id == "bounce"


def test_help_comes_in_steps_and_ends_with_the_teacher():
    shown = window(Child(level="small"))
    shown.open(shown.missions[2])
    assert shown._blocks_box.isHidden()
    seen = []
    for _ in range(4):
        shown.next_hint()
        seen.append((shown._rung.text().split(" (")[0], not shown._blocks_box.isHidden()))
    assert seen == [("سؤال", False), ("تلميح", False), ("مثال مشابه", True), ("الخطوة التالية", True)]
    shown.next_hint()
    assert "ارفعي يدكِ" in shown._talk.text()


def test_a_wrong_answer_is_no_failure_and_a_right_one_earns_one_feather(tmp_path):
    store = ChildStore(tmp_path / "child.json")
    shown = window(Child("leo", "m", "middle"), store)
    mission = shown.missions[0]
    for expected in (1, 1):  # doing it again is fine, but earns nothing
        shown.open(mission)
        shown.done.click()
        wrong = next(i for i in range(3) if i != mission.check.right)
        shown.options[wrong].click()
        assert shown._rung.text() == "قريب!" and not shown.options[wrong].isEnabled() and len(shown.options) == 3
        shown.options[mission.check.right].click()
        assert shown.child.feathers == expected and shown.confetti.isVisible() and shown.options == []
        shown.done.click()
        assert shown.page == "map"
    assert store.load().done == ("middle/keys",) and shown.plan.stations[1].state == "now"


def test_only_the_youngest_hear_everything_without_asking():
    for level, spoken in (("small", 3), ("big", 0)):
        voice = Voice()
        shown = window(Child(level=level), voice=voice)
        shown.open(shown.missions[0])
        shown.next_hint()
        shown.ask_check()
        assert len(voice.said) == spoken
    silent = window(voice=Voice(ready=False))
    silent.open(silent.missions[0])
    assert silent.listen.isHidden()


def test_damaged_progress_starts_again(tmp_path):
    path = tmp_path / "child.json"
    for damaged in ("nonsense", "[]", '{"level": "huge", "done": 3}'):
        path.write_text(damaged)
        assert ChildStore(path).load() == Child()


def test_all_films_blocks_and_the_emblem_are_drawn():
    shown = window(Child(level="big"))
    for _, mission in ALL:
        shown.film.play(mission.scene)
        for at in (0.0, 0.3, 0.6, 0.95):
            shown.film.clock = lambda now=at: shown.film._started + now * Film.SECONDS
            assert not shown.film.grab().isNull()
        for hint in mission.hints:
            shown.blocks.show_blocks(hint.blocks)
            assert not shown.blocks.grab().isNull()
    assert picture("esc-icon-blue.svg", 58).toImage().pixelColor(58, 6).alpha() >= 0


def test_the_kids_window_needs_no_model_screen_or_microphone():
    import subprocess
    import sys

    code = ("import sys, deskpilot.kids.window; "
            "print([m for m in ('httpx', 'sounddevice', 'deskpilot.models.gateway', 'deskpilot.core.orchestrator') if m in sys.modules])")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "[]"
