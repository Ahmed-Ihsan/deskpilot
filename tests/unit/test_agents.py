"""Outside agents: how they are started, what they may do, and what is sent to them."""

import asyncio
import base64
import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest
from PIL import Image
from test_orchestrator import FakeModel, make

from deskpilot.agents import CliAgents
from deskpilot.agents.commands import ClaudeCode, OpenCode
from deskpilot.config import ConfigError, load_config
from deskpilot.core.ports import AgentActivity, AgentError, AgentRequest, AgentText
from deskpilot.core.window_memory import WindowMemory
from deskpilot.events import (
    AgentStatus,
    AgentTarget,
    AnswerDone,
    ApprovalIntent,
    ErrorEvent,
    NewChatIntent,
    ShareProposed,
    StopIntent,
    TaskFinished,
    TextIntent,
)
from deskpilot.platform.base import FakeScreenSource, FakeUiTree, WindowNode, WindowText

HAIKU = AgentTarget("claude", "haiku")
GLM = AgentTarget("opencode", "zai-coding-plan/glm-5.3-flash")


# ---------------------------------------------------------------- command lines

def option(argv, name):
    return argv[argv.index(name) + 1]


def test_claude_gets_the_model_and_only_read_tools():
    command = ClaudeCode().command(AgentRequest("claude", "haiku", "why?", image_b64="QUJD"), None)
    assert option(command.argv, "--model") == "haiku"
    assert option(command.argv, "--tools") == "Read,Grep,Glob"
    assert option(command.argv, "--permission-mode") == "dontAsk"
    assert "Read(**/.env)" in option(command.argv, "--disallowedTools")
    assert {"--restricted", "--strict-mcp-config", "--no-session-persistence"} <= set(command.argv)
    assert "why?" not in " ".join(command.argv)  # arguments are visible to every process
    image, text = json.loads(command.stdin)["message"]["content"]
    assert image["source"]["data"] == "QUJD" and text["text"] == "why?"


def test_edits_add_edit_tools_but_never_a_shell():
    request = AgentRequest("claude", "haiku", "fix", folder=Path("/x"), allow_edits=True)
    argv = ClaudeCode().command(request, None).argv
    assert option(argv, "--tools") == "Read,Grep,Glob,Edit,Write"
    env = OpenCode().command(request, None).env
    rules = json.loads(env["OPENCODE_CONFIG_CONTENT"])["permission"]
    assert rules["*"] == "deny" and rules["edit"] == "allow" and "bash" not in rules


