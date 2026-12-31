"""The command line."""

import logging

import pytest

from deskpilot import __main__


@pytest.mark.parametrize("options,quiet", [([], True), (["--verbose"], False)])
def test_addresses_of_downloads_stay_out_of_the_log(monkeypatch, options, quiet):
    monkeypatch.setattr(__main__, "_control", lambda command: 0)
    monkeypatch.setattr(__main__, "load_config", lambda path: None)
    monkeypatch.setattr(logging, "basicConfig", lambda **_: None)
    logger = logging.getLogger("httpx")
    before = logger.level
    try:
        logger.setLevel(logging.NOTSET)
        assert __main__.main([*options, "stop"]) == 0
        assert (logger.level == logging.WARNING) is quiet
    finally:
        logger.setLevel(before)
