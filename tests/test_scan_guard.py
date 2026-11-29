import asyncio
import signal
import sys

import pytest

from app import scan_guard as guard
from app.processes import run_process


def test_hysteresis_and_resume(monkeypatch):
    async def run():
        levels = iter([0.7, 0.55, 0.44])
        monkeypatch.setattr(guard, "pressure", lambda: next(levels))
        monkeypatch.setattr(signal, "SIGSTOP", 19, raising=False)
        monkeypatch.setattr(signal, "SIGCONT", 18, raising=False)
        class Process:
            returncode = None
            signals = []
            def send_signal(self, value):
                self.signals.append(value)
        process = Process()
        calls = 0
        async def tick(_):
            nonlocal calls
            calls += 1
            if calls == 3:
                process.returncode = 0
        monkeypatch.setattr(guard.asyncio, "sleep", tick)
        await guard.guard_process(process)
        assert process.signals == [signal.SIGSTOP, signal.SIGCONT]
    asyncio.run(run())


def test_capacity_wait_is_bounded(monkeypatch):
    async def run():
        monkeypatch.setattr(guard, "pressure", lambda: 0.9)
        monkeypatch.setattr(guard, "MAX_PAUSE", 0)
        with pytest.raises(RuntimeError, match="перегружена"):
            await guard.wait_for_capacity()
    asyncio.run(run())


def test_missing_pressure_during_wait_does_not_resume(monkeypatch):
    async def run():
        levels = iter([0.8, None])
        monkeypatch.setattr(guard, "pressure", lambda: next(levels))
        async def tick(_):
            pass
        monkeypatch.setattr(guard.asyncio, "sleep", tick)
        with pytest.raises(RuntimeError, match="Потерян доступ"):
            await guard.wait_for_capacity()
    asyncio.run(run())


def test_monitor_failure_reaps_quiet_process():
    async def run():
        children = []
        async def monitor(process):
            children.append(process)
            raise RuntimeError("pressure overload")
        with pytest.raises(RuntimeError, match="pressure overload"):
            await run_process(sys.executable, "-c", "import time; time.sleep(60)", monitor=monitor)
        assert children[0].returncode is not None
    asyncio.run(run())


def test_monitor_cancel_reaps_process():
    async def run():
        children = []
        ready = asyncio.Event()
        async def monitor(process):
            children.append(process)
            ready.set()
            await asyncio.Event().wait()
        task = asyncio.create_task(run_process(sys.executable, "-c", "import time; time.sleep(60)", monitor=monitor))
        await ready.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert children[0].returncode is not None
    asyncio.run(run())


def test_buffered_progress_preserves_pause_and_restores_actual_stage():
    async def run():
        events = []
        async def report(*event):
            events.append(event)
        progress = guard.ScanProgress(report)
        await progress("identify", 40)
        await progress("pressure", 0)
        await progress("identify", 42)
        await progress("resumed", 0)
        assert events == [("identify", 40), ("pressure", 40),
                          ("pressure", 42), ("identify", 42)]
    asyncio.run(run())


def test_preflight_pause_is_visible(monkeypatch):
    async def run():
        levels = iter([0.8, 0.5, 0.4])
        events = []
        monkeypatch.setattr(guard, "pressure", lambda: next(levels))
        async def tick(_):
            pass
        async def report(*event):
            events.append(event)
        monkeypatch.setattr(guard.asyncio, "sleep", tick)
        await guard.wait_for_capacity(report)
        assert events == [("pressure", 0), ("resumed", 0)]
    asyncio.run(run())


def test_cancel_does_not_resume_paused_scanner(monkeypatch):
    async def run():
        monkeypatch.setattr(guard, "pressure", lambda: 0.8)
        monkeypatch.setattr(signal, "SIGSTOP", 19, raising=False)
        monkeypatch.setattr(signal, "SIGCONT", 18, raising=False)
        ready = asyncio.Event()
        class Process:
            returncode = None
            signals = []
            def send_signal(self, value):
                self.signals.append(value)
                ready.set()
        process = Process()
        task = asyncio.create_task(guard.guard_process(process))
        await ready.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert process.signals == [signal.SIGSTOP]
    asyncio.run(run())


def test_monitor_setup_failure_reaps_process():
    async def run():
        children = []
        def monitor(process):
            children.append(process)
            raise RuntimeError("monitor setup failed")
        with pytest.raises(RuntimeError, match="monitor setup failed"):
            await run_process(sys.executable, "-c", "import time; time.sleep(60)", monitor=monitor)
        assert children[0].returncode is not None
    asyncio.run(run())


def test_parallel_waiters_keep_pause_until_last_resume():
    async def run():
        events = []
        async def report(*event):
            events.append(event)
        progress = guard.ScanProgress(report, "identify", 99)
        await progress("pressure", 0)
        await progress("pressure", 0)
        await progress("resumed", 0)
        assert events[-1] == ("pressure", 99)
        await progress("resumed", 0)
        assert events[-1] == ("identify", 99)
    asyncio.run(run())


def test_output_callback_failure_reaps_process():
    async def run():
        children = []
        async def monitor(process):
            children.append(process)
            await asyncio.Event().wait()
        async def output(chunk):
            raise RuntimeError("progress failed")
        with pytest.raises(RuntimeError, match="progress failed"):
            await run_process(sys.executable, "-u", "-c", "import time; print('ready'); time.sleep(60)",
                monitor=monitor, on_output=output)
        assert children[0].returncode is not None
    asyncio.run(run())
