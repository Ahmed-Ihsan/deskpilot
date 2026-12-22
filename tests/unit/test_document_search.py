"""Finding passages by meaning, the vector store, and reading tables, office files and scans."""

import asyncio
import stat
import zipfile

import httpx
import pytest
from PIL import Image, ImageDraw
from test_documents import CONTENT, added, big, core, doc

from deskpilot.core.documents import Library, _scan_text
from deskpilot.core.tables import table_text, tables_in_layout
from deskpilot.core.vectors import VectorStore
from deskpilot.events import LibraryChanged, TextIntent
from deskpilot.models.gateway import OllamaGateway
from deskpilot.platform.read_documents import _without_running_lines, picture_of_page, read_document


def about_money(text):
    """A tiny "embedding model": money, or anything else, in two languages."""
    money = any(word in text.lower() for word in ("payment", "salary", "راتب", "نقود"))
    return [1.0, 0.1] if money else [0.1, 1.0]


# ---------------------------------------------------------------- the store

def test_vectors_survive_a_restart_privately_and_can_be_forgotten(tmp_path):
    path = tmp_path / "library" / "vectors.db"
    store = VectorStore(path, "m")
    store.put(["a", "b"], [[3.0, 4.0], [0.0, 2.0]])
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    again = VectorStore(path, "m")
    assert again.missing(["a", "c", "c"]) == ["c"]
    assert again.matrix(["a", "b"])[0].tolist() == pytest.approx([0.6, 0.8], abs=1e-3)
    assert VectorStore(path, "another model").missing(["a"]) == ["a"]
    again.keep_only(["b"])
    assert len(VectorStore(path, "m")) == 1


def test_the_library_writes_to_the_store_it_was_given(tmp_path):
    path = tmp_path / "vectors.db"
    library = Library(vectors=VectorStore(path))
    library.add(doc(tmp_path, "a.txt", "text"))
    library.add_vectors(library.without_vectors(), [[1.0]])
    assert len(VectorStore(path)) == 1


def test_a_damaged_store_starts_empty(tmp_path):
    path = tmp_path / "vectors.db"
    path.write_bytes(b"not a database, but long enough to be read as one" * 30)
    store = VectorStore(path)
    store.put(["a"], [[1.0]])
    assert len(VectorStore(path)) == 1


# ---------------------------------------------------------------- searching

async def test_large_libraries_are_searched_by_meaning(tmp_path):
    h = core()
    h.model.embedder = about_money
    (tmp_path / "big.txt").write_text(big(tmp_path).pages[0])
    (tmp_path / "pay.txt").write_text("The salary is paid on day 25.")
    await added(h, tmp_path / "big.txt", tmp_path / "pay.txt")
    await h.orch._studying
    assert h.orch._library.without_vectors() == []
    assert all(many for _, many in h.model.embedded) and h.model.calls == ["release_embedder"]
    await h.run(TextIntent("متى تصلني نقود؟ topic42", about_documents=True))
    asked = h.model.chat_messages[0][-1]["content"]
    assert "day 25" in asked and "topic42" in asked  # one by meaning, one by its exact word
    assert "complete" not in h.model.calls
    await h.run(TextIntent("and then?", about_documents=True))
    assert h.model.embedded[-1] == (2, False)  # alone, and with the question before


async def test_removed_documents_lose_their_vectors(tmp_path):
    h = core()
    h.model.embedder = about_money
    await added(h, CONTENT / "invoice.pdf", CONTENT / "retention-policy.pdf")
    await h.orch._studying
    before = len(h.orch._library._vectors)
    h.orch._library.remove(h.orch._library.documents[0].id)
    assert 0 < len(h.orch._library._vectors) < before


# ---------------------------------------------------------------- scans

@pytest.fixture
def scanned(tmp_path):
    pages = []
    for text in ("one", "two"):
        page = Image.new("RGB", (600, 800), "white")
        ImageDraw.Draw(page).text((50, 50), text, fill="black")
        pages.append(page)
    pages[0].save(tmp_path / "scan.pdf", save_all=True, append_images=pages[1:])
    return tmp_path / "scan.pdf"


async def test_scanned_pages_are_read_in_the_background_and_give_way_to_questions(scanned):
    h = core()
    h.model.embedder = about_money
    h.orch._picture_of_page = picture_of_page
    started, seen = asyncio.Event(), []

    async def reader(png):
        seen.append(png[:4])
        started.set()
        if len(seen) == 1:
            await asyncio.sleep(60)  # interrupted by the question
        return f"page number {len(seen)}"

    h.model.reader = reader
    await added(h, scanned)
    assert h.of(LibraryChanged)[-1].documents[0].scans_left == 2
    await started.wait()
    await h.run(TextIntent("what is in it?", about_documents=True))
    assert "still being read" in h.errors()[-1].message
    await asyncio.wait_for(h.orch._studying, 20)
    [document] = h.orch._library.documents
    assert document.pages == ("page number 2", "page number 3") and document.scans == ()
    assert seen == [b"\x89PNG"] * 3 and h.of(LibraryChanged)[-1].documents[0].scans_left == 0
    assert h.orch._library.without_vectors() == []


