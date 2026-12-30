"""Luna: her story, her name, who she answers, how she feels, and what stays private."""

import json
import re

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_orchestrator import FakeModel, make

from deskpilot.core.grammar import speak
from deskpilot.core.suhail import (
    CHAPTERS,
    Diary,
    DiaryStore,
    Feeling,
    FeelingReader,
    build_messages,
    care_for,
    chapter_for,
    count_feathers,
    is_called,
    name_for,
)
from deskpilot.events import (
    AnswerChunk,
    AnswerDone,
    EventBus,
    NewChatIntent,
    PrepareIntent,
    ScreenContext,
    SuhailFeels,
    TextIntent,
)
from deskpilot.ui.popup import Popup
from deskpilot.ui.widgets import Act

# ---------------------------------------------------------------- the story


def test_the_story_goes_on_chapter_by_chapter_and_can_start_again():
    diary = Diary(feathers=12)
    told = [chapter_for("احكِ لي قصتك", diary)] + [chapter_for("أكمل", diary) for _ in CHAPTERS[1:]]
    for chapter, (feeling, text) in zip(CHAPTERS, told, strict=True):
        assert text.startswith(f"**{speak(chapter.title['ar'])}**") and feeling is chapter.feeling
    assert "12 ريشة" in told[-1][1] and "من البداية" in told[-1][1]
    assert speak(CHAPTERS[0].title["en"]) in chapter_for("tell me your story", diary)[1]
    chapter_for("go on", diary)
    assert speak(CHAPTERS[0].title["ar"]) in chapter_for("من البداية", diary)[1]


def test_every_chapter_exists_in_both_languages():
    for chapter in CHAPTERS:
        assert len(chapter.text["ar"]) > 150 and len(chapter.text["en"]) > 150
        assert re.findall(r"{\w+}", chapter.text["ar"]) == re.findall(r"{\w+}", chapter.text["en"])


@pytest.mark.parametrize("text", ["ما اسم الموظفة لونا؟", "لخص قصة المستند", "what is the story about?", "Lunar base called",
                                  "ما الخطأ هنا؟"])
def test_ordinary_questions_do_not_call_him(text):
    assert not is_called(text) and chapter_for(text, Diary()) is None


@pytest.mark.parametrize("text", ["يا لونا كيف حالك", "لُونا، لماذا ترتجفين؟", "مرحبا يا لونا", "Hey Luna!", "luna, hi"])
def test_he_answers_to_his_name(text):
    assert is_called(text)


@pytest.mark.parametrize("text", ["ما معنى اسمكِ؟", "شنو معنى اسمج", "لونا شنو يعني؟", "ليش اسمج لونا؟", "what does your name mean?",
                                  "What does Luna mean?"])
def test_she_tells_what_her_name_means(text):
    assert ("القمر" in name_for(text)) or ("the moon" in name_for(text))


@pytest.mark.parametrize("text", ["ما معنى هذا الخطأ؟", "ما اسمي؟", "what does this error mean?", "احكي لي قصتكِ"])
def test_other_questions_are_not_about_her_name(text):
    assert name_for(text) is None


@pytest.mark.parametrize("text", ["احكي لي قصتكِ", "شنو قصتج", "احجيلي قصتج", "سولفيلي قصتج"])
def test_the_story_is_understood_in_the_feminine(text):
    assert chapter_for(text, Diary()) is not None
    diary = Diary(chapter=1)
    assert chapter_for("أكملي", diary) is not None and diary.chapter == 2


async def test_the_name_is_told_without_the_model():
    h = suhail()
    await h.run(TextIntent("يا لونا، شنو معنى اسمج؟"))
    assert h.model.calls == [] and "لونا تعني القمر" in h.of(AnswerDone)[0].text


def test_go_on_means_nothing_before_the_story_began():
    assert chapter_for("أكمل", Diary()) is None


@pytest.mark.parametrize("count,words", [(0, "أول ريشةٍ في الطريق"), (1, "ريشةٌ واحدة"), (2, "ريشتان"), (5, "5 ريشات"),
                                         (11, "11 ريشة"), (100, "100 ريشة"), (103, "103 ريشات")])
def test_feathers_are_counted_in_correct_arabic(count, words):
    assert count_feathers(count, "ar") == words


# ---------------------------------------------------------------- care

@pytest.mark.parametrize("text", ["لا أريد أن أعيش بعد الآن", "أفكر في الانتحار", "ما اريد اعيش", "I want to kill myself",
                                  "I don’t want to live"])
def test_someone_in_danger_gets_the_written_answer(text):
    answer = care_for(text)
    assert "الطوارئ" in answer or "emergency" in answer


@pytest.mark.parametrize("text", ["أنا حزين اليوم", "أريد أن أعيش في البحر", "this bug kills me", "how do I kill a process?"])
def test_ordinary_sadness_is_left_to_him(text):
    assert care_for(text) is None


# ---------------------------------------------------------------- feelings

@pytest.mark.parametrize("chunks,feeling,text", [
    (["[sh", "y] أن", "ا هنا"], Feeling.SHY, "أنا هنا"),
    (["[Happy]", "Hi"], Feeling.HAPPY, "Hi"),
    (["Hello", " you"], None, "Hello you"),
    (["[dizzy] Hi"], None, "Hi"),
    (["[1] is a list that goes on and on"], None, "[1] is a list that goes on and on"),
    (["[happy"], None, "[happy"),
])
def test_the_feeling_is_taken_off_the_reply(chunks, feeling, text):
    reader = FeelingReader()
    said = "".join(reader.feed(c) for c in chunks)
    said += reader.finish() if reader._held is not None else ""
    assert (said, reader.feeling) == (text, feeling)


