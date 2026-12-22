"""The falcon chick: what it does by itself, and how it follows what happens in the window."""

from dataclasses import fields

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_popup import FakeRecorder, drag

from deskpilot.events import (
    AgentState,
    AnswerChunk,
    AnswerDone,
    ErrorEvent,
    EventBus,
    StateChanged,
)
from deskpilot.ui.popup import Popup
from deskpilot.ui.widgets.companion_mind import (
    ACT_EVERY,
    IDLE_ACTS,
    SLEEP_AFTER,
    Act,
    CompanionMind,
    Mood,
)

FRAME = 1 / 30


def run(mind, seconds, each=None):
    poses = []
    for _ in range(round(seconds / FRAME)):
        if each:
            each(mind)
        poses.append(mind.tick(FRAME))
    return poses


# ---------------------------------------------------------------- by itself

def test_it_does_small_different_things_every_few_seconds_while_idle():
    mind, seen, now = CompanionMind(seed=1), [], None
    for _ in range(round(70 / FRAME)):
        mind.tick(FRAME)
        if mind.act is not now and mind.act is not None:
            seen.append((mind.time, mind.act))
        now = mind.act
    assert len(seen) >= 5
    assert all(act in IDLE_ACTS for _, act in seen)
    assert all(a[1] is not b[1] for a, b in zip(seen, seen[1:], strict=False))  # never twice in a row
    assert all(b[0] - a[0] < ACT_EVERY[1] + 4 for a, b in zip(seen, seen[1:], strict=False))


def test_it_blinks_falls_asleep_and_wakes_up():
    mind = CompanionMind(seed=2)
    assert min(p.eyes for p in run(mind, 12)) < 0.3
    run(mind, SLEEP_AFTER)
    assert mind.mood is Mood.ASLEEP and mind.pose.sleep > 0.9 and mind.pose.eyes < 0.1
    mind.notice()
    assert mind.mood is Mood.IDLE and mind.act is Act.STRETCH
    run(mind, 3)
    assert mind.pose.sleep < 0.1


def test_it_does_not_fall_asleep_or_play_while_working():
    mind = CompanionMind(seed=3)
    mind.set_mood(Mood.THINKING)
    run(mind, SLEEP_AFTER + 20)
    assert mind.mood is Mood.THINKING and mind.act is None


# ---------------------------------------------------------------- reactions

def test_it_moves_with_the_loudness_of_the_voice():
    def after(level):
        mind = CompanionMind(seed=4)
        mind.set_mood(Mood.LISTENING)
        return run(mind, 1.0, lambda m: m.hear(level))[-1]

    quiet, loud = after(0.0), after(1.0)
    assert loud.hearing > quiet.hearing + 0.5 and loud.lift > quiet.lift + 2
    assert quiet.right_wing > 0.6  # a wing at its ear, even before a word is said


def test_the_beak_follows_the_words():
    mind = CompanionMind(seed=5)
    mind.set_mood(Mood.TALKING)
    run(mind, 1.0)
    closed = mind.pose.beak
    mind.say()
    assert max(p.beak for p in run(mind, 0.2)) > closed + 0.3
    run(mind, 1.0)
    assert mind.pose.beak == pytest.approx(closed, abs=0.05)


@pytest.mark.parametrize("mood", Mood)
def test_every_pose_can_be_drawn_and_changes_are_smooth(mood):
    limits = {"lift": (-1, 20), "lean": (-25, 25), "stretch": (-0.3, 0.35)}
    mind = CompanionMind(seed=6)
    before = mind.pose
    for act in (None, *Act):
        mind.mood, mind.act = mood, None
        if act:
            mind.play(act)
        for pose in run(mind, 1.5, lambda m: m.hear(1.0)):
            for field in fields(pose):
                low, high = limits.get(field.name, (-1.05, 1.45))
                assert low <= getattr(pose, field.name) <= high, (mood, act, field.name)
            assert abs(pose.lean - before.lean) < 14  # degrees in one frame
            before = pose


