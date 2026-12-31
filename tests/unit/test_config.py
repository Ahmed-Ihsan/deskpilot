from __future__ import annotations

import logging
from pathlib import Path

import pytest

from deskpilot.config import (
    Config,
    ConfigError,
    RestoreTokenStore,
    config_path,
    load_config,
    state_dir,
)


@pytest.fixture
def xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(base / "state"))
    return base


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_paths_follow_xdg_env(xdg: Path) -> None:
    assert config_path() == xdg / "config" / "deskpilot" / "config.toml"
    assert state_dir() == xdg / "state" / "deskpilot"


def test_paths_fall_back_to_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert config_path() == tmp_path / ".config" / "deskpilot" / "config.toml"
    assert state_dir() == tmp_path / ".local" / "state" / "deskpilot"


def test_defaults_when_file_missing(tmp_path: Path) -> None:
    config = load_config(tmp_path / "absent.toml")
    assert config == Config()
    assert config.model.name == "qwen3.5:9b"
    assert config.model.host == "http://127.0.0.1:11434"
    assert config.model.num_ctx == 16384
    assert config.capture.max_side == 1280
    assert config.agent.max_steps == 25
    assert config.agent.approve_every_step is True
    assert config.hotkeys.toggle == "<Super><Alt>space"
    assert config.ui.force_xcb is True


def test_default_path_used_when_none(xdg: Path) -> None:
    config = load_config()
    assert config == Config()


def test_full_override(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "config.toml",
        """
[model]
name = "qwen3.5:9b"
host = "http://localhost:11500"
num_ctx = 16384
keep_alive = "5m"
temperature_agent = 0
temperature_chat = 0.7
timeout_s = 12.5

[capture]
max_side = 1600
settle_ms = 250

[agent]
max_steps = 40
max_seconds = 600
max_failures = 5
history_steps = 10
approve_every_step = false
type_confirm_chars = 50
verify_retries = 1

[hotkeys]
toggle = "<Ctrl>grave"
stop = "<Ctrl>Escape"

[ui]
force_xcb = false
""",
    )
    config = load_config(path)
    assert config.model.name == "qwen3.5:9b"
    assert config.model.host == "http://localhost:11500"
    assert config.model.num_ctx == 16384
    assert config.model.keep_alive == "5m"
    assert config.model.temperature_agent == 0.0
    assert isinstance(config.model.temperature_agent, float)
    assert config.model.temperature_chat == 0.7
    assert config.model.timeout_s == 12.5
    assert config.capture.max_side == 1600
    assert config.capture.settle_ms == 250
    assert config.agent.max_steps == 40
    assert config.agent.max_seconds == 600
    assert config.agent.max_failures == 5
    assert config.agent.history_steps == 10
    assert config.agent.approve_every_step is False
    assert config.agent.type_confirm_chars == 50
    assert config.agent.verify_retries == 1
    assert config.hotkeys.toggle == "<Ctrl>grave"
    assert config.hotkeys.stop == "<Ctrl>Escape"
    assert config.ui.force_xcb is False


def test_partial_override_keeps_other_defaults(tmp_path: Path) -> None:
    path = _write(tmp_path / "config.toml", "[agent]\nmax_steps = 7\n")
    config = load_config(path)
    assert config.agent.max_steps == 7
    assert config.agent.max_failures == 3
    assert config.model == Config().model


def test_unknown_keys_and_tables_are_ignored_with_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = _write(
        tmp_path / "config.toml",
        "[agent]\nmax_steps = 9\nbogus = 1\n\n[extra]\nfoo = 2\n",
    )
    with caplog.at_level(logging.WARNING, logger="deskpilot.config"):
        config = load_config(path)
    assert config.agent.max_steps == 9
    assert "bogus" in caplog.text
    assert "extra" in caplog.text


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('[model]\nnum_ctx = "big"\n', "[model].num_ctx"),
        ("[model]\nname = 3\n", "[model].name"),
        ("[agent]\nmax_steps = 2.5\n", "[agent].max_steps"),
        ("[agent]\napprove_every_step = 1\n", "[agent].approve_every_step"),
        ("[ui]\nforce_xcb = \"yes\"\n", "[ui].force_xcb"),
        ("[capture]\nsettle_ms = true\n", "[capture].settle_ms"),
        ("[model]\ntimeout_s = \"60\"\n", "[model].timeout_s"),
        ("[model]\ntimeout_s = false\n", "[model].timeout_s"),
        ("model = 5\n", "[model]"),
    ],
)
def test_wrong_type_raises_naming_key(tmp_path: Path, text: str, key: str) -> None:
    path = _write(tmp_path / "config.toml", text)
    with pytest.raises(ConfigError, match=key.replace("[", r"\[").replace("]", r"\]")):
        load_config(path)


