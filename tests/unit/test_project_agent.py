"""The steps of a question about a folder of code, with a scripted model."""

from __future__ import annotations

import copy

import pytest

from deskpilot.core.project import Project
from deskpilot.core.project_agent import MAX_STEPS, Look, answer_about, check_sources, mark_places, show_places


def call(name, **arguments):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def says(text):
    return {"role": "assistant", "content": text}


class Script:
    def __init__(self, *replies, forever=None):
        self.replies, self.forever = list(replies), forever
        self.seen, self.tools = [], []

    async def chat_with_tools(self, messages, tools):
        self.seen.append(copy.deepcopy(messages))
        self.tools.append(tools)
        if not tools and self.forever:
            return says("that is all")
        if self.replies:
            self.last = self.replies.pop(0)  # an answer is repeated when the model is asked again
            return copy.deepcopy(self.last)
        return copy.deepcopy(self.forever or self.last)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/cart.py").write_text("class Cart:\n    def pay(self):\n        return 1\n")
    (tmp_path / "src/user.py").write_text("class User:\n    pass\n")
    return Project(tmp_path)


async def ask(project, model, question="Where is pay?", history=()):
    looks: list[Look] = []
    return await answer_about(project, question, history, model, looks.append), looks


async def test_it_looks_and_then_answers_with_checked_sources(project):
    model = Script(call("search", text="pay"), call("read_file", path="src/cart.py"), says("In `pay` [src/cart.py:2]."))
    answer, looks = await ask(project, model)
    assert answer.text == "In `pay` [src/cart.py:2]."
    assert answer.checked == ("src/cart.py:2",) and answer.unchecked == ()
    assert looks == [Look("search", "pay", 1), Look("read", "src/cart.py", 3, 1)]
    assert "src/cart.py:2: def pay(self):" in model.seen[1][-1]["content"]


async def test_a_file_named_without_opening_it_is_asked_about_once(project):
    model = Script(call("read_file", path="src/cart.py"), says("[src/cart.py:2] and [src/user.py:1]"),
                   call("read_file", path="src/user.py"), says("[src/cart.py:2] and [src/user.py:1]"))
    answer, _ = await ask(project, model)
    assert "src/user.py:1" in model.seen[2][-1]["content"]
    assert answer.checked == ("src/cart.py:2", "src/user.py:1") and not answer.unchecked


async def test_an_answer_without_places_is_asked_for_them_once(project):
    model = Script(call("search", text="pay"), says("In src/cart.py, line 2."), says("[src/cart.py:2]"))
    answer, _ = await ask(project, model)
    assert answer.checked == ("src/cart.py:2",)
    model = Script(call("search", text="stripe"), says("Not used."), says("Not found."))
    answer, _ = await ask(project, model)
    assert answer.text == "Not found." and not answer.checked and not answer.unchecked


async def test_an_answer_from_matches_alone_is_sent_back_to_read(project):
    model = Script(call("search", text="pay"), says("[src/cart.py:2]"), call("read_file", path="src/cart.py"),
                   says("Returns 1 [src/cart.py:3]"))
    answer, _ = await ask(project, model)
    asked_again = model.seen[2][-1]["content"]
    assert "read_file" in asked_again and "Answer in the language of this question" in asked_again and answer.checked == ("src/cart.py:3",)


async def test_what_stays_unread_is_pointed_out(project):
    model = Script(call("search", text="pay"), says("[src/user.py:1]"), says("[src/user.py:1]"))
    answer, _ = await ask(project, model)
    assert answer.unchecked == ("src/user.py:1",) and not answer.checked


async def test_an_answer_from_memory_is_sent_back_to_look(project):
    model = Script(says("Probably somewhere."), call("search", text="pay"), says("[src/cart.py:2]"))
    answer, _ = await ask(project, model)
    assert answer.checked == ("src/cart.py:2",)


async def test_it_ends_with_an_answer_after_the_last_step(project):
    model = Script(forever=call("search", text="pay"))
    answer, looks = await ask(project, model)
    assert answer.text == "that is all" and model.tools[-1] == []
    assert len(model.seen) == MAX_STEPS + 1 and len(looks) == 1  # the same search is not done again


async def test_after_a_correction_only_a_few_steps_are_left(project):
    model = Script(call("search", text="pay"), says("Somewhere."), forever=call("read_file", path="src/cart.py"))
    answer, _ = await ask(project, model)
    assert answer.text == "that is all" and len(model.seen) == 2 + 4 + 1


async def test_places_written_as_links_count_as_places(project):
    model = Script(call("read_file", path="src/cart.py"), says("[`src/cart.py:2`](src/cart.py)"))
    answer, _ = await ask(project, model)
    assert answer.text == "[src/cart.py:2]" and answer.checked == ("src/cart.py:2",)


@pytest.mark.parametrize("bad", [call("rm", path="src"), call("read_file"), call("read_file", path=5, start="x"),
                                 call("search", text=None), {"role": "assistant", "content": "", "tool_calls": ["odd"]},
                                 {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "search", "arguments": "x"}}]}])
