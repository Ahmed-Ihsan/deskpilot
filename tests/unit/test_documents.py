"""The user's documents: reading files, finding passages, answering with sources, and the window."""

import asyncio
import json
import stat
import time
import tracemalloc
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication
from test_orchestrator import FakeModel, make

from deskpilot.core.documents import (
    CONTEXT_CHARS,
    PASSAGE_CHARS,
    DocumentError,
    Library,
    asks_about_documents,
    build_document_messages,
    build_word_messages,
    cited,
    make_document,
    read_words,
    split,
    words_of,
)
from deskpilot.events import (
    AddDocumentsIntent,
    AnswerDone,
    AnswerSources,
    DocumentInfo,
    EventBus,
    LibraryChanged,
    RemoveDocumentIntent,
    ScreenContext,
    TextIntent,
)
from deskpilot.platform.read_documents import page_parts, read_document
from deskpilot.ui.popup import Popup

CONTENT = Path(__file__).parents[2] / "bench/screen/content"


def doc(folder, name, *pages, has_pages=False):
    path = folder / name
    path.write_text("x")
    return make_document(path, pages, has_pages)


# ---------------------------------------------------------------- words and passages

@pytest.mark.parametrize("a,b", [("والسياسات", "سياسة"), ("المستندات", "مستند"), ("policies", "policy"), ("٤٥٠٠", "4,500"),
                                 ("إجازة", "الاجازه"), ("invoices", "invoice"), ("ﻣﺴﺘﻨﺪ", "مستند")])
def test_forms_of_a_word_meet(a, b):
    assert words_of(a) == words_of(b) != []


def test_seams_inside_arabic_words_are_closed(tmp_path):
    assert doc(tmp_path, "a", "كانون ال أول و خلل ًا").pages == ("كانون الأول و خللًا",)


def test_passages_keep_page_heading_and_size(tmp_path):
    long = "\n\n".join(f"Paragraph {i}. " + "word " * 60 for i in range(12))
    passages = split(doc(tmp_path, "a.pdf", "# Leave policy\n\nShort text.", long, has_pages=True))
    assert passages[0].page == 1 and passages[-1].page == 2
    assert passages[0].heading == "Leave policy" and passages[-1].heading == "Leave policy"
    assert all(len(p.text) <= PASSAGE_CHARS * 1.3 for p in passages)
    for i in range(12):
        assert any(f"Paragraph {i}." in p.text for p in passages)


def test_text_without_any_breaks_is_still_cut(tmp_path):
    passages = split(doc(tmp_path, "a.txt", "x" * 5000))
    assert sum(len(p.text) for p in passages) >= 5000 and max(len(p.text) for p in passages) <= PASSAGE_CHARS * 1.3


# ---------------------------------------------------------------- the library

def big(folder, name="big.txt"):
    return doc(folder, name, "\n\n".join(f"Section {i} talks about topic{i}. " + "filler text here " * 30 for i in range(60)))


def test_small_libraries_are_read_whole_and_large_ones_searched(tmp_path):
    library = Library()
    library.add(doc(tmp_path, "a.txt", "The code is 4417."))
    assert len(library.everything()) == 1
    library.add(big(tmp_path))
    assert library.everything() is None
    found = library.find("what about topic42?")
    assert any("topic42" in p.text for p in found) and sum(len(p.text) for p in found) <= CONTEXT_CHARS
    assert library.find("zzzz") == []


def test_suggested_words_reach_the_other_language(tmp_path):
    library = Library()
    library.add(big(tmp_path))
    library.add(doc(tmp_path, "p.txt", "Payment records are kept for seven years."))
    assert not any(p.document == "p.txt" for p in library.find("كم مدة حفظ سجلات الدفع؟"))
    assert any(p.document == "p.txt" for p in library.find("كم مدة حفظ سجلات الدفع؟", "payment records"))


def test_documents_are_kept_privately_and_removed_for_good(tmp_path):
    folder = tmp_path / "library"
    first = Library(folder)
    first.add(doc(tmp_path, "سياسة.txt", "نص"))
    [stored] = folder.iterdir()
    assert stat.S_IMODE(stored.stat().st_mode) == 0o600 and stat.S_IMODE(folder.stat().st_mode) == 0o700
    again = Library(folder)
    assert again.documents == first.documents
    (folder / "bad.json").write_text("{")
    assert len(Library(folder).documents) == 1
    again.remove(again.documents[0].id)
    assert not stored.exists() and (tmp_path / "سياسة.txt").exists()


