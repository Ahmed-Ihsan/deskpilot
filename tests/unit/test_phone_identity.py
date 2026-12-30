"""Who the computer is to a phone, which phones are linked, and where the computer can be reached."""

from __future__ import annotations

import hashlib
import ssl
import stat

import pytest

from deskpilot.config import ConfigError, load_config
from deskpilot.phone.address import is_local, own_addresses, pair_link, pick
from deskpilot.phone.identity import load_or_create
from deskpilot.phone.registry import Registry


def mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# ---------------------------------------------------------------- identity

def test_the_identity_stays_and_is_private(tmp_path):
    folder = tmp_path / "phone"
    first, again = load_or_create(folder), load_or_create(folder)
    assert first == again
    assert first.fingerprint == hashlib.sha256(ssl.PEM_cert_to_DER_cert(first.cert.read_text())).hexdigest()
    assert (mode(folder), mode(first.key), mode(first.cert)) == (0o700, 0o600, 0o600)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(first.cert, first.key)


@pytest.mark.parametrize("name", ["key.pem", "cert.pem"])
def test_a_damaged_identity_is_made_again(tmp_path, name):
    old = load_or_create(tmp_path)
    (tmp_path / name).write_text("damaged")
    new = load_or_create(tmp_path)
    assert new.fingerprint != old.fingerprint
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(new.cert, new.key)


def test_a_key_that_belongs_to_another_certificate_is_noticed(tmp_path):
    one, two = load_or_create(tmp_path / "1"), load_or_create(tmp_path / "2")
    one.key.write_bytes(two.key.read_bytes())
    new = load_or_create(tmp_path / "1")
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(new.cert, new.key)


# ---------------------------------------------------------------- linked phones

class Clock:
    now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def registry(tmp_path, clock):
    return Registry(tmp_path / "phone", clock)


def test_it_is_off_until_switched_on(registry, tmp_path):
    assert registry.enabled is False and registry.phones == ()
    registry.enabled = True
    assert Registry(tmp_path / "phone").enabled is True


def test_a_code_links_one_phone_once(registry):
    code = registry.new_code()
    phone, token = registry.pair(code, "Pixel")
    assert registry.phones == (phone,) and phone.name == "Pixel" and phone.since == "2027-01-15"
    assert registry.pair(code, "another") is None


def test_a_code_lasts_five_minutes(registry, clock):
    code = registry.new_code()
    clock.now += 301
    assert registry.pair(code, "Pixel") is None


def test_only_the_newest_code_counts_and_none_after_closing(registry):
    old, new = registry.new_code(), registry.new_code()
    assert registry.pair(old, "x") is None and registry.pair("", "x") is None and registry.pair("ü", "x") is None
    registry.end_code()
    assert registry.pair(new, "x") is None


def test_a_token_is_known_after_a_restart_and_not_written_down(registry, tmp_path):
    phone, token = registry.pair(registry.new_code(), "Pixel")
    path = tmp_path / "phone" / "phones.json"
    assert token not in path.read_text() and mode(path) == 0o600
    again = Registry(tmp_path / "phone")
    assert again.find(token) == phone
    assert again.find("") is None and again.find("x") is None and again.find("ü") is None
    assert again.find(phone.token_hash) is None


def test_a_removed_phone_is_unknown(registry, tmp_path):
    phone, token = registry.pair(registry.new_code(), "Pixel")
    registry.remove(phone.id)
    assert registry.find(token) is None and Registry(tmp_path / "phone").phones == ()


@pytest.mark.parametrize("text", ["{", "[]", '{"enabled": true, "phones": [{"id": 1}]}', '{"phones": 3}', "null"])
def test_a_damaged_list_means_off_and_nobody(tmp_path, text):
    (tmp_path / "phones.json").write_text(text)
    registry = Registry(tmp_path)
    assert registry.enabled is False and registry.phones == ()


def test_names_are_short_and_clean(registry):
    phone, _ = registry.pair(registry.new_code(), "  a\n\x00\u202eb" + "c" * 60)
    assert phone.name == "ab" + "c" * 38
    assert registry.pair(registry.new_code(), "\n")[0].name == "Android"


# ---------------------------------------------------------------- addresses

@pytest.mark.parametrize("address,local", [
    ("192.168.1.5", True), ("10.0.0.1", True), ("172.20.0.1", True), ("169.254.1.1", True), ("127.0.0.1", True),
    ("8.8.8.8", False), ("100.100.1.1", False), ("172.32.0.1", False), ("0.0.0.0", False), ("x", False), ("", False)])
def test_local_addresses(address, local):
    assert is_local(address) is local


def test_only_addresses_a_phone_can_reach():
    assert pick([("lo", "127.0.0.1"), ("docker0", "172.17.0.1"), ("br-4b5d", "172.18.0.1"), ("veth1", "172.19.0.1"),
                 ("virbr0", "192.168.122.1"), ("tailscale0", "100.90.1.2"), ("wlp0s20f3", "192.168.1.7"),
                 ("enp12s0", "203.0.113.9")]) == ["192.168.1.7"]


def test_the_addresses_of_this_computer_are_local():
    assert all(is_local(address) and address != "127.0.0.1" for address in own_addresses())


def test_the_link_in_the_qr_code():
    assert pair_link(["192.168.1.7", "10.0.0.2"], 47800, "ab", "c") == \
        "deskpilot://pair?v=1&a=192.168.1.7,10.0.0.2&p=47800&f=ab&c=c"


# ---------------------------------------------------------------- configuration

def test_the_port_can_be_changed(tmp_path):
    path = tmp_path / "config.toml"
    assert load_config(path).phone.port == 47800
    path.write_text("[phone]\nport = 5000\n")
    assert load_config(path).phone.port == 5000
    path.write_text("[phone]\nport = 70000\n")
    with pytest.raises(ConfigError):
        load_config(path)
