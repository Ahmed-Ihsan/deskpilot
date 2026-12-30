"""The first start: which models fit, fetching the engine safely, downloads, and the window that shows it."""

import asyncio
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

import httpx
import pytest

from deskpilot.core.specialties import read_pack
from deskpilot.profile import Profile
from deskpilot.setup import engine as engine_module
from deskpilot.setup.engine import Engine, SetupError, asset_name, pick_asset
from deskpilot.setup.installer import Installer, Part
from deskpilot.setup.plan import GB, Machine, enough_space, hears_speech, look_at_machine, make_plan
from deskpilot.ui.setup_window import OTHER, SetupWindow

ROOMY = Machine(16, 500)

# ---------------------------------------------------------------- the plan


@pytest.mark.parametrize("memory,model,voice", [
    (4, "qwen3.5:2b", "qwen3.5:2b"), (7.7, "gemma4:e2b", "gemma4:e2b"), (15.6, "gemma4:e4b", "gemma4:e4b"),
    (32, "qwen3.5:9b", "gemma4:e4b"),
])
def test_the_models_fit_the_memory(memory, model, voice):
    plan = make_plan(Machine(memory, 500), "translategemma:4b")
    assert (plan.model, plan.voice_model) == (model, voice) and bool(plan.special) == (memory > 14)
    assert hears_speech(voice) == (memory > 7)


def test_who_has_the_large_models_keeps_them():
    assert make_plan(ROOMY, installed=["qwen3.5:9b", "gemma4:e4b"]).model == "qwen3.5:9b"
    assert make_plan(ROOMY, installed=["qwen3.5:9b"]).model == "gemma4:e4b"


def test_space_counts_only_what_is_missing():
    tight = Machine(16, 8)
    assert not enough_space(tight, ["gemma4:e4b"]) and enough_space(tight, ["gemma4:e4b", "bge-m3"], ["gemma4:e4b", "bge-m3:latest"])
    here = look_at_machine()
    assert here.memory_gb > 0.5 and here.free_gb > 0


# ---------------------------------------------------------------- the engine

def archive(name: str, files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    if name.endswith(".zip"):
        with zipfile.ZipFile(out, "w") as packed:
            for path, data in files.items():
                packed.writestr(path, data)
    else:
        with tarfile.open(fileobj=out, mode="w:gz") as packed:
            for path, data in files.items():
                info = tarfile.TarInfo(path)
                info.size = len(data)
                packed.addfile(info, io.BytesIO(data))
    return out.getvalue()


def web(name: str, data: bytes, digest: str | None = None, host: str = "https://github.com/ollama/ollama/releases/download/v1/"):
    digest = digest or hashlib.sha256(data).hexdigest()
    release = {"assets": [{"name": name, "browser_download_url": host + name, "size": len(data), "digest": f"sha256:{digest}"}]}

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "127.0.0.1":
            raise httpx.ConnectError("no engine")
        return httpx.Response(200, json=release) if request.url.host == "api.github.com" else httpx.Response(200, content=data)

    return httpx.MockTransport(answer)


@pytest.fixture(params=["ollama-darwin.tgz", "ollama-windows-amd64.zip"])
def packed(request, monkeypatch):
    monkeypatch.setattr(engine_module, "asset_name", lambda: request.param)
    return request.param


async def test_the_official_file_is_checked_and_unpacked(tmp_path, packed):
    program = "ollama.exe" if packed.endswith("zip") else "ollama"
    engine, seen = Engine(tmp_path, transport=web(packed, archive(packed, {program: b"program", "lib/a.so": b"x"}))), []
    await engine.fetch(lambda done, total: seen.append((done, total)))
    assert (tmp_path / "engine" / program).read_bytes() == b"program" and seen[-1][0] == seen[-1][1]
    assert [entry.name for entry in tmp_path.iterdir()] == ["engine"]  # nothing else is left behind
    await engine.aclose()


async def test_a_file_that_was_changed_is_never_unpacked(tmp_path, packed):
    engine = Engine(tmp_path, transport=web(packed, archive(packed, {"ollama": b"evil"}), digest="0" * 64))
    with pytest.raises(SetupError) as failed:
        await engine.fetch(lambda *_: None)
    assert failed.value.kind == "engine_check" and list(tmp_path.iterdir()) == []


async def test_nothing_is_written_outside_the_folder(tmp_path, packed):
    engine = Engine(tmp_path / "state", transport=web(packed, archive(packed, {"../../evil": b"x"})))
    with pytest.raises(SetupError) as failed:
        await engine.fetch(lambda *_: None)
    assert failed.value.kind == "engine_check" and not (tmp_path / "evil").exists() and not (tmp_path.parent / "evil").exists()


def test_only_files_of_the_official_releases_are_taken():
    item = {"name": "a.tgz", "size": 1, "digest": "sha256:ab"}
    good = {**item, "browser_download_url": "https://github.com/ollama/ollama/releases/download/v1/a.tgz"}
    assert pick_asset({"assets": [good]}, "a.tgz").sha256 == "ab"
    for bad in ({**item, "browser_download_url": "https://evil.example/a.tgz"}, {**good, "digest": None}, {**good, "name": "b"}):
        assert pick_asset({"assets": [bad]}, "a.tgz") is None
    assert asset_name("darwin", "arm64") == "ollama-darwin.tgz" and asset_name("linux", "x86_64") is None
    assert asset_name("win32", "AMD64") == "ollama-windows-amd64.zip" and asset_name("win32", "ARM64").endswith("arm64.zip")


async def test_an_engine_on_the_computer_is_started_on_loopback_only(tmp_path, monkeypatch):
    up, started = {"now": False}, []

    class Process:
        def __init__(self, argv, env, **_):
            started.append((argv, env["OLLAMA_HOST"]))
            up["now"] = True

        def poll(self):
            return None

        def terminate(self):
            started.append("ended")

        def wait(self, seconds):
            return 0

    def answer(request):
        if not up["now"]:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"version": "1"})

    monkeypatch.setattr(engine_module.subprocess, "Popen", Process)
    monkeypatch.setattr(Engine, "program", lambda self: Path("/x/ollama"))
    engine = Engine(tmp_path, transport=httpx.MockTransport(answer))
    assert await engine.start() and await engine.start()
    await engine.aclose()
    assert started == [(["/x/ollama", "serve"], "127.0.0.1:11434"), "ended"]


