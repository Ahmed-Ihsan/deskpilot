# Web sources Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** DeskPilot searches the web through SearXNG on this computer and adds the sources the user ticks to "My documents".

**Architecture:** `platform/searxng.py` runs the container, `platform/web_fetch.py` downloads one address safely,
`core/web_search.py` writes phrases, merges and ranks. The orchestrator joins them as stoppable tasks; downloads go through the
existing `read_document` and `Library`. The popup gets one new panel.

**Tech Stack:** Python 3.12+, httpx, Ollama JSON replies, PySide6, Podman or Docker. No new Python dependency.

**Spec:** docs/superpowers/specs/2026-12-31-web-sources-design.md

## Global Constraints
- Nothing is downloaded or searched before "Set up"; no source is opened or added without the user's tick.
- Phrases are written from the request alone: no documents, screen, notes or earlier chat.
- Only `http`/`https`, public addresses only; at most 5 redirects, 30 MB, 30 s a source; no cookies.
- `[web] port`, default 47801, bound to 127.0.0.1. Container name `deskpilot-searxng`; no other container is touched.
- At most 2 phrases a language, 8 sources shown, 3 ticked.
- User-Agent of downloads: `DeskPilot/<version> (+https://github.com/Ahmed-Ihsan/deskpilot)`.
- Titles, extracts and pages are data and shown as plain text. The audit log gets sites, never phrases.
- Every text in English and Arabic; Conventional Commits; work on `feat/web-sources`.

## Review Focus
- A public name that resolves to 192.168.x or 127.0.0.1, at first or after a redirect: refused, nothing requested (Task 2).
- A site that sends one byte a second: ends after 30 s in total, not per read (Task 2).
- All engines refuse: "the search engines did not answer", not "nothing found" (Task 3).
- The downloaded copy is touched and read again: it keeps its web address (Task 1).
- Stop during setup, search or the second of three downloads: ends IDLE, and what was already added stays (Task 5).

### Task 1: Pages and documents
**Files:** Modify `core/documents.py`, `platform/read_documents.py`; Test `tests/unit/test_documents.py`

**Produces:** `Document.url: str = ""`, `Document.fetched: str = ""` (ISO date); `page_title(html: str) -> str`;
`Library(folder, vectors, web_folder: Path | None = None)`

- [x] Failing tests:
  - `test_menus_and_forms_stay_out_of_web_pages`: from `<nav>Menu</nav><main><h1>Title</h1><p>Body</p></main><footer>Foot</footer>`
    the text has "# Title" and "Body", not "Menu" or "Foot"; an unclosed `<nav>` inside a closed `<div>` does not swallow what follows
  - `test_libraries_without_web_addresses_still_load`: a saved JSON without the new keys gives `url == ""`
  - `test_removing_a_web_source_deletes_its_copy_and_no_other_file`: the copy in `web_folder` is gone; a file outside it stays,
    even when its document has a `url`
  - `test_a_copy_that_is_read_again_keeps_its_address`: `Library.add` of the same id without `url` keeps `url`, `fetched` and `name`
- [x] Run `.venv/bin/pytest tests/unit/test_documents.py -q`: the new ones fail
- [x] Implement. Left out in `_Text`: script, style, nav, header, footer, aside, form, noscript, svg, button, select, template;
  but a `header` inside `article` or `main` stays, because it holds the title
- [x] Run again: all pass. Commit `feat(core): keep the web address of a document`

### Task 2: Safe download
**Files:** Create `platform/web_fetch.py`, `tests/unit/test_web_fetch.py`

**Produces:** `@dataclass(frozen=True) Fetched(path: Path, title: str, url: str)`;
`class WebFetcher(folder: Path, resolve=None, transport=None)` with `async fetch(url: str) -> Fetched` and `aclose()`.
Raises `DocumentError` with the reason in both languages. The file name is the first 12 hex digits of the address's sha256 plus
`.pdf` or `.html`; mode 0600.