async def test_odd_calls_do_not_break_the_question(project, bad):
    answer, _ = await ask(project, Script(bad, call("search", text="pay"), says("[src/cart.py:2]")))
    assert answer.checked


async def test_numbers_may_come_as_text(project):
    answer, looks = await ask(project, Script(call("read_file", path="src/cart.py", start="2"), says("[src/cart.py:2]")))
    assert looks == [Look("read", "src/cart.py", 2, 2)] and answer.checked


async def test_old_results_make_room_but_the_question_stays(project, tmp_path):
    for i in range(12):
        (tmp_path / f"big{i}.py").write_text("\n".join(f"value_{n} = {n}  # {'x' * 40}" for n in range(400)))
    project.refresh()
    model = Script(*(call("read_file", path=f"big{i}.py") for i in range(10)), says("done [big9.py:1]"))
    await ask(project, model, "What is it?")
    last = model.seen[-1]
    assert sum(len(m["content"]) for m in last) < 32_000
    assert any(m["content"].startswith("What is it?") for m in last)
    assert "value_1 " in last[-1]["content"] and "value_1 " not in last[3]["content"]


async def test_earlier_questions_are_known(project):
    model = Script(call("search", text="pay"), says("[src/cart.py:2]"))
    await ask(project, model, "And who calls it?", [("Where is pay?", "In cart.")])
    assert [m["content"] for m in model.seen[0][1:3]] == ["Where is pay?", "In cart."]


async def test_the_way_of_addressing_the_user_is_told(project):
    model = Script(call("search", text="pay"), says("[src/cart.py:2]"))
    await answer_about(project, "q", (), model, lambda look: None, " Address a woman.")
    assert "Address a woman." in model.seen[0][0]["content"]


async def test_an_empty_answer_is_an_error(project):
    from deskpilot.core.ports import ModelError
    with pytest.raises(ModelError):
        await ask(project, Script(call("search", text="pay"), forever=says("")))


FILES = ("README.md", "docs/README.md", "src/a.py", "src/b.py", "app/[id]/page.tsx", "x/util.py", "y/util.py")
SEEN = {"src/a.py": set(range(1, 50)), "docs/README.md": {3}, "app/[id]/page.tsx": {1}, "x/util.py": {4}}


@pytest.mark.parametrize("text, checked, unchecked", [
    ("[src/a.py:10-20]", ("src/a.py:10-20",), ()),
    ("[src/a.py:10–20]", ("src/a.py:10-20",), ()),
    ("[src/a.py:400]", (), ("src/a.py:400",)),
    ("see src/a.py and `src/b.py`.", ("src/a.py",), ()),  # a mention is no source
    ("Done in [src/b.py]. See [src/b.py](src/b.py).", (), ("src/b.py",)),
    ("[docs/README.md:3]", ("docs/README.md:3",), ()),
    ("[app/[id]/page.tsx:1]", ("app/[id]/page.tsx:1",), ()),
    ("[a.py:10]", ("src/a.py:10",), ()),
    ("[util.py:4]", ("x/util.py:4",), ()),
    ("[src/gone.py:7]", (), ("src/gone.py:7",)),
    ("runs at 127.0.0.1:11434 and http://localhost:8080", (), ()),
    ("[src/a.py:1, src/a.py:1]", ("src/a.py:1",), ()),
    ("[src/a.py:1، 7]", ("src/a.py:1",), ()),
    ("لا يوجد", (), ()),
])
def test_sources_are_checked_against_what_was_shown(text, checked, unchecked):
    assert check_sources(text, FILES, SEEN) == (checked, unchecked)


@pytest.mark.parametrize("text, shown", [
    ("في [src/a.py:4]، ثم [src/b.py:1-9].", "في `src/a.py:4`، ثم `src/b.py:1-9`."),
    ("```\nx = [src/a.py:4]\n```", "```\nx = [src/a.py:4]\n```"),
    ("[docs](http://a.b:80) and `[a.py:1]` and items[a.b:3]", "[docs](http://a.b:80) and `[a.py:1]` and items[a.b:3]"),
])
def test_places_are_written_so_that_they_stay_in_one_piece(text, shown):
    assert show_places(text) == shown


@pytest.mark.parametrize("text, marked", [
    ("Pays [src/a.py:4].", "Pays [src/a.py:4]."),
    ("Core [src/core/__init__.py:1].", "Core."),  # there is no such file
    ("User [src/b.py:1].", "User [src/b.py:1] (?)."),  # there is, but it was not read
    ("Both [src/a.py:4, src/b.py:1].", "Both [src/a.py:4, src/b.py:1] (?)."),
    ("```\n[src/gone.py:1]\n```", "```\n[src/gone.py:1]\n```"),
])
def test_made_up_places_leave_the_answer(text, marked):
    assert mark_places(text, FILES, SEEN) == marked