def pulling(*lines: dict, status: int = 200):
    return httpx.MockTransport(lambda _: httpx.Response(status, text="\n".join(map(json.dumps, lines))))


async def test_a_download_adds_up_its_layers(tmp_path):
    engine = Engine(tmp_path, transport=pulling(
        {"status": "pulling manifest"}, {"digest": "a", "total": 10, "completed": 4}, {"digest": "b", "total": 5},
        {"digest": "a", "total": 10, "completed": 10}, {"digest": "b", "total": 5, "completed": 5}, {"status": "success"}))
    assert [step async for step in engine.pull("m")] == [(4, 10), (4, 15), (10, 15), (15, 15)]


@pytest.mark.parametrize("transport,kind", [
    (pulling({"error": "file does not exist"}), "model"), (pulling({"digest": "a", "total": 9, "completed": 3}), "network"),
    (pulling(status=500), "model"),
])
async def test_a_failed_download_says_why(tmp_path, transport, kind):
    with pytest.raises(SetupError) as failed:
        [step async for step in Engine(tmp_path, transport=transport).pull("m")]
    assert failed.value.kind == kind


# ---------------------------------------------------------------- all of it

class FakeEngine:
    def __init__(self, there=True, installed=(), fetch=None, fail=()):
        self.there, self.have, self._fetch, self.fail = there, list(installed), fetch, dict(fail)
        self.pulled = []

    async def start(self):
        return self.there

    async def installed(self):
        return self.have

    async def fetch(self, progress):
        if self._fetch:
            raise SetupError(self._fetch)
        progress(5, 10)
        self.there = True

    async def pull(self, model):
        self.pulled.append(model)
        yield 1, 2
        if model in self.fail:
            raise SetupError(self.fail[model])
        yield 2, 2

    async def aclose(self):
        return None


async def test_everything_missing_is_brought_in_order():
    engine, told = FakeEngine(there=False, installed=["bge-m3:latest"]), []
    installer = Installer(engine, make_plan(ROOMY, "translategemma:4b"), ROOMY, lambda parts: told.append(1), lambda kind: None)
    await installer.run()
    assert engine.pulled == ["gemma4:e4b", "translategemma:4b"] and all(part.ready for part in installer.parts) and told


async def test_a_second_try_goes_on_and_the_special_model_is_optional():
    engine = FakeEngine(fail={"gemma4:e4b": "network", "translategemma:4b": "model"})
    installer = Installer(engine, make_plan(ROOMY, "translategemma:4b"), ROOMY, lambda parts: None, lambda kind: None)
    with pytest.raises(SetupError) as failed:
        await installer.run()
    assert failed.value.kind == "network"
    engine.fail.pop("gemma4:e4b")
    await installer.run()
    assert "bge-m3" in engine.pulled


