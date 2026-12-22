"""When to warn about the computer without being asked: early, once, and only about what matters."""

from __future__ import annotations

from deskpilot.core.system_status import Finding, SystemStatus, findings

#: Values from which each strain is worth a warning. Processor and graphics load are left out: a busy
#: computer is doing its work. Memory and disk warn before they are full, while there is time.
_WARN_FROM = {"memory": 90.0, "swap": 20.0, "disk": 95.0, "cpu_heat": 98.0, "gpu_heat": 90.0}
#: Readings in a row before warning. A battery does not come back by itself, nor does a full disk.
_IN_A_ROW = {"memory": 3, "swap": 3, "cpu_heat": 4, "gpu_heat": 4}
#: Quiet readings in a row before the same strain counts as new.
_CALM_AGAIN = 6
_COOLDOWN = 1800.0


class Watchman:
    """Fed with one reading after another; says when something deserves a warning."""

    def __init__(self) -> None:
        self._seen: dict[str, int] = {}
        self._calm: dict[str, int] = {}
        self._warned: dict[str, float] = {}

    def check(self, status: SystemStatus, now: float) -> Finding | None:
        """The one thing to warn about now, if any. ``now`` is in seconds."""
        present = {self._key(f): f for f in findings(status) if self._matters(f)}
        for key in list(self._warned):
            self._calm[key] = 0 if key in present else self._calm.get(key, 0) + 1
            if self._calm[key] >= _CALM_AGAIN and now - self._warned[key] >= _COOLDOWN:
                del self._warned[key]
        self._seen = {key: self._seen.get(key, 0) + 1 for key in present}
        for key, finding in present.items():
            if key not in self._warned and self._seen[key] >= _IN_A_ROW.get(finding.kind, 1):
                self._warned[key] = now
                self._calm[key] = 0
                return finding
        return None

    @staticmethod
    def _key(finding: Finding) -> str:
        return finding.kind + finding.detail

    @staticmethod
    def _matters(finding: Finding) -> bool:
        if finding.kind == "battery":
            return finding.level == "bad"
        return finding.kind in _WARN_FROM and finding.value >= _WARN_FROM[finding.kind]
