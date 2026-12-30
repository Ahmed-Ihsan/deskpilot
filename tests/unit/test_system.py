"""This computer's readings: how they are taken, judged, explained and shown."""

import asyncio
from dataclasses import replace

import pytest
from PySide6.QtWidgets import QApplication
from test_orchestrator import FakeModel, make

from deskpilot.core.system_status import (
    GIB,
    AppUse,
    Disk,
    Gpu,
    SystemStatus,
    asks_about_computer,
    build_system_messages,
    describe,
    findings,
)
from deskpilot.events import (
    AnswerDone,
    EventBus,
    ScreenContext,
    SystemReading,
    TextIntent,
    WatchComputerIntent,
)
from deskpilot.platform import linux_system
from deskpilot.platform.linux_system import LinuxSystemMonitor
from deskpilot.ui.popup import Popup

CALM = SystemStatus(
    cpu=5, cpu_name="Test CPU", threads=8, memory_used=8 * GIB, memory_total=32 * GIB, swap_used=7 * GIB,
    swap_total=8 * GIB, cpu_heat=50, gpu=Gpu("RTX", used=3, vram_used=GIB, vram_total=8 * GIB, heat=45),
    disks=(Disk("/", 300 * GIB, 900 * GIB),), battery=80, charging=False,
    apps=(AppUse("blender", 4, 3 * GIB), AppUse("chrome", 1, 2 * GIB)))


# ---------------------------------------------------------------- judging

def kinds(status):
    return [(f.kind, f.level) for f in findings(status)]


def test_a_calm_computer_has_no_findings_even_with_full_swap():
    assert kinds(CALM) == [] and "UNDER STRAIN: nothing" in describe(CALM)


@pytest.mark.parametrize("change,expected", [
    ({"memory_used": 28 * GIB}, ("memory", "warn")), ({"memory_used": 31 * GIB}, ("memory", "bad")),
    ({"memory_wait": 25}, ("swap", "bad")), ({"cpu": 97}, ("cpu", "bad")), ({"cpu_heat": 94}, ("cpu_heat", "warn")),
    ({"disks": (Disk("/", 880 * GIB, 900 * GIB),)}, ("disk", "bad")), ({"battery": 9}, ("battery", "bad")),
])
def test_each_strain_is_found(change, expected):
    assert kinds(replace(CALM, **change)) == [expected]


def test_the_worst_comes_first_and_names_the_program():
    found = findings(replace(CALM, cpu_heat=94, memory_used=31 * GIB, apps=(AppUse("blender", 4, 9 * GIB),)))
    assert [f.level for f in found] == ["bad", "warn"] and found[0].cause == "blender"


def test_a_program_with_a_small_share_is_not_blamed():
    [heat] = findings(replace(CALM, cpu_heat=95))
    assert heat.cause == ""


def test_a_sleeping_card_and_a_charging_battery_are_no_problem():
    assert kinds(replace(CALM, gpu=Gpu("RTX", asleep=True), battery=5, charging=True)) == []


@pytest.mark.parametrize("text,expected", [
    ("لماذا جهازي بطيء؟", True), ("why is my laptop hot?", True), ("how much of my RAM is used", True),
    ("What is web-03's CPU usage?", False), ("ما نسبة المعالج في هذه اللوحة؟", False), ("my computer science homework", False),
])
def test_only_questions_about_this_computer_are_taken(text, expected):
    assert asks_about_computer(text) is expected


def test_the_model_gets_the_numbers_and_the_language():
    sent = build_system_messages("كم الرام؟", CALM)[-1]["content"]
    assert "used 8.0 GB (25%), free 24.0 GB, total 32.0 GB" in sent and sent.endswith("(أجب بالعربية)")


# ---------------------------------------------------------------- reading

def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def process(ticks, own_pages, comm="app", cmdline="app\0"):
    fields = ["S", *["0"] * 10, str(ticks), "0", *["0"] * 6, "500"]
    return {"stat": f"1 ({comm}) " + " ".join(fields), "statm": f"0 {own_pages} 0 0", "comm": comm, "cmdline": cmdline}


@pytest.fixture
def machine(tmp_path, monkeypatch):
    monkeypatch.setattr(linux_system.shutil, "which", lambda _name: None)
    monkeypatch.setattr(linux_system, "_FIRST_LOOK_S", 0)
    proc, sys = tmp_path / "proc", tmp_path / "sys"

    def put(pid, **kw):
        write(proc / str(pid), process(**kw))

    write(proc, {
        "stat": "cpu 100 0 0 900 0 0 0 0 0 0\n", "uptime": "7200.0 1", "cpuinfo": "model name\t: Intel(R) Core(TM) i7\n",
        "meminfo": "MemTotal: 1000 kB\nMemAvailable: 250 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n", "mounts": "",
        "net/dev": "h\nh\n eth0: 0 0 0 0 0 0 0 0 0 0\n lo: 9 0 0 0 0 0 0 0 9 0\n",
        "pressure/memory": "some avg10=0 avg60=12.5 avg300=0 total=1\n"})
    write(sys / "class/hwmon/hwmon0", {"name": "coretemp", "temp1_input": "61000", "temp2_input": "58000"})
    write(sys / "class/power_supply/BAT0", {"capacity": "42", "status": "Discharging"})
    put(10, ticks=0, own_pages=100)
    put(11, ticks=0, own_pages=50)
    put(12, ticks=0, own_pages=1, comm="python3", cmdline="python3\0-m\0myserver\0--password=hunter2\0")
    return LinuxSystemMonitor(proc, sys), proc, put


