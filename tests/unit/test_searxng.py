"""SearXNG in a container of its own, reachable from this computer only."""

import asyncio
import json
import re
from urllib.parse import parse_qs

import httpx
import pytest

from deskpilot.core.ports import Hit, SearchError
from deskpilot.platform import searxng
from deskpilot.platform.searxng import SearxNG


class Box:
    """A computer with ``programs``; ``fails`` maps a container command to its error output."""

    def __init__(self, folder, programs=("podman", "docker"), fails=None, reply=None):
        self.calls, self.requests, self.fails = [], [], fails or {}
        self.reply = reply or {"results": [], "unresponsive_engines": []}
        self.healthy = True
        #: the image that is there, the one a download brings, and how many names the old one keeps
        self.image, self.newer, self.tags = "", "", 0
        self.searx = SearxNG(folder, 47801, run=self.run, transport=httpx.MockTransport(self.handle),
                             which=lambda name: f"/usr/bin/{name}" if name in programs else None)

    async def run(self, *argv):
        self.calls.append(argv)
        if argv[1] == "pull":
            self.image = self.newer or self.image
        if argv[1] == "image":
            tags = self.tags if argv[-1] == "old" else 1
            return (0, f"{self.image if argv[-1] == searxng.IMAGE else argv[-1]} {tags}\n") if self.image else (125, "no such image")
        return (125, self.fails[argv[1]]) if argv[1] in self.fails else (0, "")

    def handle(self, request):
        self.requests.append(request)
        if request.url.path == "/healthz":
            return httpx.Response(200 if self.healthy else 503)
        return self.reply if isinstance(self.reply, httpx.Response) else httpx.Response(200, json=self.reply)

    def did(self, command):
        return [call for call in self.calls if call[1] == command]


async def test_podman_comes_before_docker(tmp_path):
    for programs, used in ((("docker", "podman"), "podman"), (("docker",), "docker")):
        box = Box(tmp_path, programs)
        await box.searx.set_up()
        assert {call[0] for call in box.calls} == {f"/usr/bin/{used}"}


async def test_without_either_it_says_what_to_install(tmp_path):
    with pytest.raises(SearchError, match="Podman.* / .*Podman"):
        await Box(tmp_path, ()).searx.set_up()


async def test_the_port_is_open_on_this_computer_only(tmp_path):
    box = Box(tmp_path)
    await box.searx.start()
    [run] = box.did("run")
    assert "127.0.0.1:47801:8080" in run and f"{tmp_path / 'searxng'}:/etc/searxng:ro,Z" in run
    assert run[run.index("--name") + 1] == "deskpilot-searxng" and sum("8080" in part for part in run) == 1


async def test_settings_allow_json_and_have_a_random_secret(tmp_path):
    secrets = set()
    for name in ("a", "b"):
        await Box(tmp_path / name).searx.start()
        text = (tmp_path / name / "searxng/settings.yml").read_text()
        assert "formats: [html, json]" in text and "limiter: false" in text
        secrets.add(re.search('secret_key: "([0-9a-f]{64})"', text)[1])
        assert (tmp_path / name).stat().st_mode & 0o077 == 0
    assert len(secrets) == 2


async def test_start_never_pulls(tmp_path):
    box = Box(tmp_path)
    await box.searx.start()
    assert "--pull=never" in box.did("run")[0] and not box.did("pull")
    box = Box(tmp_path)
    await box.searx.set_up()
    assert len(box.did("pull")) == 1


async def test_starting_twice_runs_it_once_but_a_stopped_one_is_started_again(tmp_path):
    box = Box(tmp_path)
    await box.searx.start()
    await box.searx.start()
    assert len(box.did("run")) == 1
    box.healthy, health = False, box.handle
    def recovers(request):
        box.healthy = box.healthy or bool(len(box.did("run")) > 1)
        return health(request)
    box.searx._client = httpx.AsyncClient(base_url="http://127.0.0.1:47801", transport=httpx.MockTransport(recovers))
    await box.searx.start()
    assert len(box.did("run")) == 2


@pytest.mark.parametrize("output", ["Error: address already in use", "port is already allocated", "Couldn't listen on requested ports"])
async def test_a_taken_port_is_told_with_its_number(tmp_path, output):
    with pytest.raises(SearchError, match="47801"):
        await Box(tmp_path, fails={"run": output}).searx.start()


@pytest.mark.parametrize("output", [
    'Error: creating container storage: the container name "deskpilot-searxng" is already in use by 5f0. You have to remove it',
    'Conflict. The container name "/deskpilot-searxng" is already in use by container "5f0".'])