def test_bool_is_not_accepted_as_int(tmp_path: Path) -> None:
    path = _write(tmp_path / "config.toml", "[model]\nnum_ctx = true\n")
    with pytest.raises(ConfigError, match=r"\[model\]\.num_ctx"):
        load_config(path)


def test_int_accepted_where_float_expected(tmp_path: Path) -> None:
    path = _write(tmp_path / "config.toml", "[model]\ntimeout_s = 30\n")
    config = load_config(path)
    assert config.model.timeout_s == 30.0
    assert isinstance(config.model.timeout_s, float)


def test_invalid_toml_raises_config_error(tmp_path: Path) -> None:
    path = _write(tmp_path / "config.toml", "[model\nname = ")
    with pytest.raises(ConfigError, match="invalid TOML"):
        load_config(path)


@pytest.mark.parametrize(
    "host",
    [
        "http://10.0.0.5:11434",
        "http://example.com",
        "https://example.com:443",
        "http://127.0.0.1.evil.com:11434",
        "ftp://127.0.0.1:11434",
        "file:///tmp/sock",
        "not a url",
    ],
)
def test_non_loopback_host_rejected(tmp_path: Path, host: str) -> None:
    path = _write(tmp_path / "config.toml", f'[model]\nhost = "{host}"\n')
    with pytest.raises(ConfigError, match=r"\[model\]\.host"):
        load_config(path)


@pytest.mark.parametrize(
    "host",
    [
        "http://127.0.0.1:11434",
        "http://localhost:11434",
        "https://localhost",
        "http://[::1]:11434",
    ],
)
def test_loopback_host_accepted(tmp_path: Path, host: str) -> None:
    path = _write(tmp_path / "config.toml", f'[model]\nhost = "{host}"\n')
    assert load_config(path).model.host == host


def test_restore_token_round_trip(tmp_path: Path) -> None:
    store = RestoreTokenStore(tmp_path / "state" / "restore_token")
    assert store.load() is None

    store.save("tok-123")
    assert store.load() == "tok-123"

    store.save("tok-456")
    assert store.load() == "tok-456"

    store.clear()
    assert store.load() is None


def test_restore_token_file_mode_is_owner_only(tmp_path: Path) -> None:
    path = tmp_path / "state" / "restore_token"
    store = RestoreTokenStore(path)
    store.save("secret")
    assert path.stat().st_mode & 0o777 == 0o600


def test_restore_token_mode_fixed_when_file_already_exists(tmp_path: Path) -> None:
    path = tmp_path / "restore_token"
    path.write_text("old", encoding="utf-8")
    path.chmod(0o644)
    RestoreTokenStore(path).save("new")
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text(encoding="utf-8") == "new"


def test_restore_token_empty_file_is_none(tmp_path: Path) -> None:
    path = _write(tmp_path / "restore_token", "  \n")
    assert RestoreTokenStore(path).load() is None


def test_restore_token_clear_missing_is_noop(tmp_path: Path) -> None:
    RestoreTokenStore(tmp_path / "missing").clear()


def test_restore_token_default_path_under_state_dir(
    xdg: Path,
) -> None:
    assert RestoreTokenStore().path == xdg / "state" / "deskpilot" / "restore_token"


def test_a_config_that_is_not_utf8_is_a_config_error(tmp_path):
    path = tmp_path / "config.toml"
    path.write_bytes(b'[model]\nname = "\xff"\n')
    with pytest.raises(ConfigError, match="invalid TOML"):
        load_config(path)


@pytest.mark.parametrize("port", [80, 70000])
def test_a_web_port_outside_1024_to_65535_is_refused(tmp_path, port):
    path = tmp_path / "config.toml"
    path.write_text(f"[web]\nport = {port}\n")
    with pytest.raises(ConfigError, match=r"\[web\]"):
        load_config(path)
