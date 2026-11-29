import asyncio
import os
import sys
from unittest.mock import patch

import pytest

from app import processes


@pytest.mark.skipif(os.name != 'posix', reason='Controlling terminals are used in the Linux container')
def test_terminal_child_is_reaped_and_descriptors_closed_on_timeout_and_cancel():
    async def run():
        children=[]
        real=asyncio.create_subprocess_exec
        async def launch(*args,**kwargs):
            child=await real(*args,**kwargs)
            children.append(child)
            return child
        with patch.object(processes.asyncio,'create_subprocess_exec',launch):
            result=await processes.run_process(sys.executable,'-c','import os; print(os.isatty(0)); print(os.open("/dev/tty",os.O_RDONLY)>0)',terminal=True)
            assert result.splitlines()==[b'True',b'True']
            with pytest.raises(TimeoutError):
                await processes.run_process(sys.executable,'-c','import time;time.sleep(30)',terminal=True,timeout=.2)
            assert children[-1].returncode is not None
            ready=asyncio.Event()
            async def output(chunk):ready.set()
            task=asyncio.create_task(processes.run_process(sys.executable,'-u','-c','import time;print("ready");time.sleep(30)',terminal=True,on_output=output))
            await asyncio.wait_for(ready.wait(),5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):await task
            assert children[-1].returncode is not None
    before=len(os.listdir('/proc/self/fd'))
    asyncio.run(run())
    assert len(os.listdir('/proc/self/fd'))==before
