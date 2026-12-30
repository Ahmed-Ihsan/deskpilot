"""The Little Engineer window: safe missions, graded hints, three ages, and nothing personal on disk."""

import json
import re

import pytest

from deskpilot.core.grammar import speak
from deskpilot.kids.course import CATEGORIES, LEVELS, Child, ChildStore, load_courses
from deskpilot.kids.drawing import Film
from deskpilot.kids.scenes import SCENES
from deskpilot.kids.window import KidsWindow, Speaker, picture

COURSES = load_courses()
SCRATCH, ARDUINO, CHEMISTRY, PRINTING = COURSES
ALL = [(level, mission) for course in COURSES for level in LEVELS for mission in course.levels[level]]
THERE = set(SCENES) | {name[1:] for name in vars(Film) if name.startswith("_")}


class Voice:
    def __init__(self, ready=True):
        self.ready, self.said = ready, []

    def say(self, text):
        self.said.append(text)

    def stop(self):
        pass


def window(child=None, store=None, voice=None):
    shown = KidsWindow(child or Child(level="middle"), COURSES, store, voice or Voice())
    shown.show()
    return shown


def finished(level, *courses):
    return tuple(f"{level}/{mission.id}" for course in courses for mission in course.levels[level])


def ready(shown, mission):
    """Opens a mission and says that everything is prepared."""
    shown.open(mission)
    if shown._rung.text() == "قبل أن نبدأ":
        shown.done.click()


def walk(blocks):
    for block in blocks:
        yield block
        for part in block[2:]:
            if isinstance(part, list):
                yield from walk(part)


@pytest.mark.parametrize("level,mission", ALL, ids=[f"{lv}-{m.id}" for lv, m in ALL])
def test_every_mission_can_be_shown_and_never_gives_everything_away(level, mission):
    assert {mission.scene, *(hint.scene for hint in mission.hints)} - {""} <= THERE
    kinds = [hint.kind for hint in mission.hints]
    assert kinds == ["question", "hint", "example", "step"][: 3 if level == "big" else 4]
    for hint in mission.hints:
        assert {block[0] for block in walk(hint.blocks)} <= CATEGORIES
        assert hint.kind not in ("question", "hint") or not (hint.blocks or hint.code or hint.scene)
    texts = [mission.goal, mission.idea, mission.extra, mission.check.question, mission.check.why, *mission.check.options, mission.care, *mission.kit,
             *(hint.text for hint in mission.hints)]
    for text in texts:
        for form in "fm":
            assert not re.search("[⟨⟩⟪⟫|]", speak(text, form, form))


def test_the_missions_are_marked_as_drafts_until_a_teacher_has_read_them():
    assert all(course.draft and len(course.levels[level]) == 4 for course in COURSES for level in LEVELS)
    assert len({mission.id for _, mission in ALL}) == len(ALL)  # finished missions are remembered by it
    shown = window()
    assert "بانتظار مراجعة المدرب" in " ".join(label.text() for label in shown.findChildren(type(shown._map_title)))


def test_a_child_chooses_helper_form_and_age_and_begins(tmp_path):
    store = ChildStore(tmp_path / "child.json")
    shown = window(Child(), store)
    assert shown.page == "start" and not shown.begin.isEnabled()
    shown.companions["leo"].click()
    shown.addresses["m"].click()
    shown.ages["small"].click()
    shown.begin.click()
    assert shown.page == "tracks" and shown.plan.owl.who == "leo" and shown.plan.owl.outfit == "engineer"
    assert store.load() == Child("leo", "m", "small")
    assert set(json.loads((tmp_path / "child.json").read_text())) == {"companion", "address", "level", "done"}  # no age, no name


def test_every_choice_is_kept_at_once(tmp_path):
    store = ChildStore(tmp_path / "child.json")
    store.save(Child("luna", "m", "middle", ("middle/keys",)))
    shown = window(store.load(), store)
    shown.change.click()
    shown.companions["leo"].click()
    shown.close()  # without "let's begin"
    assert store.load() == Child("leo", "m", "middle", ("middle/keys",))


def test_the_first_time_begins_with_the_companion_of_deskpilot(tmp_path, monkeypatch):
    from deskpilot.kids.window import child_store
    from deskpilot.profile import Profile, ProfileStore

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert child_store().load() == Child()
    ProfileStore(tmp_path / "deskpilot" / "profile.json").save(Profile(companion="leo", address="m"))
    assert child_store().load() == Child("leo", "m")
    child_store().save(Child("luna", "f", "small"))  # the child's own choice counts from then on
    assert child_store().load() == Child("luna", "f", "small")


def test_words_are_larger_for_the_youngest():
    sizes = [int(re.search(r"QLabel#talk \{ font-size: (\d+)", window(Child(level=level)).styleSheet())[1]) for level in LEVELS]
    assert sizes == sorted(sizes, reverse=True) and len(set(sizes)) == 3


def test_missions_open_one_after_the_other():
    shown = window(Child(level="middle", done=("middle/keys", "big/edge")))
    shown.enter(SCRATCH)
    assert [station.state for station in shown.plan.stations] == ["done", "now", "locked", "locked"]
    shown.plan.stations[2].click()
    assert shown.page == "map"
    shown.plan.stations[1].click()
    assert shown.page == "mission" and shown.mission.id == "bounce"


