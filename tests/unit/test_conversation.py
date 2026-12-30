"""How messages look in the chat: blocks, directions, links, code, and answers that still arrive."""

import pytest
from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QTextCursor, QTextTable
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpilot.ui.widgets import conversation
from deskpilot.ui.widgets.conversation import MUTED_COLOR, USER_COLOR, WARN_COLOR, ConversationView
from deskpilot.ui.widgets.markdown import Code, Line, Rule, Table, parse, spans
from deskpilot.ui.widgets.richtext import INLINE_CODE, QUOTE, SOURCES

_app = QApplication.instance() or QApplication([])
RTL, LTR = Qt.LayoutDirection.RightToLeft, Qt.LayoutDirection.LeftToRight

ARABIC = """## المشتقة
**المشتقة** تقيس $f'(x) = 2x$ عند `x`. [A]

1. اكتب الدالة، مثل $x^2$
   - `npm run build`
2. راجع [الدرس](https://example.org/a_(b)) أو https://example.org/x.

> تذكّر: الثابت صفر.

| الطريقة | السرعة |
|---|:---:|
| `a|b` | سريعة |
| list | بطيئة |

---

```python
def f(x):
    return 2 * x  # مضاعف

```
انتهى."""
ENGLISH = """# Title
Use **bold**, *aside*, ~~old~~ and `code`.

- One
  - Two

| Name | What it does | Size | State | Owner | Since |
|---|---|---|---|---|---|
| openssl-devel-with-a-very-long-package-name-that-never-ends | headers | 12 MB | installed | root | yesterday |
| b | https://example.org/a/very/long/address/without/any/space/in/it/at/all | 1 | no | me | today |"""


@pytest.fixture
def view():
    view = ConversationView()
    view.resize(488, 380)
    view.show()
    yield view
    view.deleteLater()


def blocks(view):
    return list(view._blocks())


def find(view, words):
    return next(block for block in blocks(view) if words in block.text())


def tables(view):
    return [frame for frame in view.document().rootFrame().childFrames() if isinstance(frame, QTextTable)]


def looks(view):
    """Everything that decides how the chat looks."""
    found = []
    for block in blocks(view):
        pieces, at = [], block.begin()
        while not at.atEnd():
            style = at.fragment().charFormat()
            pieces.append((at.fragment().text(), style.fontWeight(), style.anchorHref(), style.foreground().color().name(),
                           style.hasProperty(INLINE_CODE)))
            at += 1
        shape = block.blockFormat()
        found.append((block.userState(), shape.layoutDirection(), shape.topMargin(), shape.bottomMargin(), pieces))
    return found


# ---------------------------------------------------------------- blocks

def test_every_kind_of_block_is_recognised():
    kinds = [type(block) for block in parse(ARABIC)]
    assert kinds == [Line] * 6 + [Table, Rule, Code, Line]
    code = next(block for block in parse(ARABIC) if isinstance(block, Code))
    assert code.language == "python" and code.source.startswith("def f(x):\n    return")
    table = next(block for block in parse(ARABIC) if isinstance(block, Table))
    assert table.rows[1] == ("`a|b`", "سريعة") and table.sides == ("", "center") and table.rtl


def test_text_that_only_resembles_a_table_or_a_rule_stays():
    assert parse("a | b\nc | d") == [Line("a | b", False), Line("c | d", False)]
    assert parse("| a | b |\n|---|") == [Line("| a | b |", False), Line("|---|", False)]
    assert [block.text for block in parse("2 - 1 = 1\n-5 degrees\n#tag")] == ["2 - 1 = 1", "-5 degrees", "#tag"]


def test_a_row_with_too_many_cells_loses_nothing():
    table, = parse("| a | b |\n|---|---|\n| 1 | 2 | 3 |\n| 4 |")
    assert table.rows[1:] == (("1", "2 | 3"), ("4", ""))


@pytest.mark.parametrize("step", [2, 3, 4])
def test_lists_are_one_level_deeper_whatever_the_indent(step):
    items = parse("\n".join(["- a", " " * step + "- b", " " * 2 * step + "- c", " " * step + "- d", "- e"]))
    assert [item.depth for item in items] == [1, 2, 3, 2, 1]


def test_a_formula_with_bars_stays_in_its_cell():
    table, = parse("| a | b |\n|---|---|\n| $|x|$ | 2 |")
    assert "|x|" in table.rows[1][0] and table.rows[1][1] == "2"


@pytest.mark.parametrize("text, rtl", [("`set` هي مجموعة", True), ("Python هي لغة برمجة سهلة", True),
                                       ("Open الملف and then close the window", False), ("https://a.org هنا", True)])
def test_a_line_follows_its_words_and_not_its_code(text, rtl):
    assert parse(text)[0].rtl is rtl


# ---------------------------------------------------------------- in the window

def assert_inside(view):
    width, seen = view.viewport().width(), 0
    for block in blocks(view):
        left = view._area(block).left()
        for number in range(block.layout().lineCount()):
            line = block.layout().lineAt(number).naturalTextRect().translated(left, 0)
            assert -0.5 <= line.left() and line.right() <= width + 0.5, block.text()
            seen += 1
    assert seen
    for area, *_ in [*view._panels(), *view._marks()]:
        assert -0.5 <= area.left() and area.right() <= width + 0.5
    for table in tables(view):
        assert view.document().documentLayout().frameBoundingRect(table).right() <= width + 0.5