def test_opencode_is_locked_down_and_reads_the_prompt_from_stdin():
    command = OpenCode().command(AgentRequest("opencode", GLM.model, "why?"), Path("/run/s.png"))
    assert option(command.argv, "--model") == GLM.model and option(command.argv, "--file") == "/run/s.png"
    assert command.stdin == b"why?" and "why?" not in command.argv
    rules = json.loads(command.env["OPENCODE_CONFIG_CONTENT"])["permission"]
    assert rules["*"] == "deny" and "edit" not in rules
    assert rules["read"] == {"*": "allow", ".env": "deny", ".env.*": "deny", "*.pem": "deny", "id_*": "deny"}
    assert command.env["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"


# ---------------------------------------------------------------- running a program

@pytest.fixture
def program(tmp_path, monkeypatch):
    """Install a fake ``claude`` / ``opencode`` written in Python."""
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    (tmp_path / "run").mkdir()

    def install(name, code):
        path = folder / name
        path.write_text(f"#!{sys.executable}\nimport json, os, sys, time\n"
                        "def say(**e): print(json.dumps(e), flush=True)\n" + code)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    return install


async def collect(request, timeout_s=10.0):
    return [u async for u in CliAgents(timeout_s=timeout_s).run(request)]


CLAUDE_OK = """
asked = json.loads(sys.stdin.readline())["message"]["content"][-1]["text"]
say(type="system", subtype="init")
say(type="assistant", message={"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "a.py"}}]})
for piece in ("It ", "works: " + asked):
    say(type="stream_event", event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": piece}})
say(type="result", is_error=False, result="It works: " + asked)
"""


async def test_claude_streams_text_and_activity(program):
    program("claude", CLAUDE_OK)
    updates = await collect(AgentRequest("claude", "haiku", "سؤال"))
    assert updates == [AgentActivity("Read a.py"), AgentText("It "), AgentText("works: سؤال")]


async def test_an_expired_login_says_what_to_do(program):
    program("claude", 'say(type="result", is_error=True, result="Failed to authenticate: OAuth session expired")\n'
                      "sys.exit(1)")
    with pytest.raises(AgentError, match="log in with /login"):
        await collect(AgentRequest("claude", "haiku", "q"))


async def test_opencode_text_tools_and_session_removal(program, tmp_path):
    program("opencode", f"""
if sys.argv[1] == "session":
    open({str(tmp_path / "deleted")!r}, "w").write(sys.argv[-1]); sys.exit()
question = sys.stdin.read()
say(type="tool_use", sessionID="ses_1", part={{"tool": "grep", "state": {{"status": "error", "input": {{"pattern": "x"}}}}}})
say(type="text", sessionID="ses_1", part={{"type": "text", "text": "answer to " + question}})
""")
    updates = await collect(AgentRequest("opencode", GLM.model, "q"))
    assert updates == [AgentActivity("Grep x (refused or failed)"), AgentText("answer to q\n")]
    assert (tmp_path / "deleted").read_text() == "ses_1"


async def test_opencode_does_not_hang_on_an_empty_balance(program, tmp_path):
    program("opencode", f"""
if sys.argv[1] == "session":
    open({str(tmp_path / "deleted")!r}, "w").write(sys.argv[-1]); sys.exit()
print('level=ERROR message="stream error" session.id=ses_9 error.error="AI_APICallError: Insufficient balance or no resource package"',
      file=sys.stderr, flush=True)
time.sleep(60)
""")
    started = time.monotonic()
    with pytest.raises(AgentError, match="^Insufficient balance"):
        await collect(AgentRequest("opencode", GLM.model, "q"), timeout_s=30)
    assert time.monotonic() - started < 5
    assert (tmp_path / "deleted").read_text() == "ses_9"


async def test_a_silent_agent_times_out(program):
    program("claude", "time.sleep(60)")
    with pytest.raises(AgentError, match="did not finish"):
        await collect(AgentRequest("claude", "haiku", "q"), timeout_s=0.3)


async def test_the_folder_and_the_screenshot_are_private_and_temporary(program, tmp_path):
    program("opencode", """
image = sys.argv[sys.argv.index("--file") + 1]
say(type="text", part={"text": json.dumps([os.getcwd(), os.listdir("."), image, open(image).read()])})
""")
    image = base64.b64encode(b"pixels").decode()
    [text] = await collect(AgentRequest("opencode", GLM.model, "q", image_b64=image))
    folder, files, path, content = json.loads(text.text)
    assert files == [] and content == "pixels"  # nothing of the user's to look around in
    assert path.startswith(str(tmp_path / "run"))
    assert not Path(folder).exists() and not Path(path).exists()


async def test_stopping_ends_the_agent_and_its_children(program, tmp_path):
    pid_file = tmp_path / "pid"
    program("claude", f"""
import subprocess
child = subprocess.Popen(["sleep", "60"])
open({str(pid_file)!r}, "w").write(str(child.pid))
time.sleep(60)
""")
    task = asyncio.create_task(collect(AgentRequest("claude", "haiku", "q")))
    while not (pid_file.exists() and pid_file.read_text()):
        await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0.1)
    status = Path(f"/proc/{pid_file.read_text()}/stat")
    assert not status.exists() or status.read_text().rsplit(")", 1)[1].split()[0] == "Z"


