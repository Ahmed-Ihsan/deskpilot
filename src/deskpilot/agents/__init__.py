"""Outside agents that can answer instead of the local models: Claude Code and OpenCode.

They run as the user's own installed command-line tools, with the user's own login. What they get
leaves this computer, so the orchestrator asks before anything from the screen is sent.
"""

from deskpilot.agents.runner import CliAgents

__all__ = ["CliAgents"]