@pytest.mark.parametrize("text", [ARABIC, ENGLISH, ENGLISH.replace("Name", "الاسم").replace("headers", "ملفات الترويسة")])
def test_nothing_leaves_the_window(view, text):
    view.add_line("سؤال طويل " * 30, USER_COLOR)
    view.add_answer(text)
    view.add_sources("المصادر", ["[A] " + "اسم-ملف-طويل" * 12 + ".pdf"])
    assert_inside(view)


def test_short_words_in_a_wide_table_are_not_torn_apart(view):
    view.add_answer(ENGLISH)
    for word in ("Size", "State", "Owner", "Since", "installed", "yesterday"):
        assert next(b for b in blocks(view) if b.text() == word).layout().lineCount() == 1, word


def test_a_mixed_question_stands_where_its_answer_does(view):
    view.add_line("Python ما هي؟", USER_COLOR)
    assert blocks(view)[0].blockFormat().layoutDirection() == RTL


def test_an_arabic_table_begins_at_the_right(view):
    view.add_answer(ARABIC)
    assert view._area(find(view, "الطريقة")).left() > view._area(find(view, "السرعة")).left()
    view.clear_all()
    view.add_answer(ENGLISH)
    assert view._area(find(view, "Name")).left() < view._area(find(view, "What it")).left()


def test_a_command_in_an_arabic_list_begins_where_the_list_does(view):
    view.add_answer("- افتح الطرفية ثم اكتب الأمر\n- `npm run build`\n- انتظر")
    command = find(view, "npm")
    assert command.blockFormat().layoutDirection() == RTL
    assert view._lines(command).right() > view.viewport().width() - 40


def test_headings_are_larger_and_quotes_have_a_bar_at_the_side_they_are_read_from(view):
    view.add_answer("# Big\ntext\n> quote\n> more\n\n> اقتباس")
    sizes = [block.begin().fragment().charFormat().font().pixelSize() for block in blocks(view)[:2]]
    assert sizes[0] > sizes[1]
    assert [block.userState() for block in blocks(view)].count(QUOTE) == 3
    bars = [area for area, *_ in view._marks() if area.width() == 3]
    assert len(bars) == 2 and bars[0].left() < 20 and bars[1].left() > view.viewport().width() - 20


def test_every_source_has_a_line(view):
    view.add_answer("نعم. [A]")
    view.add_sources("المصادر", ["\u200f[A] a.pdf", "\u200f[B] b.pdf"])
    lines = view.toPlainText().split("\n")
    assert lines[-3:] == ["المصادر", "\u200f[A] a.pdf", "\u200f[B] b.pdf"]
    assert find(view, "المصادر").userState() == SOURCES


# ---------------------------------------------------------------- links

def links(view):
    return {piece[2] for *_, pieces in looks(view) for piece in pieces if piece[2]}


def test_only_web_addresses_become_links(view):
    view.add_answer("[a](https://a.org/x_(y)) [b](javascript:alert(1)) [c](file:///etc/passwd) http://b.org/z. <a href='http://c.org'>")
    assert links(view) == {"https://a.org/x_(y)", "http://b.org/z", "http://c.org"}
    assert "[b](javascript:alert(1))" in view.toPlainText()


def test_a_label_cannot_name_another_place():
    assert [(s.text, s.link) for s in spans("[bank.com](https://evil.org/x)")] == [("https://evil.org/x", "https://evil.org/x")]
    assert spans("[the bank](https://evil.org/x)")[0].text == "the bank"


def test_a_click_opens_the_browser_and_nothing_else(view, monkeypatch):
    opened = []
    monkeypatch.setattr(conversation.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    view.add_answer("[here](https://a.org/x)")
    for address in ("https://a.org/x", "file:///etc/passwd", "javascript:alert(1)"):
        view.anchorClicked.emit(QUrl(address))
    assert opened == ["https://a.org/x"]
    spot = view._lines(blocks(view)[0]).center() - QPointF(0, view.verticalScrollBar().value())
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=spot.toPoint())
    assert opened == ["https://a.org/x"] * 2


# ---------------------------------------------------------------- code

def test_the_button_copies_the_code_as_it_was_written(view):
    view.add_answer("```python\nif a:\n\n    b()\n```\n```\nother\n```")
    panels = view._code_panels()
    assert len(panels) == 2 and not panels[0][0].intersects(panels[1][0])
    for (area, _), source in zip(panels, ("if a:\n\n    b()", "other"), strict=True):
        spot = view._copy_button(area).center() - QPointF(0, view.verticalScrollBar().value())
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=spot.toPoint())
        assert QGuiApplication.clipboard().text() == source and view._copied == source
    view._forget_copied()
    assert "python" not in view.toPlainText()


TABLE = "| a | b |\n|---|---|\n| c | last |\n\n"