- [x] Failing tests with a fake `resolve` and `httpx.MockTransport`:
  - `test_local_addresses_are_refused`, for 127.0.0.1, 10.0.0.1, 192.168.1.1, 169.254.1.1, ::1, fd00::1, `::ffff:127.0.0.1`, and
    a name of which only the second address is local; the transport saw no request
  - `test_a_redirect_to_a_local_address_is_refused`; `test_six_redirects_are_too_many`; `test_file_and_ftp_are_refused`
  - `test_the_checked_address_is_the_one_connected_to`: request host is the IP, `Host` and `sni_hostname` are the name
  - `test_more_than_30_mb_is_refused`, also without `Content-Length`; `test_a_trickling_site_ends_in_time` (limit injected as 0.1 s)
  - `test_pdf_is_known_by_its_content`: `%PDF-` with type `text/html` is saved as `.pdf`
  - `test_a_page_without_text_says_browser_or_login`: under 600 characters of text
  - `test_403_names_the_site`; after every failure the folder is empty
- [x] Run `.venv/bin/pytest tests/unit/test_web_fetch.py -q`: they fail
- [x] Implement. Connect to the checked IP by putting it into the URL, with `Host` and `extensions={"sni_hostname": name}`; new
  client state for each fetch, `trust_env=False`; one `asyncio.timeout` around the whole fetch
- [x] Run again: all pass. Commit `feat(platform): download a web page or PDF safely`

### Task 3: SearXNG
**Files:** Create `platform/searxng.py`, `tests/unit/test_searxng.py`; Modify `config.py`, `tests/unit/test_config.py`

**Produces:** `WebConfig(port: int = 47801)` as `Config.web`; `SearchError(RuntimeError)`;
`@dataclass(frozen=True) Hit(title, url, extract, position: int)`; `class SearxNG(folder: Path, port: int, run=None, transport=None)`
with `async set_up()`, `async start()`, `async search(phrase: str) -> tuple[list[Hit], tuple[str, ...]]` (hits, engines that
refused), `async update()`, `async close()`

- [x] Failing tests with a fake `run(*argv) -> (code, output)`:
  - `test_podman_comes_before_docker`; `test_without_either_it_says_what_to_install`
  - `test_the_port_is_open_on_this_computer_only`: argv has `127.0.0.1:47801:8080` and `<folder>:/etc/searxng:Z`
  - `test_settings_allow_json_and_have_a_random_secret`: file mode 0600; two folders get two secrets
  - `test_start_never_pulls`: argv has `--pull=never`
  - `test_a_taken_port_is_told_with_its_number`; `test_close_stops_only_our_container_and_only_if_started`
  - `test_refusing_engines_are_named`; `test_all_engines_refusing_is_an_error_not_an_empty_result`
  - `test_a_web_port_outside_1024_to_65535_is_refused`
- [x] Run both files: they fail
- [x] Implement. Image `docker.io/searxng/searxng:latest`; ready when `/healthz` answers, at most 30 s; requests by POST, so
  phrases do not stand in the container's log
- [x] Run again: all pass. Commit `feat(platform): run SearXNG on this computer`

### Task 4: Phrases and ranking
**Files:** Create `core/web_search.py`, `tests/unit/test_web_search.py`

**Consumes:** `Hit` (declared in `core/ports.py`, imported by Task 3), `ModelClient.complete`
**Produces:** `@dataclass(frozen=True) Source(title, url, site, extract, pdf: bool, ticked: bool)`;
`asks_for_web(text: str) -> str` (the request without "search the web for" / "ابحث في الويب عن", or "");
`async find_sources(request, model, search, tell_phrase) -> tuple[list[Source], tuple[str, ...]]`

- [x] Failing tests:
  - `test_what_counts_as_a_web_search`: both phrasings, also "ابحثي في الإنترنت عن" and "search the internet for", give the
    rest; "how do I search the web" gives ""
  - `test_the_model_gets_the_request_and_nothing_else`: one system and one user message, the latter equal to the request
  - `test_without_usable_phrases_the_request_itself_is_searched`
  - `test_phrases_are_searched_one_after_the_other`; `test_the_same_address_appears_once`, with and without `#part` or a final `/`
  - `test_videos_and_social_media_are_left_out`: youtube, youtu.be, facebook, instagram, tiktok, x, twitter, pinterest, reddit
  - `test_invented_numbers_are_ignored`: ranking `[99, 2]` ticks only the second; `test_failed_ranking_ticks_nothing`
  - `test_ticked_sources_come_first_and_eight_are_shown`