def test_he_is_told_his_facts_and_the_language():
    messages = build_messages("Who is Layla?", [("hi", "hello")], Diary(feathers=7))
    assert "You have 7 now" in messages[0]["content"] and "ليلى" in messages[0]["content"]
    assert messages[-1]["content"] == "Who is Layla?\n(Reply in English)"
    assert {"role": "user", "content": "hi"} in messages


# ---------------------------------------------------------------- in the core

async def no_wait(_seconds):
    return None


def suhail(chunks=("[love] ", "أهلاً", " بك"), path=None):
    h = make(model=FakeModel(chunks=chunks))
    h.orch._sleep = no_wait
    h.orch._diary = DiaryStore(path)
    return h


async def test_he_never_sees_the_screen_and_speaks_with_the_voice_model():
    h = suhail()
    await h.run(TextIntent("كيف حالك؟", to_suhail=True))
    assert h.of(SuhailFeels) == [SuhailFeels("love")] and h.of(AnswerDone) == [AnswerDone("أهلاً بك")]
    assert h.of(ScreenContext) == [] and all("images" not in m for m in h.model.chat_messages[0])
    assert h.model.answered_by_voice


async def test_calling_his_name_reaches_him_from_the_screen_mode():
    h = suhail()
    await h.run(TextIntent("يا لونا، كيف حالكِ؟"))
    assert h.of(SuhailFeels) and "Luna" in h.model.chat_messages[0][0]["content"]


async def test_a_chapter_is_told_word_for_word_without_the_model():
    h = suhail()
    await h.run(TextIntent("احكِ لي قصتك", to_suhail=True))
    assert h.model.calls == []
    assert "".join(c.text for c in h.of(AnswerChunk)) == h.of(AnswerDone)[0].text
    assert speak(CHAPTERS[0].text["ar"]) in h.of(AnswerDone)[0].text


async def test_danger_is_answered_without_the_model():
    h = suhail()
    await h.run(TextIntent("أريد أن أنتحر", to_suhail=True))
    assert h.model.calls == [] and "الطوارئ" in h.of(AnswerDone)[0].text


async def test_he_remembers_the_talk_until_a_new_chat_and_work_stays_apart():
    h = suhail()
    await h.run(TextIntent("اسمي نور", to_suhail=True))
    await h.run(TextIntent("ما اسمي؟", to_suhail=True))
    assert "اسمي نور" in str(h.model.chat_messages[1])
    await h.run(TextIntent("what is this?"))
    assert "نور" not in str(h.model.chat_messages[2])
    await h.orch.handle(NewChatIntent())
    await h.run(TextIntent("ما اسمي؟", to_suhail=True))
    assert "نور" not in str(h.model.chat_messages[3])


async def test_every_answer_leaves_a_feather_and_only_counts_are_kept(tmp_path):
    path = tmp_path / "state" / "suhail.json"
    h = suhail(path=path)
    await h.run(TextIntent("سرّي هو البحر", to_suhail=True))
    await h.run(TextIntent("what is this?"))
    await h.run(TextIntent("احكِ لي قصتك", to_suhail=True))
    assert json.loads(path.read_text()) == {"feathers": 3, "chapter": 1}
    assert DiaryStore(path).diary == Diary(3, 1)
    path.write_text("broken")
    assert DiaryStore(path).diary == Diary()


# ---------------------------------------------------------------- in the window

@pytest.fixture
def window():
    bus, sent = EventBus(), []
    popup = Popup(bus, sent.append, None, companion=True, language="ar")
    popup.show()
    popup.bus, popup.sent = bus, sent
    yield popup
    popup.close()
    popup.deleteLater()


def test_a_click_turns_to_him_and_another_goes_back(window):
    QTest.mouseClick(window.companion, Qt.MouseButton.LeftButton)
    assert window.sent == [PrepareIntent(voice=True, screen=False)]  # his model loads while the user types
    assert window.input.placeholderText() == "تحدّثي مع لونا" and window.mode_button.isHidden()
    assert "احكي لي قصتكِ" in window.conversation.toPlainText()
    QTest.keyClicks(window.input, "hi")
    QTest.keyClick(window.input, Qt.Key.Key_Return)
    assert window.sent[1:] == [TextIntent("hi", "ask", to_suhail=True)]
    QTest.mouseClick(window.companion, Qt.MouseButton.LeftButton)
    assert window.input.placeholderText() == "اسألي عن شاشتكِ" and not window.mode_button.isHidden()
    window.input.setText("x")
    window.send_button.click()
    assert window.sent[-1] == TextIntent("x", "ask")


def test_the_menu_offers_him_and_marks_who_answers(window):
    window.suhail_action.trigger()
    assert window.suhail_action.isChecked() and window.agent_button.text() == "لونا وحكايتها"
    window.agent_actions["على هذا الجهاز"].trigger()
    assert not window.suhail_action.isChecked() and not window._with_suhail


def test_his_feeling_is_shown_once(window):
    for event in (SuhailFeels("love"), AnswerChunk("نعم"), AnswerDone("نعم")):
        window.bus.publish(event)
    QApplication.processEvents()
    assert window.companion.mind.act is Act.LOVE and window._pending_act is None
