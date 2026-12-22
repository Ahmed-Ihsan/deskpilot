"""How each command-line agent is started and how its output is read.

Both start locked down: read-only file tools inside one folder, no shell, no web, no MCP servers.
The question carries screen text, which can contain instructions written by someone else, so an
agent that obeys them must not be able to do or send anything.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from deskpilot.core.ports import AgentActivity, AgentError, AgentRequest, AgentText

_READ_TOOLS = ("Read", "Grep", "Glob")
_EDIT_TOOLS = ("Edit", "Write")
#: Files that usually hold secrets, never read even inside the chosen folder.
_SECRET_FILES = ("**/.env", "**/.env.*", "**/*.pem", "**/id_*")
_MAX_DETAIL = 90


@dataclass(frozen=True)
class Command:
    argv: tuple[str, ...]
    stdin: bytes
    env: dict[str, str] = field(default_factory=dict)


Update = AgentText | AgentActivity


class AgentCli(Protocol):
    program: str

    def command(self, request: AgentRequest, image: Path | None) -> Command: ...

    def read_line(self, line: str) -> Iterator[Update]:
        """Updates in one line of standard output. Raises AgentError when it reports a failure."""

    def read_error_line(self, line: str) -> None:
        """Look at one line of standard error. Raises AgentError when waiting is pointless."""

    def cleanup(self) -> tuple[str, ...] | None:
        """A command that removes what the run left behind, if anything."""


class ClaudeCode:
    program = "claude"

    def __init__(self) -> None:
        self._streamed = False

    def command(self, request: AgentRequest, image: Path | None) -> Command:
        tools = _READ_TOOLS + (_EDIT_TOOLS if request.allow_edits else ())
        argv = (
            self.program, "--print", "--model", request.model,
            # ignores the user's settings, hooks and plugins; keeps file tools inside the folder
            "--restricted", "--strict-mcp-config", "--no-session-persistence",
            "--tools", ",".join(tools),
            "--disallowedTools", ",".join(f"Read({pattern})" for pattern in _SECRET_FILES),
            "--permission-mode", "acceptEdits" if request.allow_edits else "dontAsk",
            "--permission-prompts", "none",
            "--input-format", "stream-json", "--output-format", "stream-json",
            "--include-partial-messages", "--verbose",
        )
        content: list[dict[str, Any]] = [{"type": "text", "text": request.prompt}]
        if request.image_b64 is not None:
            source = {"type": "base64", "media_type": "image/png", "data": request.image_b64}
            content.insert(0, {"type": "image", "source": source})
        message = {"type": "user", "message": {"role": "user", "content": content}}
        return Command(argv, (json.dumps(message, ensure_ascii=False) + "\n").encode())

    def read_line(self, line: str) -> Iterator[Update]:
        event = _parse(line)
        match event.get("type"):
            case "stream_event":
                delta = (event.get("event") or {}).get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    self._streamed = True
                    yield AgentText(delta["text"])
            case "assistant":
                for block in (event.get("message") or {}).get("content") or ():
                    if block.get("type") == "tool_use":
                        yield AgentActivity(_describe_tool(block.get("name", ""), block.get("input")))
            case "result":
                result = str(event.get("result") or "")
                if event.get("is_error"):
                    raise AgentError(_claude_failure(result))
                if not self._streamed and result:
                    yield AgentText(result)

    def read_error_line(self, line: str) -> None:
        return None

    def cleanup(self) -> None:
        return None


class OpenCode:
    program = "opencode"

    #: Errors that OpenCode keeps retrying in silence although no retry can succeed.
    _HOPELESS = re.compile(
        r"insufficient|balance|quota|credit|unauthori[sz]ed|authenticat|api key|not found|no access|forbidden", re.I)
    _SESSION = re.compile(r"session\.id=(ses_\w+)")
    _LOGGED = re.compile(r'error\.error="(?:AI_\w+: )?((?:[^"\\]|\\.)*)')

    def __init__(self) -> None:
        self._session: str | None = None

    def command(self, request: AgentRequest, image: Path | None) -> Command:
        argv = [self.program, "run", "--pure", "--format", "json", "--model", request.model,
                "--print-logs", "--log-level", "ERROR"]
        if image is not None:
            argv += ["--file", str(image)]
        permission: dict[str, Any] = {
            "*": "deny",  # OpenCode allows everything by default, the shell included
            "read": {"*": "allow", **{p.removeprefix("**/"): "deny" for p in _SECRET_FILES}},
            "grep": "allow", "glob": "allow", "list": "allow",
        }
        if request.allow_edits:
            permission["edit"] = "allow"
        env = {
            "OPENCODE_CONFIG_CONTENT": json.dumps({"permission": permission, "share": "disabled"}),
            # a project's own config could loosen the rules above
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
        }
        # The prompt goes through standard input: arguments are visible to every process.
        return Command(tuple(argv), request.prompt.encode(), env)

    def read_line(self, line: str) -> Iterator[Update]:
        event = _parse(line)
        self._session = event.get("sessionID") or self._session
        part = event.get("part") or {}
        match event.get("type"):
            case "text" if part.get("text"):
                yield AgentText(part["text"].strip() + "\n")
            case "tool_use":
                state = part.get("state") or {}
                yield AgentActivity(_describe_tool(part.get("tool", ""), state.get("input"),
                                                   failed=state.get("status") == "error"))
            case "error":
                error = event.get("error") or {}
                message = (error.get("data") or {}).get("message") or error.get("name")
                raise AgentError(str(message or "OpenCode failed"))

    def read_error_line(self, line: str) -> None:
        # A run that fails early never names its session on standard output.
        if named := self._SESSION.search(line):
            self._session = self._session or named[1]
        if (found := self._LOGGED.search(line)) and self._HOPELESS.search(found[1]):
            raise AgentError(found[1].split("\\n")[0][:200])

    def cleanup(self) -> tuple[str, ...] | None:
        # The session on disk holds the screen text.
        return (self.program, "session", "delete", self._session) if self._session else None


AGENT_CLIS: dict[str, type[ClaudeCode] | type[OpenCode]] = {"claude": ClaudeCode, "opencode": OpenCode}


def _parse(line: str) -> dict[str, Any]:
    try:
        event = json.loads(line)
    except ValueError:
        return {}  # stray output of a tool or a plugin
    return event if isinstance(event, dict) else {}


def _describe_tool(name: str, tool_input: Any, failed: bool = False) -> str:
    """One line such as ``Read src/app.py``. Paths and patterns only, never file contents."""
    values = tool_input if isinstance(tool_input, dict) else {}
    detail = next((str(values[k]) for k in ("file_path", "filePath", "pattern", "path") if values.get(k)), "")
    line = f"{name.capitalize()} {' '.join(detail.split())}".strip()[:_MAX_DETAIL]
    return f"{line} (refused or failed)" if failed else line


def _claude_failure(message: str) -> str:
    if "authenticate" in message.lower() or "/login" in message.lower():
        return "Claude Code is not logged in. Run `claude` in a terminal and log in with /login."
    return message[:300] or "Claude Code failed"
