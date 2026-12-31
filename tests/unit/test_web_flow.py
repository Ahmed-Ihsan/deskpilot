"""From "search the web for ..." to a document that can be asked about."""

import asyncio
import json
from pathlib import Path

import pytest
from test_orchestrator import FakeModel, make

from deskpilot.core import orchestrator
from deskpilot.core.documents import DocumentError, Library
from deskpilot.core.ports import Fetched, Hit, SearchError
from deskpilot.core.web_sources import WebSources
from deskpilot.events import (
    AddSourcesIntent,
    AgentState,
    AgentTarget,
    AnswerSources,
    AudioIntent,
    LibraryChanged,
    NewChatIntent,
    SearchWebIntent,
    SetUpWebIntent,
    SourcesAdded,
    SourcesFound,
    StateChanged,
    StopIntent,
    TextIntent,
    UpdateWebIntent,
    WebSetupNeeded,
    WebStep,
)
from deskpilot.platform.read_documents import read_document

SITES = ("a", "b", "c")


class Web:
    """Search service and downloads. A site in ``broken`` refuses; ``gate`` holds back the site "b"."""

    def __init__(self, folder):
        self.folder, self.did, self.broken, self.gate = folder, [], (), None
        self.problem = None

    async def set_up(self):
        self.did.append("set_up")

    async def start(self):
        self.did.append("start")

    async def update(self):
        self.did.append("update")

    async def search(self, phrase):
        self.did.append(f"search {phrase}")
        if self.problem:
            raise self.problem
        return [Hit(f"Title {s}", f"https://{s}.org/x", s) for s in SITES], ("duckduckgo",)

    async def fetch(self, url):
        self.did.append(f"fetch {url}")
        site = url[8]
        if site == "b" and self.gate is not None:
            await self.gate.wait()
        if site in self.broken:
            raise DocumentError(f"{site}.org: refused / رفض")
        self.folder.mkdir(exist_ok=True)
        path = self.folder / f"{site}.html"
        path.write_text(f"<p>Payment records are kept for seven years, says {site}.</p>")
        return Fetched(path, f"Page {site}", url)


@pytest.fixture
def h(tmp_path):
    h = make(model=FakeModel(chunks=("Seven years [A].",)))
    h.model.words = json.dumps({"arabic": [], "english": ["records"], "best": [2]})
    h.web, h.saved = Web(tmp_path / "web"), []
    library = Library(tmp_path / "library", web_folder=tmp_path / "web")
    h.orch._library, h.orch._read_document = library, read_document
    h.orch._web = WebSources(h.web, h.web.fetch, ready=True, became_ready=lambda: h.saved.append(True))
    return h


async def searched(h, request="records"):
    await h.run(SearchWebIntent(request))
    return h.of(SourcesFound)[-1]


async def test_before_setup_nothing_runs(h):
    h.orch._web.ready = False
    await h.run(SearchWebIntent("records"))
    assert h.of(WebSetupNeeded) == [WebSetupNeeded("records")] and h.web.did == [] and h.model.calls == []
    await h.run(SetUpWebIntent("records"))
    assert h.web.did == ["set_up", "start", "search records"] and h.saved == [True]
    assert [step.kind for step in h.of(WebStep)][:2] == ["setup", "ready"] and h.of(SourcesFound)


async def test_a_failed_setup_stays_not_set_up(h):
    h.orch._web.ready = False
    async def fails():
        raise SearchError("no Podman / لا يوجد")
    h.web.set_up = fails
    await h.run(SetUpWebIntent("records"))
    assert "no Podman" in h.errors()[0].message and not h.orch._web.ready and h.saved == [] and h.of(SourcesFound) == []


async def test_sources_are_offered_and_nothing_is_fetched(h):
    found = await searched(h)
    assert [(s.title, s.ticked) for s in found.sources] == [("Title b", True), ("Title a", False), ("Title c", False)]
    assert WebStep("phrase", "records") in h.of(WebStep) and WebStep("refused", "duckduckgo") in h.of(WebStep)
    assert not any(step.startswith("fetch") for step in h.web.did) and h.states()[-1] is AgentState.IDLE


