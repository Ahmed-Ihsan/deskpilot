from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from deskpilot.audit import AuditLog


def _read_lines(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_default_path_under_state_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert AuditLog().path == tmp_path / "deskpilot" / "audit.jsonl"


def test_line_format_and_timestamp_first(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path, clock=lambda: 1797847200.0)  # 2026-12-21T10:00:00Z
    log.write({"action": "click", "x": 10, "ok": True})

    raw = path.read_text(encoding="utf-8")
    assert raw.endswith("\n")
    assert raw.count("\n") == 1
    assert raw.startswith('{"ts": "2026-12-21T10:00:00+00:00", ')
    assert _read_lines(path) == [
        {"ts": "2026-12-21T10:00:00+00:00", "action": "click", "x": 10, "ok": True}
    ]


def test_appends_one_line_per_record(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path, clock=lambda: 0.0)
    log.write({"step": 1})
    log.write({"step": 2})
    lines = _read_lines(path)
    assert [line["step"] for line in lines] == [1, 2]


def test_file_created_with_owner_only_mode(tmp_path: Path) -> None:
    path = tmp_path / "state" / "audit.jsonl"
    AuditLog(path).write({"a": 1})
    assert path.stat().st_mode & 0o777 == 0o600


def test_non_ascii_written_unescaped(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    AuditLog(path).write({"text": "مرحبا"})
    assert "مرحبا" in path.read_text(encoding="utf-8")


def test_image_and_audio_keys_stripped_at_any_depth(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    record = {
        "image": "b64",
        "audio": "b64",
        "keep": "yes",
        "step": {
            "png": "b64",
            "wav": "b64",
            "target": {"images": ["a", "b"], "label": "OK"},
        },
        "items": [{"images": 1, "name": "n"}, {"nested": [{"audio": 2, "v": 3}]}],
    }
    AuditLog(path, clock=lambda: 0.0).write(record)
    (entry,) = _read_lines(path)
    assert entry == {
        "ts": "1970-01-01T00:00:00+00:00",
        "keep": "yes",
        "step": {"target": {"label": "OK"}},
        "items": [{"name": "n"}, {"nested": [{"v": 3}]}],
    }


def test_bytes_replaced_with_placeholder(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    AuditLog(path).write(
        {"raw": b"\x89PNG", "buf": bytearray(b"abc"), "list": [b"x"]}
    )
    (entry,) = _read_lines(path)
    assert entry["raw"] == "<bytes omitted>"
    assert entry["buf"] == "<bytes omitted>"
    assert entry["list"] == ["<bytes omitted>"]


def test_unserializable_value_written_as_str(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"

    class Opaque:
        def __str__(self) -> str:
            return "opaque-value"

    AuditLog(path).write({"obj": Opaque(), "path": Path("/x/y")})
    (entry,) = _read_lines(path)
    assert entry["obj"] == "opaque-value"
    assert entry["path"] == "/x/y"


def test_write_failure_does_not_raise(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("i am a file", encoding="utf-8")
    log = AuditLog(blocker / "audit.jsonl")
    with caplog.at_level(logging.ERROR, logger="deskpilot.audit"):
        log.write({"a": 1})  # must not raise
    assert "failed to write audit record" in caplog.text
    assert blocker.read_text(encoding="utf-8") == "i am a file"


def test_failing_str_does_not_raise(tmp_path: Path) -> None:
    class Broken:
        def __str__(self) -> str:
            raise RuntimeError("no str")

    AuditLog(tmp_path / "audit.jsonl").write({"obj": Broken()})  # must not raise
    assert not (tmp_path / "audit.jsonl").exists()


def test_circular_record_does_not_raise(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    record: dict[str, Any] = {"a": 1}
    record["self"] = record
    AuditLog(path).write(record)  # must not raise
