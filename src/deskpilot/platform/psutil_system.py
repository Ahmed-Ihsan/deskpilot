"""The state of a macOS or Windows computer, through psutil. Program names only, like on Linux."""

from __future__ import annotations

import asyncio
import os
import platform
import time
from collections import defaultdict

import psutil

from deskpilot.core.system_status import AppUse, Disk, SystemStatus
from deskpilot.platform import SYSTEM

_FIRST_LOOK_S = 0.6
_STALE_S = 30.0
_APPS_KEPT = 12


class PsutilSystemMonitor:
    def __init__(self) -> None:
        self._at = 0.0
        self._net = (0, 0)

    async def read(self, with_gpu: bool = True) -> SystemStatus:
        """``with_gpu`` is for Linux; the graphics card is not read here."""
        if not self._at or time.monotonic() - self._at > _STALE_S:
            await asyncio.to_thread(self._measure)  # psutil compares with the look before
            await asyncio.sleep(_FIRST_LOOK_S)
        return await asyncio.to_thread(self._measure)

    def _measure(self) -> SystemStatus:
        threads = os.cpu_count() or 1
        cpu, memory = defaultdict(float), defaultdict(int)
        for process in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            info = process.info
            if not info["pid"] or not info["name"]:  # 0 is "System Idle Process" on Windows
                continue
            name = info["name"].removesuffix(".exe")
            cpu[name] += (info["cpu_percent"] or 0.0) / threads
            memory[name] += info["memory_info"].rss if info["memory_info"] else 0
        apps = [AppUse(name, min(100.0, cpu[name]), memory[name]) for name in memory]
        kept = {app.name: app for by in ("cpu", "memory")
                for app in sorted(apps, key=lambda a: getattr(a, by), reverse=True)[:_APPS_KEPT // 2]}

        now, net = time.monotonic(), psutil.net_io_counters()
        seconds, before = max(0.05, now - self._at), self._net
        self._at, self._net = now, (net.bytes_recv, net.bytes_sent) if net else (0, 0)
        ram, swap, battery = psutil.virtual_memory(), psutil.swap_memory(), _battery()
        return SystemStatus(
            cpu=psutil.cpu_percent(), cpu_name=platform.processor() or platform.machine(), threads=threads,
            memory_used=ram.total - ram.available, memory_total=ram.total, swap_used=swap.used, swap_total=swap.total,
            disks=_disks(), battery=round(battery.percent) if battery else None,
            charging=bool(battery.power_plugged) if battery else None,
            down=max(0, self._net[0] - before[0]) / seconds, up=max(0, self._net[1] - before[1]) / seconds,
            uptime=max(0.0, time.time() - psutil.boot_time()), apps=tuple(kept.values()))


def _battery():
    read = getattr(psutil, "sensors_battery", None)
    return read() if read is not None else None


def _disks() -> tuple[Disk, ...]:
    if SYSTEM == "darwin":  # one volume holds the user's files; the others share its space
        places = [("/", "/System/Volumes/Data")]
    else:
        places = [(p.mountpoint, p.mountpoint) for p in psutil.disk_partitions() if "fixed" in p.opts or SYSTEM == "linux"]
    found = []
    for name, path in places:
        try:
            usage = psutil.disk_usage(path)
        except OSError:
            continue
        found.append(Disk(name, usage.total - usage.free, usage.total))
    return tuple(found)