@pytest.mark.parametrize("about_documents", [False, True])
async def test_a_typed_request_starts_the_search_without_the_screen(h, about_documents):
    def no_screen():
        raise AssertionError("the screen was looked at")
    h.orch._screen.grab = no_screen
    await h.run(TextIntent("ابحث في الويب عن السجلات", about_documents=about_documents))
    assert h.of(SourcesFound)[0].request == "السجلات"


@pytest.mark.parametrize("about_documents", [False, True])
async def test_a_spoken_request_starts_the_search(h, about_documents):
    h.model.transcript = "Search the web for records."

    await h.run(AudioIntent(b"RIFFfake", about_documents=about_documents))
    assert h.of(SourcesFound)[0].request == "records"


async def test_other_companions_are_not_disturbed(h):
    words = "search the web for records"
    for intent in (TextIntent(words, agent=AgentTarget("claude", "haiku")), TextIntent(words, to_suhail=True),
                   TextIntent(words, project="/nowhere")):
        await h.run(intent)
    assert h.web.did == [] and h.of(SourcesFound) == []


async def test_only_ticked_sources_are_fetched_and_can_be_asked(h):
    await searched(h)
    await h.run(AddSourcesIntent((0, 2)))
    assert [step for step in h.web.did if "fetch" in step] == ["fetch https://b.org/x", "fetch https://c.org/x"]
    assert [d.name for d in h.of(LibraryChanged)[-1].documents] == ["Page b", "Page c"]
    assert h.of(SourcesAdded) == [SourcesAdded("records", 2, 0)]
    [first, _] = h.orch._library.documents
    assert first.url == "https://b.org/x" and len(first.fetched) == 10


async def test_numbers_that_were_not_offered_are_ignored(h):
    await h.run(AddSourcesIntent((0,)))
    await searched(h)
    await h.run(AddSourcesIntent((9, -1, 1, 1)))
    assert [step for step in h.web.did if "fetch" in step] == ["fetch https://a.org/x"]


async def test_one_failure_does_not_stop_the_others(h):
    h.web.broken = ("b",)
    await searched(h)
    await h.run(AddSourcesIntent((0, 1)))
    assert h.errors()[0].message.startswith("b.org") and h.of(SourcesAdded) == [SourcesAdded("records", 1, 1)]


async def test_stop_keeps_what_was_added(h):
    await searched(h)
    h.web.gate = asyncio.Event()
    await h.orch.handle(AddSourcesIntent((1, 0, 2)))
    async with asyncio.timeout(5):
        while "fetch https://b.org/x" not in h.web.did:
            await asyncio.sleep(0.01)
    await h.orch.handle(StopIntent())
    assert [d.name for d in h.of(LibraryChanged)[-1].documents] == ["Page a"] and h.states()[-1] is AgentState.IDLE
    assert "fetch https://c.org/x" not in h.web.did


async def test_a_copy_that_cannot_be_used_is_deleted(h):
    def unreadable(path):
        raise DocumentError("damaged / تالف")
    await searched(h)
    h.orch._read_document = unreadable
    await h.run(AddSourcesIntent((0,)))
    assert not list(h.web.folder.iterdir()) and h.of(SourcesAdded)[0].failed == 1


async def test_the_same_source_again_replaces_itself_and_survives_a_failure(h):
    await searched(h)
    await h.run(AddSourcesIntent((0,)))
    await h.run(AddSourcesIntent((0,)))
    assert len(h.orch._library.documents) == 1
    def unreadable(path):
        raise DocumentError("damaged / تالف")
    h.orch._read_document = unreadable
    await h.run(AddSourcesIntent((0,)))
    assert len(h.orch._library.documents) == 1 and Path(h.orch._library.documents[0].path).exists()


async def test_answers_link_to_the_page(h):
    await searched(h)
    await h.run(AddSourcesIntent((0,)))
    await h.run(TextIntent("how long?", about_documents=True))
    [answer] = h.of(AnswerSources)
    assert answer.sources == (("A", "Page b", None),)
    assert answer.links == (("A", "https://b.org/x", h.orch._library.documents[0].fetched),)


