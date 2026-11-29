"""Host conntrack backpressure for network discovery."""
import asyncio
import logging
import os
from pathlib import Path
import signal
import time

HIGH_WATER = 0.65
LOW_WATER = 0.45
MAX_PAUSE = 300
POLL_INTERVAL = 1


def pressure():
    if os.name != "posix":
        return None
    try:
        root = Path("/proc/sys/net/netfilter")
        count = int((root / "nf_conntrack_count").read_text())
        capacity = int((root / "nf_conntrack_max").read_text())
        if capacity <= 0 or count < 0:
            raise ValueError("Invalid conntrack capacity")
        return count / capacity
    except (OSError, ValueError) as exc:
        raise RuntimeError("Сканирование недоступно: не удалось прочитать загрузку conntrack хоста") from exc


async def wait_for_capacity(progress_callback=None):
    level = pressure()
    if level is None or level < HIGH_WATER:
        return
    started = time.monotonic()
    if progress_callback:
        await progress_callback("pressure", 0)
    while level is not None and level > LOW_WATER:
        if time.monotonic() - started >= MAX_PAUSE:
            raise RuntimeError("Сканирование остановлено: таблица соединений хоста перегружена")
        await asyncio.sleep(POLL_INTERVAL)
        level = pressure()
        if level is None:
            raise RuntimeError("Потерян доступ к показателям таблицы соединений во время паузы")
    if progress_callback:
        await progress_callback("resumed", 0)


async def guard_process(process, progress_callback=None):
    paused = False
    started = None
    try:
        while process.returncode is None:
            level = pressure()
            if level is not None and level >= HIGH_WATER and not paused:
                process.send_signal(signal.SIGSTOP)
                paused = True
                started = time.monotonic()
                logging.getLogger("netdash").warning("Scan paused: conntrack utilization %.1f%%", level * 100)
                if progress_callback:
                    await progress_callback("pressure", 0)
            if paused:
                if level is None:
                    raise RuntimeError("Потерян доступ к показателям таблицы соединений во время паузы")
                if level <= LOW_WATER:
                    process.send_signal(signal.SIGCONT)
                    paused = False
                    if progress_callback:
                        await progress_callback("resumed", 0)
                elif time.monotonic() - started >= MAX_PAUSE:
                    raise RuntimeError("Сканирование остановлено: таблица соединений хоста перегружена")
            await asyncio.sleep(POLL_INTERVAL)
    except ProcessLookupError:
        # The subprocess can exit between checking returncode and signaling it.
        return


class ScanProgress:
    """Keep buffered subprocess output from replacing the pressure state."""

    def __init__(self, callback, phase="ports", current=0):
        self.callback = callback
        self.phase = phase
        self.current = current
        self.pauses = 0
        self.lock = asyncio.Lock()

    async def __call__(self, phase, current):
        async with self.lock:
            if phase == "pressure":
                self.pauses += 1
            elif phase == "resumed":
                self.pauses = max(0, self.pauses - 1)
            else:
                self.phase, self.current = phase, current
            if self.callback:
                await self.callback("pressure" if self.pauses else self.phase, self.current)
