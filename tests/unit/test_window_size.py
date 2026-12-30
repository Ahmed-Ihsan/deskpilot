from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpilot.core.schemas import Action, Step
from deskpilot.events import ActionProposed, AnswerChunk, AnswerDone, Decision, EventBus, TaskFinished
from deskpilot.ui.place import WindowPlace, stretched
from deskpilot.ui.popup import Popup
from deskpilot.ui.widgets.conversation import USER_COLOR

_app = QApplication.instance() or QApplication([])
L, R, B = Qt.Edge.LeftEdge, Qt.Edge.RightEdge, Qt.Edge.BottomEdge
AREA = QRect(0, 0, 1000, 800)
SMALLEST = QSize(520, 340)
LONG = "line\n\n" * 60


@pytest.fixture
def make(tmp_path):
    made = []

    def build(**options) -> Popup:
        popup = Popup(EventBus(), [].append, None, place=WindowPlace(tmp_path / "window.json"), **options)
        made.append(popup)
        popup.show()
        QApplication.processEvents()
        return popup

    yield build
    for popup in made:
        popup.close()


def press(popup, edges):
    handle = popup.handles[edges]
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    return handle, handle.mapToGlobal(QPoint(2, 2))


def pull(popup, edges, dx, dy):
    handle, start = press(popup, edges)
    QTest.mouseMove(handle, handle.mapFromGlobal(start + QPoint(dx, dy)))
    QApplication.processEvents()
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    QApplication.processEvents()


def propose(popup):
    step = Step(thought="t", action=Action(type="click", x=1, y=1))
    popup._on_event(ActionProposed(step, Decision.CONFIRM, "why", preview_png=None))


@pytest.mark.parametrize(("edges", "delta", "wanted"), [
    (R, (50, 90), QRect(100, 40, 650, 400)),
    (L, (-50, 90), QRect(50, 40, 650, 400)),
    (B, (50, 90), QRect(100, 40, 600, 490)),
    (B | R, (50, 90), QRect(100, 40, 650, 490)),
    (B | L, (-50, 90), QRect(50, 40, 650, 490)),
    (L, (400, 0), QRect(180, 40, 520, 400)),  # the right edge stays where it is
    (B | R, (-400, -400), QRect(100, 40, 520, 340)),
    (B | R, (5000, 5000), QRect(100, 40, 900, 760)),
    (L, (-5000, 0), QRect(0, 40, 700, 400)),
])
def test_an_edge_moves_alone_and_within_limits(edges, delta, wanted):
    assert stretched(QRect(100, 40, 600, 400), edges, QPoint(*delta), SMALLEST, AREA) == wanted


@pytest.mark.parametrize("companion", [False, True])
def test_a_dragged_size_is_kept(make, companion):
    popup = make(companion=companion)
    before = popup.geometry()
    pull(popup, B | R, 100, 120)
    after = popup.geometry()
    assert after == before.adjusted(0, 0, 100, 120)
    popup.toggle()
    popup.toggle()
    assert popup.geometry() == after
    assert make(companion=companion).geometry() == after


def test_the_left_edge_does_not_move_the_right_one(make):
    popup = make()
    right = popup.geometry().right()
    pull(popup, L, -60, 0)
    assert popup.geometry().right() == right and popup.width() == 580


def test_a_long_answer_scrolls_in_a_chosen_size(make):
    popup = make()
    pull(popup, B | R, 40, 20)
    size = popup.size()
    popup._on_event(AnswerChunk(LONG))
    popup._on_event(AnswerDone(LONG))
    assert popup.size() == size
    assert popup.conversation.verticalScrollBar().maximum() > 0


def test_a_window_that_grew_with_an_answer_can_be_made_smaller(make):
    popup = make()
    popup._on_event(AnswerDone(LONG))
    grown = popup.height()
    pull(popup, B, 0, -100)
    assert popup.height() == grown - 100
    assert popup.composer.geometry().bottom() < popup._card.height()


def test_a_click_on_an_edge_chooses_nothing(make):
    popup = make()
    pull(popup, B, 0, 0)
    assert popup._place.size is None
    popup._on_event(AnswerDone(LONG))
    assert popup.height() > 340