async def test_too_little_space_is_said_before_anything_is_downloaded():
    engine = FakeEngine()
    with pytest.raises(SetupError) as failed:
        await Installer(engine, make_plan(ROOMY), Machine(16, 3), lambda parts: None, lambda kind: None).run()
    assert failed.value.kind == "disk" and engine.pulled == []


async def test_if_the_engine_has_to_be_installed_by_hand_the_setup_goes_on_by_itself(monkeypatch):
    monkeypatch.setattr("deskpilot.setup.installer._LOOK_AGAIN_S", 0.001)
    engine, waiting = FakeEngine(there=False, fetch="engine_page"), []
    task = asyncio.create_task(Installer(engine, make_plan(ROOMY), ROOMY, lambda parts: None, waiting.append).run())
    await asyncio.sleep(0.02)
    assert waiting == ["engine_page"] and not task.done()
    engine.there = True
    await task
    assert waiting == ["engine_page", ""]


# ---------------------------------------------------------------- the window

def shown(profile=None, language="ar", page="who"):
    window = SetupWindow(profile or Profile(), language, ROOMY, lambda p: make_plan(ROOMY, p.pack.special_model), (), page)
    window.asked, window.done = [], []
    window.prepare_wanted.connect(lambda *choice: window.asked.append(choice))
    window.pack_wanted.connect(window.asked.append)
    window.finished.connect(window.done.append)
    window.show()
    return window


def test_from_the_first_question_to_the_start():
    window = shown()
    window.companions["leo"].click()
    window.addresses["m"].click()
    assert window.page == "who" and window.companions["leo"].isChecked() and window.addresses["m"].isChecked()
    window._forward["who"].click()
    assert window.page == "what" and not window._what_next.isEnabled()  # something has to be chosen
    window.specialties["writing"].click()
    window._what_next.click()
    assert window.page == "prepare" and "\u206811\u2069 GB" in window._facts.text() and "special" in window._rows
    window._go.click()
    [(profile, words)] = window.asked
    assert (profile.companion, profile.address, profile.specialty, words) == ("leo", "m", "writing", "")
    window.show_parts([Part("engine", ready=True), Part("model", "gemma4:e4b", 3 * GB, 6 * GB)])
    assert window._bar.value() == 500 and "3.0" in window._rows["model"].text()
    window.show_ready()
    window._forward["ready"].click()
    assert window.done[0].ready and window.done[0].specialty == "writing"
    window.close()


def test_the_language_changes_at_once():
    window = shown()
    window._language_button.click()
    assert window.profile.language == "en" and window._language_button.text() == "العربية"
    window.close()


def test_another_trade_is_described_then_shown_before_it_is_used():
    window = shown()
    window.go_to("what")
    window.specialties[OTHER].click()
    assert not window._what_next.isEnabled()
    window.other_field.setText("I am a pharmacist")
    window._describe("I am a pharmacist")
    window._what_next.click()
    window._go.click()
    assert window.asked[0][1] == "I am a pharmacist"
    window.ask_about_pack("I am a pharmacist")
    assert window.asked[1] == "I am a pharmacist" and not window._pack_build.isEnabled() and window._pack_accept.isHidden()
    window.show_pack(None)
    assert window._pack_build.isEnabled() and window._pack_accept.isHidden()
    from test_specialties import PACK

    window.show_pack(read_pack(json.dumps(PACK)))
    assert "ما التحذيرات" in window._pack_actions.text() and not window._pack_accept.isHidden()
    window._pack_accept.click()
    assert window.page == "ready" and window.profile.pack.custom
    window.close()


@pytest.mark.parametrize("kind", ["network", "disk", "engine_start", "engine_check", "engine_page", "model"])
def test_every_problem_has_words_and_a_way_on(kind):
    window = shown(page="prepare")
    window._prepare()
    window.show_problem(kind, "12")
    assert window._alarm.text() and (window._go.isVisible() != (kind == "engine_page"))
    assert window._page_button.isVisible() == (kind == "engine_page")
    window.show_problem("")
    assert window._alarm.isHidden()
    window.close()


# ---------------------------------------------------------------- the whole first start