def test_a_changed_file_is_noticed_and_replaces_itself(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("old")
    library = Library()
    library.add(read_document(path))
    assert library.changed() == []
    path.write_text("new")
    __import__("os").utime(path, (1, 1))
    assert len(library.changed()) == 1
    library.add(read_document(path))
    assert [d.pages for d in library.documents] == [("new",)]
    path.unlink()
    assert library.changed() == []


# ---------------------------------------------------------------- reading files

def test_pdf_text_with_pages():
    document = read_document(CONTENT / "retention-policy.pdf")
    assert document.has_pages and len(document.pages) == 1 and "Payment records 7 years" in document.pages[0]


def test_word_headings_tables_and_web_pages(tmp_path):
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    xml = (f'<w:document {w}><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>العنوان</w:t></w:r></w:p>'
           "<w:p><w:r><w:t>First </w:t></w:r><w:r><w:t>line</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>A</w:t></w:r></w:p>"
           "</w:tc><w:tc><w:p><w:r><w:t>B</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>")
    with zipfile.ZipFile(tmp_path / "a.docx", "w") as archive:
        archive.writestr("word/document.xml", xml)
    text = read_document(tmp_path / "a.docx").pages[0]
    assert "# العنوان" in text and "First line" in text and "A | B" in text and text.count("A") == 1
    (tmp_path / "a.html").write_text("<h1>T</h1><script>bad()</script><p>one <b>two</b> three</p>")
    page = read_document(tmp_path / "a.html").pages[0]
    assert "# T" in page and "one two three" in page and "bad" not in page


def test_old_arabic_encoding(tmp_path):
    (tmp_path / "a.txt").write_bytes("مرحبا بكم".encode("cp1256"))
    assert read_document(tmp_path / "a.txt").pages == ("مرحبا بكم",)


@pytest.mark.parametrize("name,data,reason", [
    ("a.bin", b"\x00\x01" * 50, "not supported"), (".env", b"KEY=1", "secrets"), ("a.txt", b"  ", "empty"),
    ("a.docx", b"nope", "damaged"), ("a.pdf", b"nope", "damaged")])
def test_unusable_files_say_why_in_both_languages(tmp_path, name, data, reason):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(DocumentError, match=reason) as error:
        read_document(tmp_path / name)
    english, arabic = str(error.value).split(" / ")
    assert any("\u0621" <= c <= "\u064a" for c in arabic) and english


# ---------------------------------------------------------------- prompts

def test_passages_are_numbered_with_their_place_and_old_numbers_dropped(tmp_path):
    passages = split(doc(tmp_path, "p.pdf", "one", "two", has_pages=True))
    messages = build_document_messages("كم؟", passages, [("q", "It is 5 [B].")])
    assert "[B] (p.pdf, page 2" in messages[-1]["content"] and messages[-1]["content"].endswith("(أجب بالعربية)")
    assert messages[2]["content"] == "It is 5 ."
    many = split(doc(tmp_path, "m.pdf", *map(str, range(100, 160)), has_pages=True))
    listing = build_document_messages("q", many)[-1]["content"]
    assert "[Z] (" in listing and "[I] (" not in listing and cited("[A2]", many)[0][1].page == 24
    assert "no passage matches" in build_document_messages("q", [])[-1]["content"]


def test_only_real_citations_become_sources(tmp_path):
    passages = split(doc(tmp_path, "p.pdf", "one", "two", has_pages=True))
    assert [(n, p.page) for n, p in cited("a [B], b [A, Z] and [B] in [2] [x]", passages)] == [("B", 2), ("A", 1)]


@pytest.mark.parametrize("reply,words", [('{"arabic": "دفع", "english": "payment"}', "دفع payment"), ("oops", ""), ("[]", "")])
def test_unusable_word_suggestions_are_ignored(reply, words):
    assert read_words(reply) == words


@pytest.mark.parametrize("text,expected", [("ابحث في مستنداتي عن الإجازات", True), ("ماذا يقول الملف الذي أضفته؟", True),
                                           ("what do my documents say?", True), ("ما هذا الملف؟", False), ("open the file", False)])
def test_when_a_question_means_the_documents(text, expected):
    assert asks_about_documents(text) is expected


# ---------------------------------------------------------------- in the core

def core(**kw):
    h = make(model=FakeModel(chunks=("Seven years ", "[A]."), **kw))
    h.orch._read_document = read_document
    return h


async def added(h, *paths):
    await h.orch.handle(AddDocumentsIntent(tuple(map(str, paths))))
    while h.orch._adding:
        await __import__("asyncio").sleep(0.01)


async def test_an_answer_from_documents_has_sources_and_no_screen(tmp_path):
    h = core()
    (tmp_path / "bad.bin").write_bytes(b"\x00" * 9)
    await added(h, tmp_path / "bad.bin", CONTENT / "retention-policy.pdf")
    assert "not supported" in h.errors()[0].message  # and the other file still arrived
    assert h.of(LibraryChanged)[-1].documents[0].name == "retention-policy.pdf"
    await h.run(TextIntent("How long?", about_documents=True))
    assert h.of(AnswerSources) == [AnswerSources((("A", "retention-policy.pdf", 1),))]
    assert h.of(ScreenContext) == [] and h.model.calls == ["chat"]  # small enough to need no search
    assert "Payment records" in h.model.chat_messages[0][-1]["content"]


async def test_large_libraries_ask_for_words_and_follow_ups_know_the_chat(tmp_path):
    h = core()
    h.model.words = json.dumps({"arabic": "دفع", "english": "payment records"})
    (tmp_path / "big.txt").write_text(big(tmp_path).pages[0])
    await added(h, tmp_path / "big.txt", CONTENT / "retention-policy.pdf")
    await h.run(TextIntent("كم مدة سجلات الدفع في مستنداتي؟"))  # recognised without the mode
    assert h.model.calls == ["complete", "chat"] and "Payment records" in h.model.chat_messages[0][-1]["content"]
    await h.run(TextIntent("and those?", about_documents=True))
    assert "Earlier question: كم مدة سجلات الدفع" in h.model.word_messages[-1]["content"]
    assert build_word_messages("x")[-1]["content"] == "Last question: x"


async def test_an_empty_library_says_so_and_removal_is_published():
    h = core()
    await h.run(TextIntent("x", about_documents=True))
    assert "add a document first" in h.errors()[0].message and h.of(AnswerDone) == []
    await added(h, CONTENT / "invoice.pdf")
    await h.orch.handle(RemoveDocumentIntent(h.of(LibraryChanged)[-1].documents[0].id))
    assert h.of(LibraryChanged)[-1].documents == () and (CONTENT / "invoice.pdf").exists()


# ---------------------------------------------------------------- in the window

@pytest.fixture
def window():
    bus, sent = EventBus(), []
    popup = Popup(bus, sent.append, None, companion=True)
    popup.show()
    popup.bus, popup.sent = bus, sent
    yield popup
    popup.close()
    popup.deleteLater()


def publish(popup, event):
    popup.bus.publish(event)
    QApplication.processEvents()


def test_dropped_files_open_the_documents_and_are_added(window):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile("/home/dev/a.pdf"), QUrl("https://example.com/b.pdf")])
    window.dropEvent(QDropEvent(QPointF(9, 9), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier))
    assert window.sent == [AddDocumentsIntent(("/home/dev/a.pdf",))] and not window.documents.isHidden()
    publish(window, LibraryChanged((DocumentInfo("1", "a.pdf", 3),)))
    assert "Ready" in window.conversation.toPlainText() and window.documents.summary.text() == "Documents: 1"
    window.input.setText("hi")
    window.send_button.click()
    assert window.sent[-1] == TextIntent("hi", "ask", about_documents=True)
    window.computer_button.click()
    assert window.documents.isHidden() and not window._with_documents