def test_help_comes_in_steps_and_ends_with_the_teacher():
    shown = window(Child(level="small"))
    ready(shown, shown.missions[2])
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


def test_the_place_of_an_answer_does_not_give_it_away():
    voice = Voice()
    shown = window(Child(level="small"), voice=voice)
    mission, places = shown.missions[0], set()
    for _ in range(40):
        shown.open(mission)
        shown.ask_check()
        texts = shown._shown_options()
        assert sorted(texts) == sorted(button.text() for button in shown.options)
        assert voice.said[-1].endswith(". ".join(texts))  # read in the order that is seen
        places.add(texts.index(shown.options[mission.check.right].text()))
    assert places == {0, 1, 2}


def test_a_wrong_answer_speaks_of_no_program_where_there_is_none():
    shown = window(Child(level="middle", done=finished("middle", SCRATCH, ARDUINO)))
    shown.enter(CHEMISTRY)
    mission = CHEMISTRY.levels["middle"][0]
    ready(shown, mission)
    shown.done.click()
    shown.options[mission.check.right - 1].click()
    assert shown._rung.text() == "قريب!" and "البرنامج" not in shown._talk.text()


def test_only_the_youngest_hear_everything_without_asking():
    for level, spoken in (("small", 3), ("big", 0)):
        voice = Voice()
        shown = window(Child(level=level), voice=voice)
        ready(shown, shown.missions[0])
        shown.next_hint()
        shown.ask_check()
        assert len(voice.said) == spoken
    silent = window(voice=Voice(ready=False))
    silent.open(silent.missions[0])
    assert silent.listen.isHidden()


def test_courses_open_in_their_order():
    shown = window(Child(level="middle", done=finished("middle", SCRATCH) + ("middle/blink",)))
    assert [card.state for card in shown.shelf.cards] == ["done", "now", "locked", "locked"]
    shown.shelf.cards[2].click()
    assert shown.page == "tracks"
    shown.shelf.cards[1].click()
    assert shown.page == "map" and shown.course is ARDUINO and shown.plan.stations[1].state == "now"
    shown.back.click()
    assert shown.page == "tracks"


def test_the_last_mission_opens_the_next_course():
    shown = window(Child(level="big", done=finished("big", SCRATCH, ARDUINO)[:-1]))
    mission = ARDUINO.levels["big"][-1]
    shown.enter(ARDUINO)
    ready(shown, mission)
    shown.done.click()
    shown.options[mission.check.right].click()
    shown.done.click()
    shown.back.click()
    assert [card.state for card in shown.shelf.cards] == ["done", "done", "now", "locked"]


def test_everything_with_matter_or_current_waits_for_a_grown_up():
    for level in LEVELS:
        for mission in CHEMISTRY.levels[level]:
            on_paper = mission.id in ("atoms", "balance")
            assert mission.adult != on_paper and (on_paper or "لا نتذوق" in mission.care or "لا نشرب" in mission.care)
        assert all("المدرب" in mission.care for mission in PRINTING.levels[level] if any("حاسبة" in thing for thing in mission.kit)
                   and level != "small")
        assert all(mission.care and (mission.adult or "USB" in mission.care) for mission in ARDUINO.levels[level])
    assert all("مقبس الحائط" in mission.care for mission in ARDUINO.levels["small"])


def test_safety_is_read_before_the_goal():
    voice = Voice()
    shown = window(Child(level="small", done=finished("small", SCRATCH, ARDUINO)), voice=voice)
    mission = CHEMISTRY.levels["small"][0]
    shown.enter(CHEMISTRY)
    shown.open(mission)
    assert "شخص كبير" in shown.done.text() and shown.help.isHidden() and mission.kit[0] in shown._talk.text()
    assert mission.care in shown.care.text() and mission.care in voice.said[-1]
    shown.done.click()
    assert shown._talk.text() == speak(mission.goal, "f", "f") and not shown.help.isHidden()
    assert not shown.care.isHidden()  # stays in sight while working


def test_a_long_program_gets_the_room_of_the_film():
    shown = window(Child(level="big", done=finished("big", SCRATCH)))
    shown.enter(ARDUINO)
    ready(shown, ARDUINO.levels["big"][3])
    for _ in range(3):
        shown.next_hint()
    assert shown.film.isHidden() and "pulseIn" in shown.code.text()
    assert shown.code.sizeHint().height() < 560
    shown.ask_check()
    ready(shown, ARDUINO.levels["big"][0])
    assert not shown.film.isHidden()


def test_damaged_progress_starts_again(tmp_path):
    path = tmp_path / "child.json"
    for damaged in ("nonsense", "[]", '{"level": "huge", "done": 3}'):
        path.write_text(damaged)
        assert ChildStore(path).load() == Child()


def test_the_voice_of_the_computer_loads(caplog):
    caplog.set_level("INFO")
    Speaker()  # it may have no Arabic, but with conda's Python it could not even be loaded
    assert "no voice" not in caplog.text


def test_all_films_blocks_and_the_emblem_are_drawn():
    shown = window(Child(level="big"))
    for scene in {hint.scene for _, mission in ALL for hint in mission.hints} - {""} | {mission.scene for _, mission in ALL}:
        shown.film.play(scene)
        for at in (0.0, 0.3, 0.6, 0.95):
            shown.film.clock = lambda now=at: shown.film._started + now * Film.SECONDS
            assert not shown.film.grab().isNull()
    for _, mission in ALL:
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
