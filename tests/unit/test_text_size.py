from __future__ import annotations

import json
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QBuffer, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpilot.core.schemas import Action, Step
from deskpilot.core.specialties import BUILT_IN
from deskpilot.core.system_status import AppUse, SystemStatus
from deskpilot.events import ActionProposed, AnswerChunk, AnswerDone, Decision, DocumentInfo, EventBus, LibraryChanged, SystemReading
from deskpilot.ui import theme
from deskpilot.ui.place import WindowPlace
from deskpilot.ui.popup import POPUP_WIDTH, Popup
from deskpilot.ui.widgets.conversation import USER_COLOR

_app = QApplication.instance() or QApplication([])
ANSWER = "# Title\n\nWords with `code` and **more**.\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```python\nx = 1\n```\n"
CTRL = Qt.KeyboardModifier.ControlModifier


@pytest.fixture
def make(tmp_path, monkeypatch):
    made = []

    def build(area: QRect = QRect(0, 0, 1920, 1160), **options) -> Popup:
        monkeypatch.setattr(Popup, "_area", lambda self: area)
        popup = Popup(EventBus(), [].append, None, place=WindowPlace(tmp_path / "window.json"), **options)
        made.append(popup)
        popup.conversation.clear_all()  # it says that there is no microphone
        popup.show()
        popup.activateWindow()
        QApplication.processEvents()
        return popup

    yield build
    for popup in made:
        popup.close()
    theme.use_text_size(theme.USUAL_TEXT)


def sizes(view) -> list[int]:
    found, block = [], view.document().begin()
    while block.isValid():
        pieces = block.begin()
        while not pieces.atEnd():
            found.append(pieces.fragment().charFormat().font().pixelSize())
            pieces += 1
        block = block.next()
    return found


def test_the_style_grows_but_its_thin_lines_do_not():
    usual, double = theme.stylesheet(), theme.stylesheet(200)
    assert "font-size: 13px" in usual and "font-size: 26px" in double and "border: 1px solid" in double
    for text in range(theme.MIN_TEXT, theme.MAX_TEXT + 1, theme.TEXT_STEP):
        round_button = re.search(r"QPushButton#send \{[^}]*border-radius: (\d+)px", theme.stylesheet(text))
        side = re.search(r'compact="true"\] \{[^}]*min-width: (\d+)px', theme.stylesheet(text))
        assert 2 * int(round_button[1]) <= int(side[1])  # else Qt draws it with square corners


def test_the_keys_change_the_text_and_stop_at_the_ends(make):
    popup = make()
    QTest.keyClick(popup.input, Qt.Key.Key_Plus, CTRL)
    QTest.keyClick(popup.input, Qt.Key.Key_Equal, CTRL)
    assert theme.text_size() == 120 and popup.width() == round(1.2 * POPUP_WIDTH)
    assert popup.input.font().pixelSize() == 18
    QTest.keyClick(popup.input, Qt.Key.Key_Minus, CTRL)
    assert theme.text_size() == 110
    QTest.keyClick(popup.input, Qt.Key.Key_0, CTRL)
    assert theme.text_size() == 100 and popup.width() == POPUP_WIDTH
    for _ in range(15):
        popup._larger_text()
    assert theme.text_size() == 200 and not popup.text_actions["text_larger"].isEnabled()
    for _ in range(15):
        popup._smaller_text()
    assert theme.text_size() == 80 and not popup.text_actions["text_smaller"].isEnabled()


def test_the_keys_still_work_after_another_specialty(make):
    popup = make()
    popup.set_pack(BUILT_IN[0], ())
    QTest.keyClick(popup.input, Qt.Key.Key_Plus, CTRL)
    assert theme.text_size() == 110 and "110" in popup.text_menu.title()


def test_the_chat_is_the_same_as_if_it_had_been_written_in_that_size(make):
    popup = make()
    view = popup.conversation
    view.add_line("a question", USER_COLOR)
    view.add_answer(ANSWER)
    view.add_sources("Sources", ["[A] a.pdf"])
    before, words = sizes(view), view.toPlainText()
    for _ in range(5):
        popup._larger_text()
    assert view.toPlainText() == words and max(sizes(view)) == 30
    popup._usual_text()
    assert sizes(view) == before and view.toPlainText() == words


def test_an_answer_that_is_still_arriving_goes_on(make):
    popup = make()
    popup._on_event(AnswerChunk("Hello **wor"))
    popup._larger_text()
    popup._on_event(AnswerChunk("ld** again"))
    popup._on_event(AnswerDone(""))
    popup._larger_text()
    assert popup.conversation.toPlainText().strip() == "Hello world again"