async def test_processor_shares_are_taken_between_two_readings(machine):
    monitor, proc, put = machine
    await monitor.read()
    write(proc, {"stat": "cpu 150 0 0 950 0 0 0 0 0 0\n"})  # half of the time was busy
    put(10, ticks=20, own_pages=100)
    put(11, ticks=10, own_pages=50)
    status = await monitor.read()
    assert status.cpu == 50 and status.memory == 75 and status.cpu_heat == 61 and status.memory_wait == 12.5
    assert (status.battery, status.charging, status.gpu, status.cpu_name) == (42, False, None, "Intel Core i7")
    app = next(a for a in status.apps if a.name == "app")
    assert app.cpu == 30 and app.memory == 150 * linux_system._PAGE  # both processes together


async def test_arguments_are_never_part_of_a_name(machine):
    status = await machine[0].read()
    assert "python3 (myserver)" in [a.name for a in status.apps]
    assert "hunter2" not in str(status) + describe(status)


async def test_a_reused_process_id_does_not_count_as_work(machine):
    monitor, proc, put = machine
    await monitor.read()
    write(proc, {"stat": "cpu 200 0 0 900 0 0 0 0 0 0\n"})
    files = process(ticks=90, own_pages=1, comm="new")
    write(proc / "10", {**files, "stat": files["stat"].replace(" 500", " 777")})
    status = await monitor.read()
    assert next(a for a in status.apps if a.name == "new").cpu == 0


async def test_a_powered_down_card_is_not_woken(machine, tmp_path, monkeypatch):
    monkeypatch.setattr(linux_system.shutil, "which", lambda _name: "/usr/bin/nvidia-smi")

    async def never(_query):
        raise AssertionError("nvidia-smi would wake the card")

    monkeypatch.setattr(linux_system, "_nvidia", never)
    write(tmp_path / "sys/bus/pci/devices/0", {"vendor": "0x10de", "class": "0x030000", "power/runtime_status": "suspended"})
    assert (await machine[0].read()).gpu.asleep


# ---------------------------------------------------------------- in the core

class FakeSystem:
    def __init__(self, fail_first=False):
        self.reads = 0
        self.fail_first = fail_first

    async def read(self):
        self.reads += 1
        if self.fail_first and self.reads == 1:
            raise OSError("gone")
        return CALM


async def test_a_question_about_the_computer_does_not_use_the_screen():
    h = make(model=FakeModel())
    h.orch._system = FakeSystem()
    await h.run(TextIntent("why is my computer slow?"))
    await h.run(TextIntent("and the disk?", about_computer=True))
    sent = h.model.chat_messages
    assert "READINGS" in sent[0][-1]["content"] and all("images" not in m for m in sent[0] + sent[1])
    assert "why is my computer slow?" in str(sent[1])
    assert len(h.of(AnswerDone)) == 2 and h.of(ScreenContext) == [] and h.of(SystemReading)


async def test_watching_survives_a_bad_reading_and_stops(monkeypatch):
    monkeypatch.setattr("deskpilot.core.orchestrator._READING_SECONDS", 0.001)
    h = make(model=FakeModel())
    h.orch._system = system = FakeSystem(fail_first=True)
    await h.orch.handle(WatchComputerIntent(True))
    await asyncio.sleep(0.05)
    await h.orch.handle(WatchComputerIntent(False))
    seen = system.reads
    await asyncio.sleep(0.02)
    assert h.of(SystemReading) and system.reads == seen > 1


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


def test_gauges_are_read_only_while_they_are_visible(window):
    window.computer_button.click()
    assert window.sent == [WatchComputerIntent(True)] and not window.gauges.isHidden()
    window.toggle()
    window.toggle()
    assert window.sent[1:] == [WatchComputerIntent(False), WatchComputerIntent(True)]
    window.input.setText("hot?")
    window.send_button.click()
    assert window.sent[-1] == TextIntent("hot?", "ask", about_computer=True)
    window.computer_button.click()
    assert window.sent[-1] == WatchComputerIntent(False) and window.gauges.isHidden()


def test_dials_show_values_and_strain_has_a_colour(window):
    from deskpilot.ui.theme import CYAN, RED

    window.computer_button.click()
    publish(window, SystemReading(CALM))
    dials = window.gauges.dials
    assert dials["memory"].value == 25 and dials["memory"].color == CYAN
    assert window.gauges.verdict.text() == "Nothing is under strain."
    publish(window, SystemReading(replace(CALM, memory_used=31 * GIB, gpu=Gpu("RTX", asleep=True),
                                          apps=(AppUse("blender", 4, 9 * GIB),))))
    assert dials["memory"].color == RED and "blender" in window.gauges.verdict.text()
    assert dials["gpu"].value is None and dials["gpu"].note == "asleep"
    dials["gpu"].grab()


