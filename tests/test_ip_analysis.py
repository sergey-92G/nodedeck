"""Probe failures must never be reported as available addresses."""
import asyncio
from types import SimpleNamespace
import pytest
from app import ip_analysis as network


@pytest.mark.asyncio
@pytest.mark.parametrize('code,output,expected', [(0, b'reply', 'responding'), (1, b'1 packets transmitted, 0 received, 100% packet loss', 'candidate'), (1, b'Time to live exceeded\n1 packets transmitted, 0 received, +1 errors, 100% packet loss', 'unknown'), (1, b'', 'unknown'), (1, b'100% packet loss', 'unknown'), (1, b'Destination Host Unreachable', 'unknown'), (2, b'', 'unknown')])
async def test_linux_probe(monkeypatch, code, output, expected):
    monkeypatch.setattr(network, 'os', SimpleNamespace(name='posix', environ={}))

    class Process:
        returncode = code

        async def communicate(self):
            return output, None

    async def spawn(*args, **kwargs):
        assert args[-1] == '192.168.1.5'
        assert 'shell' not in kwargs
        return Process()

    monkeypatch.setattr(network.asyncio, 'create_subprocess_exec', spawn)
    assert await network.probe('192.168.1.5') == expected


@pytest.mark.asyncio
async def test_missing_probe(monkeypatch):
    async def spawn(*args, **kwargs):
        raise FileNotFoundError()
    monkeypatch.setattr(network.asyncio, 'create_subprocess_exec', spawn)
    assert await network.probe('192.168.1.5') == 'unknown'


@pytest.mark.asyncio
async def test_cancelled_probe_reaps_child(monkeypatch):
    started = asyncio.Event()

    class Process:
        returncode = None
        killed = False
        waited = False

        async def communicate(self):
            started.set()
            await asyncio.Event().wait()

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            self.waited = True

    child = Process()

    async def spawn(*args, **kwargs):
        return child

    monkeypatch.setattr(network.asyncio, 'create_subprocess_exec', spawn)
    task = asyncio.create_task(network.probe('192.168.1.5'))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert child.killed and child.waited


@pytest.mark.asyncio
async def test_probe_stderr_is_not_a_candidate(monkeypatch):
    monkeypatch.setattr(network, 'os', SimpleNamespace(name='posix', environ={}))

    class Process:
        returncode = 1

        async def communicate(self):
            return b'1 packets transmitted, 0 received, 100% packet loss', b'ping: sendmsg: Operation not permitted'

    async def spawn(*args, **kwargs):
        return Process()

    monkeypatch.setattr(network.asyncio, 'create_subprocess_exec', spawn)
    assert await network.probe('192.168.1.5') == 'unknown'