def test_the_reader_keeps_the_words_at_the_top(make):
    popup = make()
    view, bar = popup.conversation, popup.conversation.verticalScrollBar()
    view.add_answer("\n\n".join(f"Paragraph {i} " + "with many words that wrap " * (3 + i % 9) for i in range(60)))

    def top() -> int:
        return view.cursorForPosition(QPoint(view.viewport().width() // 2, 0)).position()

    bar.setValue(bar.maximum() // 2)
    before = top()
    for _ in range(10):
        popup._larger_text()
        QApplication.processEvents()
        assert abs(top() - before) < 160  # about two lines
    popup._usual_text()
    QApplication.processEvents()
    assert abs(top() - before) < 160
    bar.setValue(bar.maximum())
    popup._larger_text()
    assert bar.value() == bar.maximum()


@pytest.mark.parametrize("dragged", [False, True])
@pytest.mark.parametrize("area", [QRect(0, 0, 1920, 1160), QRect(0, 0, 1366, 736)])
def test_the_buttons_of_a_question_stay_on_the_screen(make, area, dragged):
    picture = QPixmap(320, 200)
    picture.fill(Qt.GlobalColor.red)
    data = QBuffer()
    data.open(QBuffer.OpenModeFlag.WriteOnly)
    picture.save(data, "PNG")
    popup = make(area, companion=True)
    if dragged:
        popup._place.save_size(QSize(600, 600))
    popup.conversation.add_answer("line\n\n" * 80)
    for _ in range(10):
        popup._larger_text()
    assert theme.text_size() >= 130
    step = Step(thought="I write the text", action=Action(type="type", text="hello world " * 60, x=1, y=1))
    popup._on_event(ActionProposed(step, Decision.CONFIRM, "why", preview_png=bytes(data.data())))
    QApplication.processEvents()
    button = popup.approve_button
    assert button.mapTo(popup, button.rect().bottomLeft()).y() < popup.height() <= area.height()
    assert popup.preview.preview_image.pixmap().height() >= 100


def test_an_empty_chat_keeps_its_start(make):
    popup = make()
    popup._larger_text()
    assert not popup.start.isHidden() and popup.conversation.content_height() == 0
    popup.conversation.add_line("x")
    popup.conversation.clear_all()
    popup._larger_text()
    assert not popup.start.isHidden() and popup.conversation.toPlainText() == ""


def test_the_size_is_kept_next_to_the_place(make, tmp_path):
    popup = make()
    popup._larger_text()
    popup._reset_place()
    popup._reset_size()
    assert json.loads((tmp_path / "window.json").read_text()) == {"text": 110}
    popup.close()
    assert make().input.font().pixelSize() == round(1.1 * 15)
    popup = make()
    popup._usual_text()
    assert not (tmp_path / "window.json").exists()


@pytest.mark.parametrize("saved, text", [('"big"', 100), ("true", 100), ("null", 100), ("5", 80), ("900", 200), ("150", 150)])
def test_a_strange_saved_size_does_no_harm(tmp_path, saved, text):
    path = tmp_path / "window.json"
    path.write_text(f'{{"x": 1, "y": 2, "text": {saved}}}')
    place = WindowPlace(path)
    assert place.text == text and place.position is not None


def test_a_chosen_window_size_is_not_rewritten(make):
    popup = make()
    popup._place.save_size(QSize(700, 500))
    for _ in range(10):
        popup._larger_text()
    assert popup.width() == 2 * POPUP_WIDTH and popup._place.size == QSize(700, 500)
    popup._usual_text()
    assert popup.size() == QSize(700, 500)


@pytest.mark.parametrize("companion", [False, True])
def test_the_window_stays_on_a_small_screen(make, companion):
    area = QRect(0, 0, 1024, 720)
    popup = make(area, companion=companion)
    popup.conversation.add_answer("line\n\n" * 80)
    for _ in range(10):
        popup._larger_text()
    assert 100 < theme.text_size() < 200
    assert popup.width() <= area.width() and popup.height() <= area.height()


def test_the_panels_follow(make):
    popup = make()
    popup._on_event(LibraryChanged((DocumentInfo("1", "a.pdf", 3),)))
    popup._ask_documents(True)
    documents, dials = popup.documents.height(), popup.gauges.dials["cpu"].height()
    for _ in range(10):
        popup._larger_text()
    assert popup.documents.height() > 1.8 * documents and popup.gauges.dials["cpu"].height() == 2 * dials


@pytest.mark.parametrize("text", [80, 100, 200])
def test_the_companion_stands_on_the_line_under_the_header(make, text):
    popup = make(companion=True)
    usual = popup.companion.y()
    popup._set_text_size(text)
    QApplication.processEvents()
    line = popup._card.y() + popup.activity.y()
    assert popup.companion.y() == line - popup.companion.PERCH + 1 >= usual


@pytest.mark.parametrize("text", [80, 100, 150, 200])
@pytest.mark.parametrize("kept", [False, True])
@pytest.mark.parametrize("shown", ["", "dials", "documents", "question"])
def test_the_window_is_high_enough_at_once(make, text, shown, kept):
    popup = make(companion=True)
    popup._set_text_size(text)
    if kept:  # and DeskPilot starts again
        popup.close()
        popup = make(companion=True)
    if shown == "dials":
        popup._ask_about_computer(True)
        popup._on_event(SystemReading(SystemStatus(97, "x", 8, 15 << 30, 16 << 30, cpu_heat=91.0,
                                                   apps=(AppUse("firefox", 60, 5 << 30), AppUse("ollama", 30, 4 << 30)))))
    elif shown == "documents":
        popup._ask_documents(True)
        popup._on_event(LibraryChanged((DocumentInfo("1", "a.pdf", 3),)))
    elif shown == "question":
        step = Step(thought="I press the button", action=Action(type="click", x=1, y=1))
        popup._on_event(ActionProposed(step, Decision.CONFIRM, "why", preview_png=None))
    for _ in range(4):
        QApplication.processEvents()
    assert popup.height() >= popup.layout().sizeHint().height()
    assert popup.header.height() >= popup.header.sizeHint().height()