async def test_a_container_that_is_in_the_way_is_not_called_a_taken_port(tmp_path, output):
    with pytest.raises(SearchError, match="deskpilot-searxng") as error:
        await Box(tmp_path, fails={"run": output}).searx.start()
    assert "port" not in str(error.value)


async def test_a_deleted_download_asks_for_setup(tmp_path):
    with pytest.raises(SearchError, match="Update web search"):
        await Box(tmp_path, fails={"run": "Error: searxng: image not known"}).searx.start()


async def test_a_failed_download_is_told(tmp_path):
    with pytest.raises(SearchError, match="download"):
        await Box(tmp_path, fails={"pull": "no route"}).searx.set_up()


async def test_one_that_never_gets_ready_is_told_and_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(searxng, "READY_S", 0.05)
    box = Box(tmp_path)
    box.healthy = False
    with pytest.raises(SearchError):
        await box.searx.start()
    assert box.did("rm")[-1][-1] == "deskpilot-searxng"


async def test_close_stops_only_our_container_and_only_if_started(tmp_path):
    box = Box(tmp_path)
    await box.searx.close()
    assert box.calls == []
    box = Box(tmp_path)
    await box.searx.start()
    await box.searx.close()
    assert all(call[-1] == "deskpilot-searxng" for call in box.did("rm")) and box.did("rm")
    assert {call[1] for call in box.calls} == {"rm", "run"}


async def test_a_phrase_is_posted_and_results_are_read(tmp_path):
    box = Box(tmp_path, reply={"results": [{"title": "T", "url": "https://a.org", "content": "C"}, {"title": "no address"},
                                           {"url": "https://b.org", "title": None}, "junk"],
                               "unresponsive_engines": [["duckduckgo", "CAPTCHA"]]})
    hits, refused = await box.searx.search("قانون أوم")
    assert hits == [Hit("T", "https://a.org", "C"), Hit("https://b.org", "https://b.org", "")] and refused == ("duckduckgo",)
    [request] = box.requests
    assert request.method == "POST" and not request.url.query
    assert parse_qs(request.content.decode()) == {"q": ["قانون أوم"], "format": ["json"]}


async def test_all_engines_refusing_is_an_error_not_an_empty_result(tmp_path):
    refusing = {"results": [], "unresponsive_engines": [["google cse", "timeout"]]}
    with pytest.raises(SearchError, match="google cse"):
        await Box(tmp_path, reply=refusing).searx.search("x")
    assert await Box(tmp_path).searx.search("x") == ([], ())


@pytest.mark.parametrize("reply", [httpx.Response(403), httpx.Response(200, text="<html>"), httpx.Response(200, json=[1])])
async def test_an_unusable_reply_is_told(tmp_path, reply):
    with pytest.raises(SearchError):
        await Box(tmp_path, reply=reply).searx.search("x")


async def test_an_update_replaces_a_running_one(tmp_path):
    box = Box(tmp_path)
    await box.searx.start()
    await box.searx.update()
    assert [call[1] for call in box.calls][-3:] == ["pull", "rm", "run"]


async def test_an_update_removes_the_old_download_after_the_new_one_runs(tmp_path):
    box = Box(tmp_path)
    box.image, box.newer = "old", "new"
    await box.searx.start()
    await box.searx.update()
    assert [call[1:] for call in box.did("rmi")] == [("rmi", "old")]
    assert box.calls.index(box.did("rmi")[0]) > box.calls.index(box.did("run")[-1])


@pytest.mark.parametrize("image,newer,tags", [("old", "old", 0), ("", "new", 0), ("old", "new", 1)])
async def test_an_update_keeps_a_download_that_is_current_or_has_another_name(tmp_path, image, newer, tags):
    box = Box(tmp_path)
    box.image, box.newer, box.tags = image, newer, tags
    await box.searx.update()
    assert box.did("pull") and not box.did("rmi")


async def test_an_old_download_that_stays_does_not_fail_the_update(tmp_path):
    box = Box(tmp_path, fails={"rmi": "image is in use by a container"})
    box.image, box.newer = "old", "new"
    await box.searx.update()
    assert box.did("rmi")


async def test_what_a_crash_left_running_is_removed(tmp_path):
    box = Box(tmp_path)
    await box.searx.clean_up()
    assert [call[1] for call in box.calls] == ["rm"] and box.calls[0][-1] == "deskpilot-searxng"
    await Box(tmp_path, ()).searx.clean_up()  # neither Podman nor Docker: nothing to do


async def test_cleaning_up_never_removes_the_one_in_use(tmp_path):
    box = Box(tmp_path)
    await asyncio.gather(box.searx.start(), box.searx.clean_up())
    assert [call[1] for call in box.calls] == ["rm", "run"]