def test_suhail_and_the_gauges_take_turns(window):
    window.computer_button.click()
    window.suhail_action.trigger()
    assert window.gauges.isHidden() and window._with_suhail and WatchComputerIntent(False) in window.sent
    window.computer_action.trigger()
    assert not window._with_suhail and window._with_computer


def test_text_never_covers_the_dials_when_it_grows(window):
    window.computer_button.click()
    long = "a-program-with-quite-a-long-name"
    apps = (AppUse(long, 40, 9 * GIB), AppUse(long + "-2", 30, 8 * GIB))
    for status in (CALM, replace(CALM, memory_used=31 * GIB, cpu=97, apps=apps)):
        publish(window, SystemReading(status))
        QApplication.processEvents()
        panel = window.gauges
        assert panel.dials["cpu"].geometry().bottom() < panel.verdict.y()
        assert panel.verdict.height() >= panel.verdict.heightForWidth(panel.verdict.width())
        assert panel.busiest.geometry().bottom() <= panel.height()
        assert panel.geometry().bottom() < window.conversation.y()


# ---------------------------------------------------------------- warnings

def watch(statuses, every=20.0, start=0.0):
    from deskpilot.core.system_alerts import Watchman

    man = Watchman()
    return [f.kind if (f := man.check(s, start + i * every)) else None for i, s in enumerate(statuses)]


FULL = replace(CALM, memory_used=30 * GIB)


def test_a_short_peak_is_not_worth_a_warning():
    assert watch([CALM, FULL, FULL, CALM, FULL, FULL, CALM]) == [None] * 7
    assert watch([replace(CALM, cpu=100, cpu_heat=94)] * 20) == [None] * 20


def test_a_lasting_strain_warns_once():
    assert watch([FULL] * 200) == [None, None, "memory"] + [None] * 197


def test_it_warns_again_only_after_it_was_calm_for_long():
    soon = watch([FULL] * 3 + [CALM] * 10 + [FULL] * 10)
    later = watch([FULL] * 3 + [CALM] * 100 + [FULL] * 10)
    assert soon.count("memory") == 1 and later.count("memory") == 2


def test_disk_and_battery_warn_at_once_and_each_disk_counts():
    full = tuple(Disk(name, 890 * GIB, 900 * GIB) for name in ("/", "/data"))
    assert watch([replace(CALM, disks=full)] * 4) == ["disk", "disk", None, None]
    assert watch([replace(CALM, battery=9)])[0] == "battery" and watch([replace(CALM, battery=15)]) == [None]


async def test_the_background_look_leaves_the_graphics_card_alone(machine, monkeypatch):
    async def never(_self):
        raise AssertionError("the card was read")

    monkeypatch.setattr(LinuxSystemMonitor, "_read_gpu", never)
    assert (await machine[0].read(with_gpu=False)).gpu is None


class FakeWindow:
    def __init__(self, visible):
        self.visible, self.gauges = visible, 0

    def isVisible(self):  # noqa: N802 - Qt name
        return self.visible

    def show_computer(self):
        self.gauges += 1


@pytest.mark.parametrize("visible,pressed,sent,gauges", [(True, True, 0, 0), (False, True, 1, 1), (False, False, 1, 0)])
async def test_a_notification_only_when_the_window_is_hidden(monkeypatch, visible, pressed, sent, gauges):
    from deskpilot.app import DeskPilotApp
    from deskpilot.config import Config
    from deskpilot.events import ComputerAlert
    from deskpilot.profile import Profile

    shown = []

    async def notify(*words):
        shown.append(words)
        return pressed

    monkeypatch.setattr("deskpilot.platform.notify.notify", notify)
    app = DeskPilotApp.__new__(DeskPilotApp)
    app.cfg, app.bus, app.popup = Config(), EventBus(), FakeWindow(visible)
    app.cfg.ui.language = "ar"
    app.profile = Profile()
    app.toggle = lambda: setattr(app.popup, "visible", True)
    heard = []
    app.bus.subscribe(heard.append)
    [finding] = findings(replace(CALM, memory_used=30 * GIB))
    await app._warn(finding)
    assert heard == [ComputerAlert(finding)] and len(shown) == sent and app.popup.gauges == gauges
    if shown:
        assert "الذاكرة ممتلئة بنسبة" in shown[0][1] and "94" in shown[0][1]


def test_the_open_window_shows_the_warning_with_advice(window):
    from deskpilot.events import ComputerAlert

    [finding] = findings(replace(CALM, disks=(Disk("/", 880 * GIB, 900 * GIB),)))
    size = window.size()
    publish(window, ComputerAlert(finding))
    text = window.conversation.toPlainText()
    assert "The disk / is 98% full. Free some space" in text and window.size() == size


def test_every_warning_has_words_and_advice():
    from deskpilot.core.system_alerts import _WARN_FROM
    from deskpilot.ui.strings import _WORDS

    for kind in (*_WARN_FROM, "battery"):
        assert f"strain_{kind}" in _WORDS and f"advice_{kind}" in _WORDS