@pytest.fixture
def first_start(monkeypatch, tmp_path):
    """Starts the app where nothing was chosen or downloaded yet."""
    from test_orchestrator import FakeModel

    from deskpilot import app as app_module
    from deskpilot.config import Config

    for name in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR"):
        monkeypatch.setenv(name, str(tmp_path / name))
        (tmp_path / name).mkdir()
    import deskpilot.platform.desktop as desktop_package
    from test_desktop import Access, Front

    monkeypatch.setattr(app_module, "SYSTEM", "darwin")
    monkeypatch.setattr(desktop_package, "front_app", Front)
    monkeypatch.setattr(desktop_package, "screen_access", lambda state: Access())
    monkeypatch.setattr("deskpilot.setup.plan.look_at_machine", lambda: ROOMY)
    model, engine, used = FakeModel(), FakeEngine(), []

    async def nothing():
        return None

    model.health = model.aclose = nothing
    model.use_models = lambda *names: used.append(names)
    monkeypatch.setattr("deskpilot.headless.make_gateway", lambda cfg: model)
    monkeypatch.setattr("deskpilot.setup.engine.Engine", lambda *_: engine)

    async def start():
        app = app_module.DeskPilotApp(Config())
        running = asyncio.create_task(app.run())
        await until(lambda: getattr(app, "_setup_window", None) is not None)
        return app, running, engine, used

    return start


async def until(ready):
    async with asyncio.timeout(10):
        while not ready():
            await asyncio.sleep(0.005)


async def test_the_first_start_of_the_app(first_start):
    app, running, engine, used = await first_start()
    window = app._setup_window
    assert app.popup is None
    app.toggle()  # the shortcut does nothing yet
    window.companions["leo"].click()
    window.go_to("what")
    window.specialties["study"].click()
    window.go_to("prepare")
    window._go.click()
    await until(lambda: window.page == "ready")
    window._forward["ready"].click()
    await until(lambda: app.popup is not None and app.popup.isVisible())
    assert engine.pulled == ["gemma4:e4b", "bge-m3"] and used[-1] == ("gemma4:e4b", "gemma4:e4b")
    assert app.popup.companion.who == "leo" and app.orch.companion == "m" and "student" in app.orch.persona

    app.popup.pack_chosen.emit("tech")
    assert app.popup.companion.outfit == "headset" and app.profiles.load().specialty == "tech"
    first = app.popup
    app._open_setup("who")
    await until(lambda: app._setup_window is not None)
    app._setup_window.companions["luna"].click()
    app._setup_window._finish()
    await until(lambda: app._setup_window is None)
    assert app.popup is not first and app.popup.isVisible() and app.popup.companion.who == "luna"
    app._quit.set()
    assert await running == 0
    assert app.profiles.load().ready


async def test_closing_the_first_start_early_keeps_what_was_chosen(first_start):
    app, running, engine, _ = await first_start()
    app._setup_window.companions["leo"].click()
    app._setup_window.addresses["m"].click()
    app._setup_window.close()
    await until(lambda: app.popup is not None and app.popup.isVisible())
    assert app.popup.companion.who == "leo" and app.orch.address == "m" and engine.pulled == []
    saved = app.profiles.load()
    assert (saved.companion, saved.address, saved.ready) == ("leo", "m", False)  # the models are still to be prepared
    app._quit.set()
    assert await running == 0


async def test_closing_the_first_start_untouched_saves_nothing(first_start):
    app, running, *_ = await first_start()
    app._setup_window.close()
    await until(lambda: app.popup is not None and app.popup.isVisible())
    assert app.profiles.load() == Profile()  # the language still follows the computer
    app._quit.set()
    assert await running == 0


# ---------------------------------------------------------------- the packaged program

def test_the_packaged_program_reads_a_pdf_by_calling_itself(monkeypatch, tmp_path):
    import subprocess
    import sys

    from deskpilot.core.documents import DocumentError
    from deskpilot.platform import read_documents

    start = str(Path(__file__).parents[2] / "packaging/start.py")
    calls = []

    def run(argv, **kwargs):  # what the operating system would do with the packaged file
        calls.append(argv)
        source = f"import sys, runpy; sys.argv = {[start, *argv[1:]]!r}; runpy.run_path({start!r}, run_name='__main__')"
        # The package carries its libraries; conda's Python would mix its own with the system's (see _run_pdfium).
        kwargs["env"] = {**kwargs["env"], "LD_LIBRARY_PATH": str(Path(sys.base_prefix) / "lib")}
        return real([sys.executable, "-c", source], **kwargs)

    real = subprocess.run
    monkeypatch.setattr(read_documents.subprocess, "run", run)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    from PySide6.QtGui import QPainter, QPdfWriter

    path = tmp_path / "lecture.pdf"
    writer = QPdfWriter(str(path))
    painter = QPainter(writer)
    painter.drawText(400, 400, "Photosynthesis")
    painter.end()
    assert b"Photosynthesis" in read_documents._run_pdfium("text", str(path))
    assert read_documents.picture_of_page(path, 0).startswith(b"\x89PNG") and calls[0][1] == read_documents.READ_PDF
    path.write_bytes(b"not a pdf")
    with pytest.raises(DocumentError):
        read_documents._run_pdfium("text", str(path))
