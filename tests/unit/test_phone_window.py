"""Linking phones: the window, the entry in the menu, and the switch in the running app."""

from __future__ import annotations

import asyncio
import json
import socket
import ssl

import httpx
import pytest
from PySide6.QtWidgets import QApplication

from deskpilot.events import AgentState, PhoneActivity, StateChanged, StopIntent
from deskpilot.phone.registry import Phone, Registry
from deskpilot.ui.phone_window import PhoneWindow
from test_popup import FakeRecorder, Harness
from test_setup import first_start, until  # noqa: F401 - a fixture

LINK = "deskpilot://pair?v=1&a=192.168.1.7&p=47800&f=" + "ab" * 32 + "&c=abcdefghijklmnopqrstuv"
PIXEL = Phone("p1", "Pixel 9", "hash", "2026-12-31")


@pytest.fixture(params=["en", "ar"])
def window(request):
    window = PhoneWindow(request.param, "f", "luna")
    window.show()
    yield window
    window.close()


def test_switched_off_there_is_no_code(window):
    window.show_state(False, [PIXEL], "")
    assert not window.code.isVisible() and not window.copy_button.isVisible()
    asked = []
    window.switched.connect(asked.append)
    window.switch.click()
    assert asked == [True]


def test_switched_on_the_code_is_shown(window):
    window.show_state(True, [], LINK)
    assert window.code.isVisible() and window.code.pixmap().width() >= 260
    assert "5" in window.note.text() or "٥" in window.note.text()
    asked = []
    window.switched.connect(asked.append)
    window.switch.click()
    assert asked == [False]


def test_the_code_can_be_read_again(window):
    """The modules drawn are those of the link: dark on white with a quiet border."""
    import segno

    window.show_state(True, [], LINK)
    image = window.code.pixmap().toImage()
    matrix = tuple(segno.make(LINK, error="m", micro=False).matrix_iter(border=4))
    size = image.width() / len(matrix)
    drawn = [[image.pixelColor(int((x + 0.5) * size), int((y + 0.5) * size)).lightness() < 128 for x in range(len(matrix))]
             for y in range(len(matrix))]
    assert drawn == [[bool(cell) for cell in row] for row in matrix]


def test_the_link_can_be_copied(window):
    window.show_state(True, [], LINK)
    window.copy_button.click()
    assert QApplication.clipboard().text() == LINK


def test_without_a_network_it_says_so(window):
    window.show_state(True, [], "")
    assert not window.code.isVisible() and window.note.text() == window.words("phone_no_network")


def test_a_problem_is_shown(window):
    window.show_state(False, [], "", problem="port")
    assert window.alarm.isVisible() and window.alarm.text() == window.words("phone_port")


def test_removing_a_phone_asks_once(window):
    window.show_state(True, [PIXEL], LINK)
    removed = []
    window.removed.connect(removed.append)
    button = window.remove_buttons["p1"]
    button.click()
    assert removed == [] and button.text() == window.words("phone_remove_sure")
    button.click()
    assert removed == ["p1"]


def test_a_new_code_is_wanted_before_the_old_one_ends(window, monkeypatch):
    wanted = []
    window.code_wanted.connect(lambda: wanted.append(1))
    window.show_state(True, [], LINK)
    assert window.renewal.isActive() and window.renewal.interval() <= 300_000
    window.renewal.timeout.emit()
    assert wanted == [1]
    window.close()
    assert not window.renewal.isActive()


# ---------------------------------------------------------------- the popup

def test_the_menu_opens_the_window():
    h = Harness()
    asked = []
    h.popup.phones_wanted.connect(lambda: asked.append(1))
    h.popup.phones_action.trigger()
    assert asked == [1]


def test_the_popup_says_when_a_phone_is_answered_and_not_what():
    h = Harness(FakeRecorder())
    h.popup.show()
    h.publish(PhoneActivity(True))
    assert h.popup.status_label.text() == h.popup._t("phone_active") and h.text() == ""
    assert h.popup.stop_button.isVisible() and not h.popup.send_button.isVisible()
    h.popup.stop_button.click()
    assert h.sent == [StopIntent()]
    h.publish(StateChanged(AgentState.IDLE))  # stopping says this too
    assert h.popup.stop_button.isVisible()
    h.publish(PhoneActivity(False))
    assert h.popup.status_label.text() == h.popup._t("idle") and h.popup.send_button.isVisible()
    h.popup.hide()


# ---------------------------------------------------------------- the running app

def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
async def app(first_start, monkeypatch):  # noqa: F811
    monkeypatch.setattr("deskpilot.phone.access.own_addresses", lambda: ["127.0.0.1"])
    app, running, *_ = await first_start()
    app.phones._port = free_port()
    app._setup_window.close()
    await until(lambda: app.popup is not None and app.popup.isVisible())
    yield app
    app._quit.set()
    assert await running == 0


def reachable(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


async def test_from_the_switch_to_an_answer_on_the_phone(app, tmp_path):
    port = app.phones._port
    assert not reachable(port) and not (tmp_path / "XDG_STATE_HOME/deskpilot/phone").exists()
    app.popup.phones_wanted.emit()
    window = app._phone_window
    window.switch.click()
    await until(lambda: window.code.isVisible())
    assert reachable(port)
    code = window.link.rpartition("&c=")[2]
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.load_verify_locations(tmp_path / "XDG_STATE_HOME/deskpilot/phone/cert.pem")
    async with httpx.AsyncClient(verify=context, base_url=f"https://127.0.0.1:{port}", trust_env=False) as client:
        token = (await client.post("/v1/pair", json={"code": code, "name": "Pixel"})).json()["token"]
        await until(lambda: window.remove_buttons)
        assert code not in window.link  # a used code is not shown any longer
        headers = {"Authorization": f"Bearer {token}"}
        assert (await client.get("/v1/hello", headers=headers)).json()["computer"] == socket.gethostname()
        reply = await client.post("/v1/ask", json={"text": "hi"}, headers=headers)
        assert json.loads(reply.text.splitlines()[-1]) == {"type": "done", "text": "Hello"}
        button = next(iter(window.remove_buttons.values()))
        button.click()
        button.click()
        await until(lambda: not window.remove_buttons)
        assert (await client.get("/v1/hello", headers=headers)).status_code == 401
    window.close()
    await until(lambda: app._phone_window is None)
    app.popup.phones_wanted.emit()
    app._phone_window.switch.click()
    await until(lambda: not reachable(port))
    app._phone_window.close()


async def test_a_taken_port_is_told_and_stays_off(app, tmp_path):
    with socket.socket() as other:
        other.bind(("0.0.0.0", app.phones._port))
        other.listen()
        app.popup.phones_wanted.emit()
        window = app._phone_window
        window.switch.click()
        await until(lambda: window.alarm.isVisible())
        assert not window.code.isVisible()
        assert not Registry(tmp_path / "XDG_STATE_HOME/deskpilot/phone").enabled
        window.close()


async def test_it_starts_again_with_the_app_and_ends_with_it(first_start, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr("deskpilot.phone.access.own_addresses", lambda: ["127.0.0.1"])
    Registry(tmp_path / "XDG_STATE_HOME/deskpilot/phone").enabled = True
    app, running, *_ = await first_start()
    port = app.phones._port = free_port()
    await asyncio.sleep(0.05)
    assert not reachable(port)  # not before the first start is over
    app._setup_window.close()
    await until(lambda: reachable(port))
    app._quit.set()
    assert await running == 0
    assert not reachable(port)
