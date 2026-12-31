"""Web search in the window: setting it up, choosing sources, opening them from an answer."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel

from deskpilot.core.web_search import Source
from deskpilot.events import (
    AddSourcesIntent,
    AgentState,
    AnswerSources,
    ChatCleared,
    DocumentInfo,
    ErrorEvent,
    EventBus,
    LibraryChanged,
    PhoneActivity,
    SearchWebIntent,
    SetUpWebIntent,
    SourcesAdded,
    SourcesFound,
    StateChanged,
    TextIntent,
    UpdateWebIntent,
    WebSetupNeeded,
    WebStep,
)
from deskpilot.ui import theme
from deskpilot.ui.place import WindowPlace
from deskpilot.ui.popup import Popup
from deskpilot.ui.widgets import conversation

_app = QApplication.instance() or QApplication([])
FOUND = SourcesFound("DHT22", (
    Source("<b>Data</b> & sheet", "https://a.org/x.pdf", "a.org", "<i>extract</i>", True, True),
    Source("Calibration", "https://b.org/x", "b.org", "how to", False, True), Source("Forum", "https://c.org/x", "c.org", "talk")))


@pytest.fixture
def make(tmp_path, monkeypatch):
    made = []

    def build(area=QRect(0, 0, 1920, 1160), **options):
        monkeypatch.setattr(Popup, "_area", lambda self: area)
        bus, sent = EventBus(), []
        popup = Popup(bus, sent.append, None, place=WindowPlace(tmp_path / "window.json"), **options)
        popup.sent, popup.bus = sent, bus
        popup.show()
        made.append(popup)
        return popup

    yield build
    for popup in made:
        popup.close()
        popup.deleteLater()
    theme.use_text_size(theme.USUAL_TEXT)


def publish(popup, *events):
    for event in events:
        popup.bus.publish(event)
    QApplication.processEvents()


def texts(widget):
    return " ".join(label.text() for label in widget.findChildren(QLabel) if not label.isHidden())


@pytest.mark.parametrize("language,words", [("en", ("Podman", "290 MB", "search engines", "not sent")),
                                            ("ar", ("Podman", "290", "محركات البحث", "لا يُرسل"))])
def test_the_setup_card_says_what_leaves_the_computer(make, language, words):
    popup = make(language=language)
    assert popup.sources.isHidden()
    publish(popup, WebSetupNeeded("DHT22"))
    assert popup.sources.isVisible() and all(word in texts(popup.sources) for word in words)
    popup.sources.go_button.click()
    assert popup.sent == [SetUpWebIntent("DHT22")] and popup.sources.isHidden()


def test_the_web_button_searches_what_is_typed(make):
    popup = make(language="ar")
    popup.documents_button.click()
    popup.documents.web_button.click()
    assert popup.input.text() == "ابحث في الويب عن " and popup.sent == []
    popup.documents.web_button.click()  # still nothing to search for
    assert popup.sent == []
    popup.input.setText("ابحث في الويب عن قانون أوم")
    popup.documents.web_button.click()
    popup.input.setText("DHT22")
    popup.documents.web_button.click()
    assert popup.sent == [SearchWebIntent("قانون أوم"), SearchWebIntent("DHT22")] and popup.input.text() == ""


@pytest.mark.parametrize("language,other", [("ar", "Search the web for"), ("en", "ابحث في الويب عن")])
def test_the_beginning_of_a_request_in_the_other_language_is_not_searched(make, language, other):
    popup = make(language=language)
    popup.documents_button.click()
    popup.input.setText(other)
    popup.documents.web_button.click()
    assert popup.sent == [] and popup.input.text() == popup._t("web_prefix")


def test_the_up_key_brings_a_web_request_back(make):
    popup = make()
    popup.documents_button.click()
    popup.input.setText("DHT22")
    popup.documents.web_button.click()
    QTest.keyClick(popup, Qt.Key.Key_Up)
    assert popup.input.text() == "search the web for DHT22"
    popup.documents.web_button.click()
    assert popup.sent == [SearchWebIntent("DHT22")] * 2


def test_a_typed_request_does_not_claim_to_read_the_screen(make):
    popup = make()
    popup.input.setText("search the web for DHT22")
    popup.send_button.click()
    publish(popup, StateChanged(AgentState.THINKING))
    assert popup.status_label.text() == "Thinking"


def test_titles_are_plain_text(make):
    popup = make()
    publish(popup, FOUND)
    shown = texts(popup.sources)
    assert "<b>Data</b> & sheet" in shown and "a.org" in shown and "PDF" in shown
    assert all(label.textFormat().name == "PlainText" for label in popup.sources.findChildren(QLabel) if "<" in label.text())
    assert all("<i>" not in w.toolTip() for w in popup.sources.findChildren(QLabel))
    assert [box.isChecked() for box in popup.sources.findChildren(QCheckBox)] == [True, True, False]


def test_nothing_ticked_cannot_be_added(make):
    popup = make()
    publish(popup, FOUND)
    boxes = popup.sources.findChildren(QCheckBox)
    assert popup.sources.go_button.isEnabled()
    for box in boxes:
        box.setChecked(False)
    assert not popup.sources.go_button.isEnabled()
    boxes[2].setChecked(True)
    popup.sources.go_button.click()
    assert popup.sent == [AddSourcesIntent((2,))]


def test_adding_waits_until_the_core_is_free(make):
    popup = make()
    publish(popup, StateChanged(AgentState.ANSWERING), FOUND)
    assert not popup.sources.go_button.isEnabled()
    publish(popup, StateChanged(AgentState.IDLE))
    assert popup.sources.go_button.isEnabled()


def test_adding_waits_until_the_phone_is_answered(make):
    popup = make()
    publish(popup, FOUND, PhoneActivity(True))
    assert not popup.sources.go_button.isEnabled()
    publish(popup, PhoneActivity(False))
    assert popup.sources.go_button.isEnabled()


def test_adding_opens_my_documents_and_offers_the_question(make):
    popup = make()
    publish(popup, FOUND)
    popup.sources.go_button.click()
    assert popup.sent == [AddSourcesIntent((0, 1))] and popup.sources.isHidden() and not popup.documents.isHidden()
    publish(popup, StateChanged(AgentState.THINKING), WebStep("fetch", "a.org"), SourcesAdded("DHT22", 2, 0),
            LibraryChanged((DocumentInfo("1", "A page", web=True),)), StateChanged(AgentState.IDLE))
    assert "a.org" in popup.conversation.toPlainText() and "WEB" in texts(popup.documents)
    popup.chips.chips["answer"].click()
    assert popup.sent[-1] == TextIntent("DHT22", "ask", about_documents=True)


def test_nothing_added_offers_nothing(make):
    popup = make()
    publish(popup, ErrorEvent("other", "a.org: refused / رفض"), SourcesAdded("DHT22", 0, 1), StateChanged(AgentState.IDLE))
    assert "answer" not in popup.chips.chips


def test_the_steps_are_told(make):
    popup = make()
    publish(popup, WebStep("setup"), WebStep("ready"), WebStep("phrase", "ohm law"), WebStep("refused", "duckduckgo"),
            SourcesFound("x", ()))
    said = popup.conversation.toPlainText()
    assert all(word in said for word in ("minute", "ohm law", "duckduckgo", "Nothing"))


def test_cancel_and_a_new_chat_put_the_list_away(make):
    popup = make()
    publish(popup, FOUND)
    popup.sources.cancel_button.click()
    assert popup.sources.isHidden() and popup.sent == []
    publish(popup, FOUND, ChatCleared())
    assert popup.sources.isHidden()


def test_a_web_source_under_an_answer_opens_its_page(make, monkeypatch):
    opened = []
    monkeypatch.setattr(conversation.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    popup = make()
    publish(popup, AnswerSources((("A", "Data sheet", 2), ("B", "mine.txt", None), ("C", "Bad", None)),
                                 (("A", "https://a.org/x", "2026-12-31"), ("C", "javascript:alert(1)", "2026-12-31"))))
    view, anchors = popup.conversation, {}
    block = view.document().begin()
    while block.isValid():
        pieces = block.begin()
        while not pieces.atEnd():
            if pieces.fragment().charFormat().anchorHref():
                anchors[pieces.fragment().charFormat().anchorHref()] = pieces.fragment().text()
            pieces += 1
        block = block.next()
    assert list(anchors) == ["https://a.org/x"] and "2026-12-31" in view.toPlainText()
    view.anchorClicked.emit(QUrl("https://a.org/x"))
    assert opened == ["https://a.org/x"]
    view.write_again()
    assert "2026-12-31" in view.toPlainText()


def test_the_update_is_offered_after_setup_only(make):
    def update(popup):
        return next((a for a in popup.settings_button.menu().actions() if a.text() == "Update web search"), None)
    popup = make()
    assert update(popup) is None
    publish(popup, WebStep("ready"))
    update(popup).trigger()
    assert popup.sent == [UpdateWebIntent()]
    assert update(make(web_ready=True)) is not None


@pytest.mark.parametrize("language", ["en", "ar"])
def test_the_panel_fits_at_200_percent_text(make, language):
    popup = make(language=language)
    many = SourcesFound("x", tuple(Source("Long title " * 12, f"https://{i}.org", "site.org", "extract " * 30) for i in range(8)))
    for event in (many, WebSetupNeeded("x")):
        for size in (100, 200, 80):
            popup._set_text_size(size)
            publish(popup, event)
            panel = popup.sources
            assert popup.height() <= 1160 and panel.width() <= popup.width()
            for button in (panel.go_button, panel.cancel_button):
                assert panel.rect().contains(button.geometry()) and button.height() >= button.sizeHint().height() - 2
            if not panel.words.isHidden():
                assert panel.words.height() >= panel.words.heightForWidth(panel.words.width())