async def test_a_scan_whose_file_is_gone_does_not_go_on_forever(scanned):
    h = core()
    h.orch._picture_of_page = lambda path, page: picture_of_page(path.with_name("gone.pdf"), page)
    await added(h, scanned)
    await asyncio.wait_for(h.orch._studying, 20)
    assert h.orch._library.next_scan() is None


def test_tables_in_a_transcript_keep_their_column_names():
    text = _scan_text("# Bill\n| Item | Qty |\n|---|:-:|\n| Desk | 1 |\n| Arm | 3 |\n**Total below**")
    assert text == "# Bill\nItem: Desk | Qty: 1\nItem: Arm | Qty: 3\n\nTotal below"
    assert _scan_text(" EMPTY\n") == ""


# ---------------------------------------------------------------- tables and office files

def test_table_rows_carry_their_column_names():
    assert table_text([["Item", "Price"], ["Desk", "420"], ["", ""]]) == "Item: Desk | Price: 420"
    assert table_text([["Total", "5"], ["Tax", "1"]]) == "Total | 5\nTax | 1"  # no header
    assert table_text([]) == ""


def test_columns_are_found_by_their_place_even_with_an_empty_cell():
    page = ("Item              Qty     Price\n"
            "Desk               1     420.00\n"
            "Lamp                      12.50\n")
    assert tables_in_layout(page) == ["Item: Desk | Qty: 1 | Price: 420.00\nItem: Lamp | Price: 12.50"]
    assert tables_in_layout("Just a sentence.\nAnother one.\n") == []


def test_tables_of_a_pdf():
    text = read_document(CONTENT / "invoice.pdf").pages[0]
    assert "Item: Monitor arm | Qty: 3 | Unit price: 38.50 | Amount: 115.50" in text


def test_running_headers_and_page_numbers_are_dropped():
    pages = [f"ACME manual\nText of part {word}\nmore {word}\nPage {i} of 5" for i, word in enumerate("abcde", 1)]
    cleaned = _without_running_lines(pages)
    assert cleaned[2] == "Text of part c\nmore c"
    assert _without_running_lines(pages[:2]) == pages[:2]  # too few to tell


def test_excel_powerpoint_and_csv(tmp_path):
    x = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    with zipfile.ZipFile(tmp_path / "a.xlsx", "w") as archive:
        archive.writestr("xl/workbook.xml", f'<workbook {x}><sheets><sheet name="رواتب"/></sheets></workbook>')
        archive.writestr("xl/sharedStrings.xml", f"<sst {x}><si><t>Name</t></si><si><t>Pay</t></si><si><t>Ali</t></si></sst>")
        archive.writestr("xl/worksheets/sheet1.xml", f'''<worksheet {x}><sheetData>
            <row><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row>
            <row><c r="A2" t="s"><v>2</v></c><c r="C2"><v>900</v></c></row></sheetData></worksheet>''')
    sheet = read_document(tmp_path / "a.xlsx")
    assert sheet.pages == ("# رواتب\n\nName: Ali | Pay: 900",) and sheet.has_pages
    a = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    with zipfile.ZipFile(tmp_path / "a.pptx", "w") as archive:
        for n in (10, 2):
            archive.writestr(f"ppt/slides/slide{n}.xml", f"<s {a}><a:p><a:t>Slide {n}</a:t></a:p><a:p><a:t>body</a:t></a:p></s>")
    assert read_document(tmp_path / "a.pptx").pages == ("# Slide 2\n\nbody", "# Slide 10\n\nbody")
    (tmp_path / "a.csv").write_text("Name;Pay\nAli;900\n")
    assert read_document(tmp_path / "a.csv").pages == ("Name: Ali | Pay: 900",)


# ---------------------------------------------------------------- the model gateway

async def test_questions_are_embedded_on_the_cpu_and_books_on_the_gpu():
    import json

    bodies = []

    def answer(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"embeddings": [[1.0]] * len(bodies[-1]["input"])})

    async with OllamaGateway(transport=httpx.MockTransport(answer)) as gateway:
        assert await gateway.embed(["a"]) == [[1.0]]
        await gateway.embed(["a", "b"], many=True)
        await gateway.release_embedder()
    assert bodies[0]["model"] == "bge-m3" and bodies[0]["options"]["num_gpu"] == 0
    assert bodies[1]["options"]["num_gpu"] > 24 and bodies[2]["keep_alive"] == 0