- [x] Run `.venv/bin/pytest tests/unit/test_web_search.py -q`: they fail
- [x] Implement. Merge by taking turns between phrases; the phrase and ranking prompts are those of the trial, without "unrelated"
- [x] Run again: all pass. Commit `feat(core): find web sources for a request`

### Task 5: The flow
**Files:** Modify `events.py`, `core/orchestrator.py`, `profile.py`, `app.py`; Create `tests/unit/test_web_flow.py`

**Consumes:** Tasks 1 to 4
**Produces:** intents `SetUpWebIntent()`, `SearchWebIntent(request)`, `AddSourcesIntent(numbers: tuple[int, ...])`,
`UpdateWebIntent()`; events `WebSetupNeeded(request)`, `WebStep(kind: Literal["setup", "phrase", "search", "refused", "fetch"], what)`,
`SourcesFound(request, sources)`, `SourcesAdded(request, added: int, failed: int)`; `AnswerSources.links: tuple[tuple[str, str, str], ...] = ()`
(letter, address, date); `Profile.web: bool = False`

- [x] Failing tests:
  - `test_before_setup_nothing_runs`: `SearchWebIntent` gives `WebSetupNeeded`, and neither container nor search was called
  - `test_a_spoken_or_typed_request_starts_the_search`, but not with an outside agent, a project or Suhail chosen
  - `test_only_ticked_sources_are_fetched`; `test_numbers_that_were_not_offered_are_ignored`
  - `test_one_failure_does_not_stop_the_others`; `test_stop_keeps_what_was_added` (Stop during the second of three)
  - `test_answers_link_to_the_page`; `test_the_audit_log_has_sites_and_no_phrases`
  - `test_a_new_chat_forgets_the_offered_sources`; `test_quitting_stops_the_container`
- [x] Run `.venv/bin/pytest tests/unit/test_web_flow.py -q`: they fail
- [x] Implement as tasks of `_start_task`, so Stop works
- [x] Run again, with `tests/unit/test_orchestrator.py`: all pass. Commit `feat(core): add web sources to the documents`

### Task 6: The window
**Files:** Create `ui/widgets/sources_panel.py`, `tests/unit/test_sources_panel.py`; Modify `ui/popup.py`, `ui/strings.py`,
`ui/widgets/documents_panel.py`, `ui/widgets/conversation.py`

**Consumes:** intents and events of Task 5
**Produces:** `SourcesPanel` with `show_setup(request)`, `show_sources(sources)`, signals `setup_wanted`, `chosen(tuple)`, `cancelled`

- [x] Failing tests:
  - `test_the_setup_card_says_what_leaves_the_computer`, in both languages; its button sends `SetUpWebIntent`
  - `test_the_web_button_searches_what_is_typed`; with an empty field it puts "ابحث في الويب عن " there
  - `test_titles_are_plain_text`: `<b>x</b>` is shown as written
  - `test_nothing_ticked_cannot_be_added`; `test_adding_opens_my_documents_and_offers_the_question`
  - `test_a_web_source_under_an_answer_opens_its_page`, only http and https; a file source is no link
  - `test_the_panel_fits_at_200_percent_text`
- [x] Run `QT_QPA_PLATFORM=offscreen .venv/bin/pytest tests/unit/test_sources_panel.py -q`: they fail
- [x] Implement in the style of `DocumentsPanel`; "Update web search" in the settings menu shows only after setup
- [x] Run again, with `test_popup.py`, `test_conversation.py` and `test_text_size.py`: all pass. Commit `feat(ui): search the web for sources`

### Task 7: Check and tell
**Files:** Modify `README.md`, `CHANGELOG.md`, `docs/HLD.md` (S6 and "Local-first"); Create `scripts/web_check.py`

- [x] All tests pass
- [x] `scripts/web_check.py`: the 10 requests of the trial through the real code, half a minute apart in groups of two; at least 7
  give a source that enters a temporary library. Wikipedia is among the pages read; if it still refuses, say so in the README
- [ ] Pictures of the setup card and the list, Arabic and English (done); then the real window on GNOME with the user
- [x] README: what leaves the computer, setup, limits. S6 and "Local-first" name the exception
- [x] Commit `docs: describe web sources and their exception to local-only`