def test_code_below_a_table_leaves_the_table_free(view):
    view.add_answer(TABLE + "```python\nx = 1\n```")
    (panel, _), = view._code_panels()
    assert panel.top() >= view._area(find(view, "last")).bottom() + 12


@pytest.mark.parametrize(("follows", "space"), [("text", 12), ("## Title", 18), ("```\nx\n```", 50)])
def test_what_follows_a_table_keeps_its_distance(view, follows, space):
    """Qt ignores the space above the first block after a table."""
    view.add_answer(TABLE + follows)
    assert tables(view)[0].format().bottomMargin() == space
    after = view.document().findBlock(tables(view)[0].lastPosition() + 1)
    cell = view._area(find(view, "last")).bottom() + 6  # its padding
    assert view._area(after).top() - cell == pytest.approx(space, abs=4)


def test_copied_commands_have_no_invisible_marks(view):
    view.add_answer("اكتب `cd build/` الآن")
    block = blocks(view)[0]
    assert "\u2066cd build/\u2069" in block.text()
    cursor = QTextCursor(block)
    cursor.setPosition(block.text().index("\u2066"))
    cursor.setPosition(block.text().index("\u2069") + 1, QTextCursor.MoveMode.KeepAnchor)
    view.setTextCursor(cursor)
    assert view.createMimeDataFromSelection().text() == "cd build/"


# ---------------------------------------------------------------- answers that still arrive

@pytest.mark.parametrize("text", [ARABIC, ENGLISH, "| a | b |\n|---|---|\n| 1 | 2 |"])
def test_an_answer_in_pieces_ends_up_like_one_in_one_piece(view, text):
    view.add_line("?", USER_COLOR)
    for sign in text:
        view.append_assistant(sign)
        assert len(tables(view)) <= 1
    view.close_assistant()
    whole = ConversationView()
    whole.resize(view.size())
    whole.show()
    whole.add_line("?", USER_COLOR)
    whole.add_answer(text)
    assert looks(view) == looks(whole) and len(tables(view)) == 1


def test_marks_are_not_seen_before_they_mean_something(view):
    text = "نص **مهم جداً** ثم `كود` و[رابط](https://a.org/b) و~~قديم~~ مع $x^2$ و\\(a\\) و\\[b^2\\]\n\n| أ | ب |\n|---|---|\n| ج | د |\n\n## عنوان\n- بند"
    for sign in text:
        view.append_assistant(sign)
        shown = view.toPlainText()
        assert not any(mark in shown for mark in ("*", "`", "](", "|", "~", "#", "--", "$", "\\")), shown


@pytest.mark.parametrize("tail", ["| a | b |", "see [this", "**bold", "a `b", "cost $x", "-", "2 *", "[x](https://a.org"])
def test_what_was_held_back_is_never_lost(view, tail):
    view.append_assistant("Start\n" + tail)
    view.add_line("stopped", WARN_COLOR)
    assert view.toPlainText() == f"Start\n{tail}\nstopped"


def test_an_open_mark_does_not_hold_back_later_lines(view):
    view.append_assistant("a [ b * c ` d $x\nnext")
    assert view.toPlainText() == "a [ b * c ` d $x\nnext"


@pytest.mark.parametrize("text", ["The interval [0, 1) is open at one end", "Here $PATH says where programs are"])
def test_a_sign_that_opens_nothing_hides_its_line_only_for_a_moment(view, text):
    view.append_assistant(text + ", and so it goes on for a while without any mark at the end of it")
    assert view.toPlainText().startswith(text)


def test_all_is_shown_when_an_answer_is_stopped():
    from deskpilot.events import AgentState, AnswerChunk, EventBus, StateChanged
    from deskpilot.ui.popup import Popup

    bus = EventBus()
    popup = Popup(bus, [].append, None)
    popup.conversation.clear_all()
    for event in (StateChanged(AgentState.ANSWERING), AnswerChunk("See [this"), StateChanged(AgentState.IDLE)):
        bus.publish(event)
    _app.processEvents()
    assert popup.conversation.toPlainText() == "See [this"
    popup.close()


def test_the_view_stays_where_the_user_reads(view):
    view.append_assistant("line\n" * 60)
    bar = view.verticalScrollBar()
    assert bar.maximum() > 0 and bar.value() == bar.maximum()
    bar.setValue(100)
    view.append_assistant("more\n" * 20)
    view.close_assistant()
    view.add_line("note", MUTED_COLOR)
    view.add_line("the disk is full", WARN_COLOR)
    view.resize(488, 300)
    assert bar.value() == 100
    bar.setValue(bar.maximum())
    view.append_assistant("more\n" * 20)
    assert bar.value() == bar.maximum()
    bar.setValue(100)
    view.add_line("next question", USER_COLOR)
    assert bar.value() == bar.maximum()


def test_html_is_text(view):
    view.add_answer("<b>x</b> [<i>y</i>](https://a.org)\n\n| <u>a</u> | b |\n|---|---|\n| <img src=x> | 2 |")
    text = view.toPlainText()
    assert all(words in text for words in ("<b>x</b>", "<i>y</i>", "<u>a</u>", "<img src=x>"))
