import asyncio
from app.scan_activity import current_activity, track_activity


def test_parallel_activity_and_cancellation_cleanup():
    async def run():
        state = []
        token = current_activity.set(state)
        ready = asyncio.Event()
        async def worker():
            with track_activity(["192.0.2.1"], [443], "identify"):
                ready.set()
                await asyncio.Event().wait()
        try:
            task = asyncio.create_task(worker())
            await ready.wait()
            assert state == [{"hosts": ["192.0.2.1"], "ports": [443], "kind": "identify"}]
            isolated = []
            other = current_activity.set(isolated)
            with track_activity(["192.0.2.2"], [80]):
                assert len(state) == len(isolated) == 1
            current_activity.reset(other)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            assert not state and not isolated
        finally:
            current_activity.reset(token)
    asyncio.run(run())
