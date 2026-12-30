"""The read-only view of a folder of code."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from deskpilot.core.project import Project, ProjectError


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return write(tmp_path / "shop", {
        "README.md": "# Shop\nSells tea.\n",
        "src/main.py": "from cart import Cart\n\ndef main():\n    Cart().pay()\n",
        "src/cart.py": "class Cart:\n    def pay(self):\n        return 'paid'\n",
        "web/app.js": "fetch('/pay')\n",
    })


def test_a_folder_shows_its_files_languages_and_start(folder):
    seen = Project(folder).overview()
    assert (seen.name, seen.files) == ("shop", 4)
    assert seen.languages[0] == ("Python", 2) and ("JavaScript", 1) in seen.languages
    assert seen.start == ("README.md", "src/main.py", "web/app.js")
    assert not seen.more


def test_a_missing_or_empty_folder_is_refused(tmp_path):
    with pytest.raises(ProjectError):
        Project(tmp_path / "gone")
    with pytest.raises(ProjectError):
        Project(tmp_path)


@pytest.mark.parametrize("name", [".env", ".env.local", "server.pem", "id_rsa", "deploy.key", ".npmrc", ".netrc", "store.p12",
                                  "credentials.json", ".git/config", "node_modules/x/index.js", ".venv/lib/a.py"])
def test_secrets_and_installed_packages_do_not_exist_for_the_model(folder, name):
    write(folder, {name: "TOKEN pay"})
    project = Project(folder)
    assert name not in project.files
    assert "TOKEN" not in project.search("TOKEN").text
    assert "TOKEN" not in project.read(name).text


def test_gitignore_is_followed(folder):
    write(folder, {
        ".gitignore": "*.log\n!keep.log\n/build/\nweb/*.map\n# note\ndeep/**/tmp\n[Oo]ut/\n",
        "a.log": "x", "keep.log": "x", "build/a.txt": "x", "src/build/b.txt": "x", "web/app.map": "x", "deep/a/b/tmp": "x",
        "out/c.txt": "x", "src/.gitignore": "local.py\n", "src/local.py": "x", "local.py": "x",
    })
    files = set(Project(folder).files)
    assert files.isdisjoint({"a.log", "build/a.txt", "web/app.map", "deep/a/b/tmp", "out/c.txt", "src/local.py"})
    assert {"keep.log", "src/build/b.txt", "local.py"} <= files


def test_a_folder_inside_a_repository_follows_the_rules_above_it(folder):
    write(folder, {".git/HEAD": "ref", ".gitignore": "/src/local.py\n*.tmp\n", "src/local.py": "x", "src/a.tmp": "x"})
    assert set(Project(folder / "src").files) == {"main.py", "cart.py"}


def test_links_are_not_followed(folder, tmp_path):
    write(tmp_path, {"outside/secret.txt": "TOKEN"})
    os.symlink(tmp_path / "outside", folder / "linked")
    os.symlink(tmp_path / "outside/secret.txt", folder / "linked.txt")
    assert len(Project(folder).files) == 4


def test_a_file_replaced_by_a_link_later_is_not_read(folder, tmp_path):
    write(tmp_path, {"secret.txt": "TOKEN"})
    project = Project(folder)
    (folder / "web/app.js").unlink()
    os.symlink(tmp_path / "secret.txt", folder / "web/app.js")
    assert "TOKEN" not in project.read("web/app.js").text + project.search("TOKEN").text


@pytest.mark.parametrize("path", ["../secret.txt", "/etc/passwd", "src/../../secret.txt", "~/.bashrc", ""])
def test_nothing_outside_the_folder_is_read(folder, tmp_path, path):
    write(tmp_path, {"secret.txt": "TOKEN"})
    found = Project(folder).read(path)
    assert found.count == 0 and "TOKEN" not in found.text and "root:" not in found.text


def test_search_gives_file_and_line_and_ignores_case(folder):
    found = Project(folder).search("PAY")
    assert "src/cart.py:2: def pay(self):" in found.text
    assert found.count == 3
    assert 2 in found.lines["src/cart.py"]


def test_search_understands_the_usual_patterns(folder):
    project = Project(folder)
    assert project.search("class.*cart|tea").count == 2
    assert project.search(r"def\s+main\(").count == 1
    assert project.search(r"^class Cart").count == 1
    assert project.search("pay", "web").lines.keys() == {"web/app.js"}
    assert project.search("pay", "src/cart.py").lines.keys() == {"src/cart.py"}


def test_search_also_finds_file_names(folder):
    assert "src/cart.py" in Project(folder).search("cart.py").text


def test_a_pattern_cannot_hang_the_search(folder):
    write(folder, {"long.txt": "a" * 50_000})
    started = time.monotonic()
    Project(folder).search("(a+)+$")
    Project(folder).search("a.*" * 200 + "b")
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("pattern", ["", ".*", "|", "   "])
def test_an_empty_search_asks_for_words(folder, pattern):
    assert Project(folder).search(pattern).count == 0


def test_reading_shows_numbered_lines_and_where_it_goes_on(folder):
    write(folder, {"big.py": "\n".join(f"x{i}" for i in range(1, 1001))})
    found = Project(folder).read("big.py", 500)
    assert "500: x500" in found.text and "499: " not in found.text
    last = max(found.lines["big.py"])
    assert min(found.lines["big.py"]) == 500 and f"{last + 1}: " not in found.text
    assert f"start={last + 1}" in found.text


def test_very_long_lines_do_not_fill_the_context(folder):
    write(folder, {"min.js": "pay" * 100_000})
    project = Project(folder)
    assert len(project.read("min.js").text) < 1000 and len(project.search("pay").text) < 2000


def test_reading_past_the_end_and_a_wrong_name_are_explained(folder):
    project = Project(folder)
    assert "3 lines" in project.read("src/cart.py", 99).text
    assert "src/cart.py" in project.read("cart.py").text  # a hint at the right path


def test_binary_files_are_left_out_of_reading(folder):
    (folder / "data.bin").write_bytes(b"pay\x00\x01")
    project = Project(folder)
    assert "data.bin:1" not in project.search("pay").text
    assert project.read("data.bin").count == 0


def test_other_encodings_can_be_read(folder):
    (folder / "old.txt").write_bytes("مرحبا pay".encode("cp1256"))
    (folder / "win.txt").write_bytes("hello\r\nwide".encode("utf-16"))
    project = Project(folder)
    assert "old.txt:1" in project.search("pay").text
    assert "2: wide" in project.read("win.txt").text


def test_listing_a_folder(folder):
    project = Project(folder)
    assert project.list_files("src/").text.splitlines() == ["src/cart.py", "src/main.py"]
    assert project.list_files().count == project.list_files(".").count == 4
    assert project.list_files("nothing").count == 0


def test_the_map_stays_short(folder):
    write(folder, {f"d{i}/a.py": "x" for i in range(300)})
    assert "src/ (2)" in Project(folder).folder_map() and len(Project(folder).folder_map()) < 3500