async def test_the_audit_log_has_sites_and_no_phrases(h):
    h.web.broken = ("a",)
    await searched(h)
    await h.run(AddSourcesIntent((0, 1)))
    assert h.audit.records == [{"event": "web_search", "results": 3}, {"event": "web_download", "site": "b.org", "ok": True},
                               {"event": "web_download", "site": "a.org", "ok": False}]


async def test_a_new_chat_forgets_the_offered_sources(h):
    await searched(h)
    await h.orch.handle(NewChatIntent())
    await h.run(AddSourcesIntent((0,)))
    assert not any("fetch" in step for step in h.web.did)


async def test_a_failing_search_is_told(h):
    h.web.problem = SearchError("did not answer / لم تجب")
    await h.run(SearchWebIntent("records"))
    assert "did not answer" in h.errors()[0].message and h.states()[-1] is AgentState.IDLE


async def test_an_update_tells_when_it_is_done(h):
    await h.run(UpdateWebIntent())
    assert h.web.did == ["update"] and [s.kind for s in h.of(WebStep)] == ["setup", "ready"]


async def test_a_search_that_does_not_begin_leaves_the_offered_list_usable(h):
    await searched(h)
    async def fails():
        raise SearchError("port taken / مشغول")
    h.web.start = fails
    await h.run(SearchWebIntent("other"))
    await h.run(AddSourcesIntent((0,)))
    assert h.of(SourcesAdded) == [SourcesAdded("records", 1, 0)]


async def test_a_list_that_is_gone_is_told(h):
    await h.run(AddSourcesIntent((0,)))
    assert "search again" in h.errors()[0].message


async def test_a_failure_names_the_site_and_not_the_copy(h):
    def damaged(path):
        raise DocumentError(f"{path.name}: damaged / تالف")
    await searched(h)
    h.orch._read_document = damaged
    await h.run(AddSourcesIntent((0,)))
    assert h.errors()[0].message == "b.org: damaged / تالف"


async def test_copies_stay_when_the_folder_is_behind_a_link(h, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "web").symlink_to(tmp_path / "elsewhere")
    await searched(h)
    await h.run(AddSourcesIntent((0,)))
    assert (tmp_path / "elsewhere" / "b.html").exists()


async def test_the_audit_log_also_has_what_did_not_finish(h):
    await searched(h)
    h.web.gate = asyncio.Event()
    await h.orch.handle(AddSourcesIntent((0,)))
    async with asyncio.timeout(5):
        while "fetch https://b.org/x" not in h.web.did:
            await asyncio.sleep(0.01)
    await h.orch.handle(StopIntent())
    h.web.problem = SearchError("did not answer / لم تجب")
    await h.run(SearchWebIntent("records"))
    events = [r for r in h.audit.records if r["event"].startswith("web")]
    assert events[1:] == [{"event": "web_download", "site": "b.org", "ok": False}, {"event": "web_search", "results": None}]


async def test_names_on_the_screen_do_not_reach_the_search(h, monkeypatch):
    heard = []
    async def transcribe(wav, names=()):
        heard.append(tuple(names))
        return "search the web for " + ("Secret-Client" if names else "records")
    h.model.transcribe = transcribe
    monkeypatch.setattr(orchestrator, "screen_names", lambda text: ("Secret-Client",))
    await h.run(AudioIntent(b"RIFFfake"))
    assert heard == [("Secret-Client",), ()] and h.of(SourcesFound)[0].request == "records"


async def test_a_page_title_loses_its_direction_marks(h):
    async def fetch(url):
        copy = await h.web.fetch(url)
        return Fetched(copy.path, "Page\u202e txt\u2069", copy.url)
    h.orch._web._fetch = fetch
    await searched(h)
    await h.run(AddSourcesIntent((0,)))
    assert h.orch._library.documents[0].name == "Page txt"


async def test_a_spoken_request_also_works_in_my_computer(h):
    h.model.transcript = "Search the web for records."
    await h.run(AudioIntent(b"RIFFfake", about_computer=True))
    assert h.of(SourcesFound)[0].request == "records"