def test_a_document_can_be_removed_and_long_lists_scroll(window):
    from PySide6.QtWidgets import QPushButton

    window.documents_button.click()
    publish(window, LibraryChanged(tuple(DocumentInfo(str(i), f"<b>{i}</b>.pdf", 1) for i in range(30))))
    assert window.documents.height() < 170
    first = next(b for b in window.documents.findChildren(QPushButton) if b.accessibleName() == "Remove <b>29</b>.pdf")
    first.click()
    assert window.sent[-1] == RemoveDocumentIntent("29")


def test_the_list_follows_every_change_and_shows_scans(window):
    from PySide6.QtWidgets import QLabel

    window._add_documents(["/home/dev/scan.pdf"])
    for left in (2, 1):
        publish(window, LibraryChanged((DocumentInfo("1", "a.pdf", 3, left),)))
        assert f"scanned, read: {3 - left} of 3" in [label.text() for label in window.documents.findChildren(QLabel)]
    assert window.conversation.toPlainText().count("pages are pictures") == 1
    publish(window, LibraryChanged(()))
    assert window.documents._rows.count() == 0


def test_sources_are_listed_under_the_answer(window):
    publish(window, AnswerSources((("B", "policy.pdf", 4), ("A", "notes.md", None))))
    text = window.conversation.toPlainText()
    assert "[B] policy.pdf, page 4" in text and "notes.md" in text