def test_a_card_makes_room_for_a_while(make):
    popup = make()
    pull(popup, R, 40, 0)
    size = popup.size()
    propose(popup)
    assert popup.height() > size.height()
    pull(popup, R, 30, 0)  # only the width is chosen again
    popup._on_event(TaskFinished("done", ""))
    assert popup.size() == size + QSize(30, 0)


def test_events_wait_while_an_edge_is_held(make):
    popup = make()
    handle, start = press(popup, B | R)
    QTest.mouseMove(handle, handle.mapFromGlobal(start + QPoint(70, 30)))
    held = popup.geometry()
    popup._on_event(AnswerDone(LONG))
    assert popup.geometry() == held
    popup.hide_for_action()  # the release never arrives
    popup.restore_after_action()
    assert popup.geometry() == held
    popup._on_event(AnswerDone("more"))
    assert popup.geometry() == held


def test_original_size_grows_with_answers_again(make):
    popup = make()
    pull(popup, B | R, 100, 100)
    popup.size_action.trigger()
    assert popup.size() == QSize(520, 340)
    popup._on_event(AnswerDone(LONG))
    assert popup.height() > 340
    assert make().size() == QSize(520, 340)


def test_a_double_click_on_the_header_keeps_the_size(make):
    popup = make()
    pull(popup, B | L, -100, 50)
    size = popup.size()
    QTest.mouseDClick(popup.header, Qt.MouseButton.LeftButton)
    assert popup.size() == size
    assert make().size() == size


def test_a_size_too_big_for_the_screen_is_only_shown_smaller(make, tmp_path):
    (tmp_path / "window.json").write_text('{"width": 9000, "height": 9000}')
    popup = make()
    area = popup.screen().availableGeometry()
    assert area.contains(popup.geometry())
    assert popup._place.size == QSize(9000, 9000)


def test_old_and_broken_files(tmp_path):
    path = tmp_path / "window.json"
    for text, position, size in [
        ('{"x": 5, "y": 6}', QPoint(5, 6), None),
        ('{"x": 5, "y": 6, "width": "?", "height": 1}', QPoint(5, 6), None),
        ('{"x": "?", "width": 600, "height": 500}', None, QSize(600, 500)),
        ('[]', None, None),
    ]:
        path.write_text(text)
        place = WindowPlace(path)
        assert (place.position, place.size) == (position, size)


def test_position_and_size_are_kept_apart(tmp_path):
    path = tmp_path / "window.json"
    place = WindowPlace(path)
    place.save(QPoint(1, 2))
    place.save_size(QSize(600, 500))
    place.save(None)
    assert json.loads(path.read_text()) == {"width": 600, "height": 500}
    place.save_size(None)
    assert not path.exists()


def test_a_question_follows_the_width(make):
    popup = make()
    popup.conversation.add_line("سؤال طويل " * 30, USER_COLOR)
    block = popup.conversation.document().lastBlock()
    before = block.blockFormat().leftMargin()
    pull(popup, R, 250, 0)
    assert block.blockFormat().leftMargin() > before
    assert block.blockFormat().leftMargin() == round(popup.conversation.viewport().width() * 0.14)


@pytest.mark.parametrize("low", [False, True])
def test_the_height_of_a_card_is_not_taken_for_a_choice(make, low):
    popup = make()
    if low:
        area = popup.screen().availableGeometry()
        popup._place.save(QPoint(area.x() + 20, area.y() + area.height() - popup.height()))
        popup._move_to_place()
    before = popup.geometry()
    propose(popup)
    assert popup.height() > before.height()
    pull(popup, R, 40, 0)
    popup._on_event(TaskFinished("done", ""))
    assert popup.geometry() == before.adjusted(0, 0, 40, 0)


def test_on_wayland_a_click_on_an_edge_ends_by_itself(make, monkeypatch):
    popup = make()
    monkeypatch.setattr("deskpilot.ui.popup.QGuiApplication.platformName", lambda: "wayland")
    popup._start_stretching()
    assert popup._settled.isActive()
    popup._settled.timeout.emit()
    assert popup._stretch_from is None and popup._place.size is None
