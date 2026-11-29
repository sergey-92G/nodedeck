"""Bounded subprocess execution with cancellation and no shell interpolation."""
import asyncio
import os
import sys


async def run_process(*args: str, timeout: float = 120, limit: int = 16_000_000, on_output=None, terminal: bool = False, monitor=None) -> bytes:
    master = slave = None
    process = None
    try:
        if terminal and os.name == "posix":
            import pty
            master, slave = pty.openpty()
            # Establish the controlling terminal inside the child, then replace
            # it with Nmap. The PID remains the one killed on timeout/cancel.
            args = (sys.executable, "-c",
                    "import fcntl,os,sys,termios; os.setsid(); "
                    "fcntl.ioctl(0,termios.TIOCSCTTY,0); "
                    "os.execvp(sys.argv[1],sys.argv[1:])", *args)
        process = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            stdin=slave if slave is not None else asyncio.subprocess.DEVNULL,
        )
    finally:
        if slave is not None:
            os.close(slave)
        if process is None and master is not None:
            os.close(master)
    watcher = None
    async def collect():
        async with asyncio.timeout(timeout):
            output = bytearray()
            while chunk := await process.stdout.read(65536):
                output.extend(chunk)
                if len(output) > limit:
                    raise RuntimeError("Process output limit exceeded")
                if on_output:
                    await on_output(chunk)
            if await process.wait():
                raise RuntimeError("External command failed")
            return bytes(output)
    reader = asyncio.create_task(collect())
    try:
        watcher = asyncio.create_task(monitor(process)) if monitor else None
        if watcher:
            done, _ = await asyncio.wait({reader, watcher}, return_when=asyncio.FIRST_COMPLETED)
            if watcher in done:
                await watcher
        return await reader
    finally:
        # Kill even a SIGSTOP'ed child before awaiting any callback cleanup.
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        reader.cancel()
        if watcher:
            watcher.cancel()
        await asyncio.gather(reader, *([watcher] if watcher else []), return_exceptions=True)
        await process.wait()
        if master is not None:
            os.close(master)