async def test_missing_program_and_edits_without_a_folder(monkeypatch, tmp_path, program):
    program("claude", CLAUDE_OK)
    with pytest.raises(AgentError, match="choose a folder"):
        await collect(AgentRequest("claude", "haiku", "q", allow_edits=True))
    monkeypatch.setenv("PATH", str(tmp_path))
    assert not CliAgents().available("claude")
    with pytest.raises(AgentError, match="not installed"):
        await collect(AgentRequest("claude", "haiku", "q"))


def test_model_lists_come_from_the_config(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text('[agents]\nclaude_models = ["haiku"]\nopencode_models = ["a/b", "c/d"]\n')
    assert load_config(path).agents.opencode_models == ["a/b", "c/d"]
    path.write_text("[agents]\nclaude_models = [1]\n")
    with pytest.raises(ConfigError, match="list of strings"):
        load_config(path)


# ---------------------------------------------------------------- consent

class FakeAgents:
    def __init__(self, updates=(AgentActivity("Read a.py"), AgentText("the answer"))):
        self.updates = updates
        self.requests = []

    async def run(self, request):
        self.requests.append(request)
        for update in self.updates:
            if isinstance(update, Exception):
                raise update
            yield update


def desk(app="editor", text="code here", agents=None):
    ui = FakeUiTree()
    ui.window_text = WindowText(app, "a.py", (WindowNode("text", text=text),)) if text else None
    h = make(model=FakeModel(), ui_tree=ui)
    h.orch._agents = agents or FakeAgents()
    return h, h.orch._agents, ui


async def ask(h, text, target=HAIKU, approve=True, attach=False):
    """Ask, answering the consent card if one appears. Returns how many appeared."""
    before = len(h.of(ShareProposed))
    await h.orch.handle(TextIntent(text, agent=target))
    for _ in range(50):
        await asyncio.sleep(0)
        if h.orch._approval is not None:
            await h.orch.handle(ApprovalIntent(approve, attach_screen=attach))
    await h.orch.wait_idle()
    return len(h.of(ShareProposed)) - before


async def test_nothing_is_sent_without_consent():
    h, agents, _ = desk()
    assert await ask(h, "why?", approve=False) == 1
    assert agents.requests == [] and h.model.calls == []
    assert h.of(TaskFinished)[-1].reason == "rejected"


async def test_consent_lists_what_is_sent_and_the_answer_comes_from_the_agent():
    h, agents, _ = desk()
    await ask(h, "why?")
    card = h.of(ShareProposed)[0]
    assert card.target == "Claude Code · haiku"
    assert card.window == "a.py" and card.characters > 0 and card.earlier == 0 and not card.folder
    assert card.can_attach_screen and not card.attach_screen
    [request] = agents.requests
    assert (request.kind, request.model, request.image_b64, request.folder) == ("claude", "haiku", None, None)
    assert "code here" in request.prompt and "why?" in request.prompt
    assert h.of(AnswerDone) == [AnswerDone("the answer")] and h.of(AgentStatus) == [AgentStatus("Read a.py")]
    assert h.model.calls == []


async def test_follow_ups_on_the_same_window_do_not_ask_again_but_new_content_does():
    h, agents, ui = desk()
    assert await ask(h, "one") == 1
    assert await ask(h, "two") == 0
    assert "Assistant: the answer" in agents.requests[1].prompt
    ui.window_text = WindowText("editor", "b.py", (WindowNode("text", text="other file"),))
    assert await ask(h, "three") == 1
    assert await ask(h, "four", target=GLM) == 1  # another company
    await h.orch.handle(NewChatIntent())
    assert await ask(h, "five") == 1


async def test_a_local_answer_is_not_passed_on_silently():
    h, _, _ = desk()
    await ask(h, "one")
    await h.run(TextIntent("private question"))  # answered locally
    assert await ask(h, "two") == 1
    assert h.of(ShareProposed)[-1].earlier == 2


async def test_edits_are_confirmed_every_time():
    h, agents, _ = desk()
    target = AgentTarget("claude", "haiku", "/home/dev/stock", allow_edits=True)
    assert await ask(h, "fix it", target) == 1
    assert await ask(h, "and this", target) == 1
    assert h.of(ShareProposed)[0].edits and h.of(ShareProposed)[0].folder == "/home/dev/stock"
    assert agents.requests[0].allow_edits and agents.requests[0].folder == Path("/home/dev/stock")


async def test_screenshot_goes_only_when_ticked_and_is_suggested_without_text():
    h, agents, ui = desk(text="")
    ui.window_text = WindowText("firefox", "a page", ())
    await ask(h, "why?", attach=True)
    assert h.of(ShareProposed)[0].attach_screen and agents.requests[0].image_b64
    h, agents, _ = desk()
    await ask(h, "why?", attach=True)
    assert agents.requests[0].image_b64
    assert "code here" not in str(h.audit.records) and "shared" in str(h.audit.records)


async def test_the_screenshot_of_an_unknown_window_is_offered_but_not_suggested():
    h, _, _ = desk(text="")
    await ask(h, "why?")
    assert h.of(ShareProposed)[0].can_attach_screen and not h.of(ShareProposed)[0].attach_screen


async def test_consent_is_for_one_picture_even_if_python_reuses_its_id(monkeypatch):
    import deskpilot.core.orchestrator as orchestrator

    monkeypatch.setattr(orchestrator, "id", lambda _: 1, raising=False)
    h, _, _ = desk(text="")
    for color in ("red", "blue"):
        h.orch.attach_platform(FakeScreenSource([Image.new("RGB", (64, 40), color)]), None)
        assert await ask(h, "what is this?") == 1
    assert await ask(h, "and this?") == 0  # the same picture as before


async def test_password_managers_are_never_shared():
    h, agents, _ = desk(app="org.keepassxc.KeePassXC")
    assert await ask(h, "why?") == 0
    assert agents.requests == [] and "is ever sent" in h.errors()[0].message


async def test_answers_about_a_password_manager_stay_out_of_the_history():
    h, agents, ui = desk(app="org.keepassxc.KeePassXC")
    h.model.chunks = ["the password is hunter2"]
    await h.run(TextIntent("what is it?"))  # answered locally
    ui.window_text = WindowText("editor", "a.py", (WindowNode("text", text="code here"),))
    await h.run(TextIntent("say it again"))  # the local model still knows it
    assert await ask(h, "why?") == 1
    assert "hunter2" not in agents.requests[0].prompt and h.of(ShareProposed)[0].earlier == 0
    # What the agent answered itself came from nothing private, so a follow-up keeps it.
    await ask(h, "and then?")
    assert "Assistant: the answer" in agents.requests[1].prompt and "hunter2" not in agents.requests[1].prompt


async def test_answers_about_a_password_manager_are_not_kept_as_notes():
    h, _, ui = desk(app="org.keepassxc.KeePassXC")
    h.orch._memory = WindowMemory()
    h.model.chunks = ["the password is hunter2"]
    await h.run(TextIntent("what is the password?"))
    ui.window_text = WindowText("editor", "a.py", (WindowNode("text", text="code here"),))
    await h.run(TextIntent("say the password again"))  # the local model still knows it
    await h.orch.handle(NewChatIntent())
    h.model.chunks = ["I do not know"]
    await h.run(TextIntent("what was the password?"))
    assert "hunter2" not in str(h.model.chat_messages[-1])


async def test_agent_failures_and_stop():
    h, _, _ = desk(agents=FakeAgents([AgentError("not logged in")]))
    await ask(h, "why?")
    assert h.errors() == [ErrorEvent("other", "not logged in")]
    h, agents, _ = desk()
    await h.orch.handle(TextIntent("why?", agent=HAIKU))
    await asyncio.sleep(0.01)
    await h.orch.handle(StopIntent())
    assert agents.requests == []