# ---------------------------------------------------------------- in the window

@pytest.fixture
def window():
    recorder = FakeRecorder()
    recorder.level = 0.0
    bus = EventBus()
    popup = Popup(bus, [].append, recorder, companion=True)
    popup.show()
    popup.recorder, popup.bus = recorder, bus
    yield popup
    popup.close()
    popup.deleteLater()


def publish(popup, *events):
    for event in events:
        popup.bus.publish(event)
    QApplication.processEvents()


def test_it_follows_the_state_and_the_scarf_has_its_colour(window):
    from deskpilot.ui.theme import AMBER, CYAN

    mind = window.companion.mind
    for state, mood in ((AgentState.THINKING, Mood.THINKING), (AgentState.ANSWERING, Mood.TALKING),
                        (AgentState.AWAITING_APPROVAL, Mood.WAITING), (AgentState.ACTING, Mood.WORKING)):
        publish(window, StateChanged(state))
        assert mind.mood is mood
        if state is AgentState.AWAITING_APPROVAL:
            assert window.companion._scarf.name() == AMBER
    publish(window, StateChanged(AgentState.IDLE))
    assert window.companion._scarf.name() == CYAN


def test_it_hears_the_microphone_while_the_button_is_held(window):
    window.recorder.level = 0.9
    QTest.mousePress(window.mic_button, Qt.MouseButton.LeftButton)
    assert window.companion.mind.mood is Mood.LISTENING and window.status_label.text() == "Listening"
    QTest.qWait(120)
    assert window.companion.mind._voice == 0.9
    QTest.mouseRelease(window.mic_button, Qt.MouseButton.LeftButton)
    assert window.companion.mind.mood is Mood.IDLE and not window._level_timer.isActive()


def test_it_is_happy_after_an_answer_and_sad_after_an_error(window):
    publish(window, StateChanged(AgentState.ANSWERING), AnswerChunk("yes"), AnswerDone("yes"))
    assert window.companion.mind.act is None  # still talking
    publish(window, StateChanged(AgentState.IDLE))
    assert window.companion.mind.act is Act.HAPPY
    publish(window, StateChanged(AgentState.THINKING), ErrorEvent("other", "x"), StateChanged(AgentState.IDLE))
    assert window.companion.mind.act is Act.SAD


def test_a_click_greets_it_and_a_drag_moves_the_window(window):
    QTest.mouseClick(window.companion, Qt.MouseButton.LeftButton)
    assert window.companion.mind.act is Act.HAPPY
    window.companion.mind.act = None
    before = window.pos()
    window.header, header = window.companion, window.header
    drag(window, 30, 50)
    window.header = header
    assert window.pos() == before + QPoint(30, 50) and window.companion.mind.act is None


def test_it_stands_on_the_line_and_only_covers_what_it_must(window):
    bird, card = window.companion.geometry(), window._card.geometry()
    assert bird.y() + window.companion.PERCH == pytest.approx(card.y() + window.activity.y(), abs=2)
    covered = window.capture_exclusion()
    assert len(covered) == 2 and covered[1].w == bird.width() and covered[1].y + covered[1].h == covered[0].y
    assert covered[0].y == window.y() + card.y()


def test_it_rests_while_the_window_is_hidden_and_can_be_turned_off(window):
    assert window.companion._timer.isActive()
    window.toggle()
    assert not window.companion._timer.isActive()
    plain = Popup(EventBus(), [].append, None)
    assert plain.companion is None and plain._card.y() == 0
    plain.close()


def test_microphone_level_spreads_speech_over_the_range():
    import numpy as np

    from deskpilot.audio.capture import _loudness

    levels = [_loudness(np.full(160, value, dtype=np.int16)) for value in (0, 100, 1500, 8000)]
    assert levels[0] == 0 and levels == sorted(levels)
    assert levels[1] < 0.3 < levels[2] < 0.9 < levels[3]
