"""Reads the state of a Linux computer from /proc, /sys and nvidia-smi.

Program names only: command lines can hold passwords and are never kept or passed on.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import time
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from deskpilot.core.system_status import AppUse, Disk, Gpu, SystemStatus
from deskpilot.platform.process import end_process

log = logging.getLogger(__name__)

_PAGE = os.sysconf("SC_PAGE_SIZE")
_FIRST_LOOK_S = 0.6
_STALE_S = 30.0
_NVIDIA_TIMEOUT_S = 3.0
_APPS_KEPT = 12
#: Programs that say little by themselves; the script they run says more.
_INTERPRETER = re.compile(r"^(python[\d.]*|node|java|ruby|perl|bash|sh|gjs)(-\w+)?$")
_REAL_FILESYSTEMS = {"ext4", "ext3", "btrfs", "xfs", "f2fs", "zfs", "ntfs3", "exfat"}
_CPU_SENSORS = ("coretemp", "k10temp", "zenpower", "cpu_thermal")


@dataclass(frozen=True)
class _Counters:
    at: float
    busy: int
    total: int
    #: process id -> (start time, processor time)
    processes: dict[int, tuple[int, int]]
    down: int
    up: int


class LinuxSystemMonitor:
    def __init__(self, proc: Path = Path("/proc"), sys: Path = Path("/sys")) -> None:
        self._proc = proc
        self._sys = sys
        self._before: _Counters | None = None
        self._names: dict[tuple[int, int], str] = {}

    async def read(self, with_gpu: bool = True) -> SystemStatus:
        """``with_gpu`` False leaves the graphics card alone, so it can power down."""
        if self._before is None or time.monotonic() - self._before.at > _STALE_S:
            self._before = await asyncio.to_thread(self._count)
            await asyncio.sleep(_FIRST_LOOK_S)
        gpu, vram = await self._read_gpu() if with_gpu else (None, {})
        return await asyncio.to_thread(self._measure, gpu, vram)

    # ------------------------------------------------------------ counters

    def _text(self, *parts: str, root: Path | None = None) -> str:
        try:
            return (root or self._proc).joinpath(*parts).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""  # gone, or not ours to read

    def _count(self) -> _Counters:
        times = [int(v) for v in self._text("stat").split("\n", 1)[0].split()[1:9]]
        idle = times[3] + times[4] if len(times) > 4 else 0
        processes = {pid: (started, used) for pid, started, used, _ in self._processes()}
        down = up = 0
        for line in self._text("net", "dev").splitlines()[2:]:
            name, _, values = line.partition(":")
            if re.match(r"\s*(en|eth|wl|ww)", name):  # real network cards, not bridges and tunnels
                fields = values.split()
                down, up = down + int(fields[0]), up + int(fields[8])
        return _Counters(time.monotonic(), sum(times) - idle, sum(times), processes, down, up)

    def _processes(self) -> Iterator[tuple[int, int, int, int]]:
        """(process id, start time, processor time used, own memory in bytes)"""
        for entry in os.listdir(self._proc):
            if not entry.isdigit():
                continue
            stat = self._text(entry, "stat").rpartition(")")[2].split()
            pages = self._text(entry, "statm").split()
            if len(stat) > 19 and len(pages) > 2:
                yield int(entry), int(stat[19]), int(stat[11]) + int(stat[12]), max(0, int(pages[1]) - int(pages[2])) * _PAGE

    def _name(self, pid: int, started: int) -> str:
        """The program's name; for interpreters, with the script or module they run."""
        if (known := self._names.get((pid, started))) is not None:
            return known
        name = self._text(str(pid), "comm").strip() or "?"
        if _INTERPRETER.match(name):
            words = self._text(str(pid), "cmdline").split("\0")[1:6]
            script = next((w for i, w in enumerate(words) if w and not w.startswith("-") and (i == 0 or words[i - 1] in ("-m", "-u", "-I"))), "")
            script = script.rsplit("/", 1)[-1]
            if re.fullmatch(r"[\w.-]{2,40}", script) and script != name:
                name = f"{name} ({script})"
        self._names[pid, started] = name
        return name

    def _measure(self, gpu: Gpu | None, vram: dict[int, int]) -> SystemStatus:
        before, now = self._before, self._count()
        assert before is not None
        self._before = now
        ticks = max(1, now.total - before.total)
        cpu, memory, graphics = defaultdict(float), defaultdict(int), defaultdict(int)
        alive = set()
        for pid, started, used, own in self._processes():
            name = self._name(pid, started)
            alive.add((pid, started))
            earlier = before.processes.get(pid)
            if earlier is not None and earlier[0] == started:
                cpu[name] += 100.0 * max(0, used - earlier[1]) / ticks
            memory[name] += own
            graphics[name] += vram.get(pid, 0)
        self._names = {key: name for key, name in self._names.items() if key in alive}
        apps = [AppUse(name, min(100.0, cpu[name]), memory[name], graphics[name]) for name in memory]
        kept = {app.name: app for by in ("cpu", "memory", "vram")
                for app in sorted(apps, key=lambda a: getattr(a, by), reverse=True)[:_APPS_KEPT // 2]}

        ram = {key: int(value.split()[0]) * 1024 for key, _, value in
               (line.partition(":") for line in self._text("meminfo").splitlines()) if value.split()}
        seconds = max(0.05, now.at - before.at)
        battery, charging = self._battery()
        return SystemStatus(
            cpu=max(0.0, min(100.0, 100.0 * (now.busy - before.busy) / ticks)),
            cpu_name=self._cpu_name(), threads=os.cpu_count() or 1,
            memory_used=ram.get("MemTotal", 0) - ram.get("MemAvailable", 0), memory_total=ram.get("MemTotal", 0),
            swap_used=ram.get("SwapTotal", 0) - ram.get("SwapFree", 0), swap_total=ram.get("SwapTotal", 0),
            cpu_heat=self._cpu_heat(), gpu=gpu, disks=self._disks(), battery=battery, charging=charging,
            memory_wait=self._waited("memory"), disk_wait=self._waited("io"),
            down=max(0, now.down - before.down) / seconds, up=max(0, now.up - before.up) / seconds,
            uptime=float((self._text("uptime").split() or ["0"])[0]), apps=tuple(kept.values()))

    # ------------------------------------------------------------ the rest

    def _cpu_name(self) -> str:
        found = re.search(r"^model name\s*:\s*(.+)$", self._text("cpuinfo"), re.M)
        return re.sub(r"\((R|TM)\)|\s+CPU\b.*", "", found[1]).strip() if found else "processor"

    def _cpu_heat(self) -> float | None:
        base = self._sys / "class" / "hwmon"
        for folder in sorted(base.glob("hwmon*")):
            if self._text("name", root=folder).strip() in _CPU_SENSORS:
                heats = [int(v) / 1000 for f in folder.glob("temp*_input") if (v := self._text(f.name, root=folder).strip()).lstrip("-").isdigit()]
                if heats:
                    return max(heats)
        return None

    def _waited(self, what: str) -> float:
        found = re.search(r"^some .*?avg60=([\d.]+)", self._text("pressure", what), re.M)
        return float(found[1]) if found else 0.0

    def _disks(self) -> tuple[Disk, ...]:
        """One entry per file system: / and /home of one btrfs volume share their space."""
        disks: dict[tuple[str, int], Disk] = {}
        for line in self._text("mounts").splitlines():
            device, mount, kind = line.split()[:3]
            if kind not in _REAL_FILESYSTEMS or mount.startswith(("/boot", "/var/lib/docker", "/snap", "/run")):
                continue
            try:
                usage = shutil.disk_usage(mount.replace("\\040", " "))
            except OSError:
                continue
            key = (device, usage.total)
            if key not in disks or len(mount) < len(disks[key].mount):
                disks[key] = Disk(mount.replace("\\040", " "), usage.total - usage.free, usage.total)
        return tuple(disks.values())

    def _battery(self) -> tuple[int | None, bool | None]:
        for folder in sorted((self._sys / "class" / "power_supply").glob("BAT*")):
            level = self._text("capacity", root=folder).strip()
            if level.isdigit():
                return int(level), self._text("status", root=folder).strip() != "Discharging"
        return None, None

    def _gpu_asleep(self) -> bool:
        """An NVIDIA card in a laptop powers down; asking nvidia-smi would wake it up."""
        for folder in (self._sys / "bus" / "pci" / "devices").glob("*"):
            if (self._text("vendor", root=folder).strip() == "0x10de" and self._text("class", root=folder).startswith("0x03")
                    and self._text("power/runtime_status", root=folder).strip() == "suspended"):
                return True
        return False

    async def _read_gpu(self) -> tuple[Gpu | None, dict[int, int]]:
        if shutil.which("nvidia-smi") is None:
            return None, {}
        if await asyncio.to_thread(self._gpu_asleep):
            return Gpu("NVIDIA", asleep=True), {}
        cards, users = await asyncio.gather(
            _nvidia("--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw"),
            _nvidia("--query-compute-apps=pid,used_memory"))
        if not cards:
            return None, {}
        name, *values = cards[0]
        used, vram_used, vram_total, heat, watts = (_number(v) for v in values)
        mib = 1024**2
        by_process = {int(pid): int((_number(memory) or 0) * mib) for pid, memory in users if pid.isdigit()}
        return Gpu(name.removeprefix("NVIDIA "), False, used or 0.0, int((vram_used or 0) * mib),
                   int((vram_total or 0) * mib), heat, watts), by_process


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None  # "[N/A]"


async def _nvidia(query: str) -> list[list[str]]:
    try:
        proc = await asyncio.create_subprocess_exec(
            "nvidia-smi", query, "--format=csv,noheader,nounits",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError as exc:
        log.debug("nvidia-smi could not start: %s", exc)
        return []
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), _NVIDIA_TIMEOUT_S)
    except TimeoutError:
        return []
    finally:
        await end_process(proc)
    if proc.returncode != 0:
        return []
    return [[cell.strip() for cell in line.split(",")] for line in out.decode("utf-8", "replace").splitlines() if line.strip()]