async def test_vectors_of_text_that_is_gone_are_deleted_from_the_disk(tmp_path):
    from deskpilot.core.vectors import VectorStore

    path = tmp_path / "a.txt"
    database = tmp_path / "library" / "vectors.db"
    h = make(model=FakeModel())
    h.model.embedder = lambda text: [1.0, 0.0]
    h.orch._read_document = read_document
    h.orch._library = Library(tmp_path / "library", VectorStore(database))
    for text in ("The old secret text.", "The new text."):
        path.write_text(text)
        await h.orch.handle(AddDocumentsIntent((str(path),)))
        await asyncio.gather(*h.orch._adding)
        await h.orch._studying
    assert len(VectorStore(database)) == 1


# ---------------------------------------------------------------- hostile and broken files

def workbook(path, cells, shared=""):
    m = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", f'<workbook {m}><sheets><sheet name="a"/></sheets></workbook>')
        z.writestr("xl/sharedStrings.xml", f"<sst {m}><si><t>{shared}</t></si></sst>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {m}><sheetData>{cells}</sheetData></worksheet>")
    return path


def test_a_small_workbook_cannot_fill_the_memory(tmp_path):
    repeated = "".join(f'<row><c r="A{i}" t="s"><v>0</v></c></row>' for i in range(1, 2001))
    wide = '<row><c r="ALL1"><v>1</v></c></row>' + '<row><c r="A1"><v>1</v></c></row>' * 11_000
    for cells in (repeated, wide):
        path = workbook(tmp_path / "b.xlsx", cells, shared="a" * 100_000)
        tracemalloc.start()
        try:
            with pytest.raises(DocumentError, match="too much text"):
                read_document(path)
            assert tracemalloc.get_traced_memory()[1] < 100 * 1024**2
        finally:
            tracemalloc.stop()


async def test_a_damaged_file_is_told_and_the_next_one_is_still_added(tmp_path):
    damaged = workbook(tmp_path / "bad.xlsx", '<row><c r="A1" t="s"><v>7</v></c></row>')  # there is no text 7
    good = tmp_path / "good.txt"
    good.write_text("The office opens at nine.")
    with pytest.raises(DocumentError, match="damaged"):
        read_document(damaged)

    def reader(path):
        if path == damaged:
            raise RecursionError
        return read_document(path)

    for read in (read_document, reader):
        h = make(model=FakeModel())
        h.orch._read_document = read
        await h.orch.handle(AddDocumentsIntent((str(damaged), str(good))))
        await asyncio.gather(*h.orch._adding)
        assert [e.message.split(":")[0] for e in h.errors()] == ["bad.xlsx"]
        assert [d.name for d in h.of(LibraryChanged)[-1].documents] == ["good.txt"]


def test_only_ssh_keys_are_refused_not_every_name_that_starts_with_id(tmp_path):
    for name in ("id_rsa", "id_ed25519", "id_ed25519.pub", "id_work"):
        (tmp_path / name).write_text("some text")
        with pytest.raises(DocumentError, match="secrets"):
            read_document(tmp_path / name)
    (tmp_path / "id_card.txt").write_text("some text")
    assert read_document(tmp_path / "id_card.txt").pages == ("some text",)


def test_the_paper_button_opens_the_documents_and_goes_back(window):
    window.documents_button.click()
    assert not window.documents.isHidden() and window._with_documents
    window.documents_button.click()
    assert window.documents.isHidden() and not window._with_documents


# ---------------------------------------------------------------- web pages

def html(folder, body):
    (folder / "page.html").write_text(body, encoding="utf-8")
    return read_document(folder / "page.html").pages[0]


