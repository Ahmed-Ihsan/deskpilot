"""The headless commands: files that cannot be read end in a message, not in a traceback."""

import pytest

from deskpilot import headless
from deskpilot.config import Config


@pytest.mark.parametrize("files", [{"image": "gone.png", "audio": None}, {"image": None, "audio": "gone.wav"}])
async def test_ask_names_the_file_it_cannot_read(files, capsys):
    assert await headless.ask(Config(), "why?", **files) == 1
    assert "cannot read the file" in capsys.readouterr().err


async def test_plan_names_the_file_it_cannot_read(tmp_path, capsys):
    text = tmp_path / "a.png"
    text.write_text("not a picture")
    for image in (tmp_path / "gone.png", text):
        assert await headless.plan(Config(), "open it", str(image)) == 1
        assert "cannot read the file" in capsys.readouterr().err