def test_menus_and_forms_stay_out_of_web_pages(tmp_path):
    text = html(tmp_path, "<nav>Menu</nav><main><header><h1>Title</h1></header><p>Body " + "word " * 60 + "</p></main>"
                          "<form><select><option>Pick</option></select><button>Send</button></form><footer>Foot</footer>")
    assert "# Title" in text and "Body" in text
    assert not any(word in text for word in ("Menu", "Foot", "Pick", "Send"))
    text = html(tmp_path, "<div><nav>Menu</div><p>Still here " + "word " * 60 + "</p>")
    assert "Still here" in text and "Menu" not in text


def test_a_page_that_is_all_menu_or_form_is_still_read(tmp_path):
    assert "the only text" in html(tmp_path, "<header>the only text of this file</header>")
    assert "Inside" in html(tmp_path, "<form>Inside a form, like whole pages of some sites</form>")


def test_empty_lines_between_elements_are_not_kept(tmp_path):
    text = html(tmp_path, "<div> <div> <p>One</p> </div> </div> <div> <p>Two " + "word " * 60 + "</p></div>")
    assert text.startswith("One\n\nTwo")


def test_the_head_of_a_paper_is_kept(tmp_path):
    long = "<p>" + "word " * 80 + "</p>"
    text = html(tmp_path, "<html><head><title>Paper</title></head><body><header id=title-block-header><h1>Paper</h1>"
                          f"<p>Sara Ali</p><p>Abstract: tides</p></header>{long}<h2><button>How long?</button></h2><p>Two</p>")
    assert "Sara Ali" in text and "Abstract: tides" in text and "How long?" in text and text.count("Paper") == 1
    text = html(tmp_path, f"<title>Tides of Basra</title><header><a>Shop</a><button>Log in</button></header>{long}")
    assert text.startswith("# Tides of Basra") and "Shop" not in text and "Log in" not in text


def test_a_header_that_is_never_closed_loses_nothing(tmp_path):
    assert "word word" in html(tmp_path, "<header><p>" + "word " * 80)


@pytest.mark.parametrize("element", ["<div>", "<td>a", "<header>a", "<nav>a"])
def test_elements_left_open_do_not_make_reading_slow(tmp_path, element):
    started = time.monotonic()
    html(tmp_path, "<p>" + "word " * 80 + element * 60_000)
    assert time.monotonic() - started < 3


def test_a_library_behind_a_link_still_deletes_its_copies(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    (tmp_path / "real" / "a.html").write_text("<p>Payment records are kept for seven years.</p>")
    library = Library(web_folder=tmp_path / "link")
    library.add(replace(read_document(tmp_path / "link" / "a.html"), url="https://a.org"))
    library.remove(library.documents[0].id)
    assert not (tmp_path / "real" / "a.html").exists()


def test_the_title_of_a_page():
    assert page_parts("<head><title>\n Bayt &amp;\n Hikma </title></head><svg><title>icon</title></svg>")[0] == "Bayt & Hikma"
    assert page_parts("<p>none</p>")[0] == ""


def web_source(folder, name="abc.html"):
    folder.mkdir(exist_ok=True)
    return replace(doc(folder, name, "text"), name="A page", url="https://example.org/a", fetched="2026-12-31")


def test_libraries_without_web_addresses_still_load(tmp_path):
    Library(tmp_path / "library").add(doc(tmp_path, "a.txt", "text"))
    [stored] = (tmp_path / "library").iterdir()
    data = json.loads(stored.read_text())
    del data["url"], data["fetched"]
    stored.write_text(json.dumps(data))
    assert [d.url for d in Library(tmp_path / "library").documents] == [""]


def test_removing_a_web_source_deletes_its_copy_and_no_other_file(tmp_path):
    library = Library(tmp_path / "library", web_folder=tmp_path / "web")
    inside, outside = web_source(tmp_path / "web"), web_source(tmp_path / "mine")
    for document in (inside, outside):
        library.add(document)
        library.remove(document.id)
    assert not Path(inside.path).exists() and Path(outside.path).exists()


def test_a_copy_that_is_read_again_keeps_its_address(tmp_path):
    library = Library(web_folder=tmp_path / "web")
    known = web_source(tmp_path / "web")
    library.add(known)
    Path(known.path).write_text("<p>read again</p>")
    library.add(read_document(Path(known.path)))
    [again] = library.documents
    assert (again.name, again.url, again.fetched) == ("A page", known.url, known.fetched)
