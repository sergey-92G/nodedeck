import asyncio
from unittest.mock import AsyncMock, PropertyMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from fastapi import HTTPException

from app import maintenance_jobs as jobs
from app.schemas import EnrichRequest


@pytest_asyncio.fixture
async def job_store(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'jobs.db').as_posix()}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(jobs, "async_session", sessions)
    monkeypatch.setattr(jobs, "admission_closed", lambda: False)
    async with engine.begin() as conn:
        await conn.run_sync(jobs.MaintenanceJob.__table__.create)
    yield sessions
    await jobs.stop()
    await engine.dispose()


@pytest.mark.asyncio
async def test_job_concurrency_results_and_sanitized_errors(job_store):
    gate = asyncio.Event()

    async def action():
        await gate.wait()
        return {"checked": 2}

    first = await jobs.start("test", action)
    with pytest.raises(HTTPException) as exc:
        await jobs.start("test", action)
    assert exc.value.status_code == 409
    task = jobs._tasks[first["job_id"]]
    gate.set()
    await task
    assert first["state"] == "running"

    async def fail():
        raise ValueError("private-token")

    second = await jobs.start("test", fail)
    await jobs._tasks[second["job_id"]]
    assert (await jobs.status("test", first["job_id"]))["result"] == {"checked": 2}
    latest = await jobs.status("test")
    assert latest["job_id"] == second["job_id"]
    assert latest["state"] == "failed"
    assert "private-token" not in str(latest)
    with pytest.raises(HTTPException) as exc:
        await jobs.status("other", first["job_id"])
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_job_timeout_and_shutdown(job_store):
    async def pending():
        await asyncio.Event().wait()

    with patch.object(jobs, "TIMEOUT", 0):
        started = await jobs.start("timeout", pending)
        await jobs._tasks[started["job_id"]]
    assert (await jobs.status("timeout"))["state"] == "failed"
    await jobs.start("cancel", pending)
    await jobs.stop()
    assert (await jobs.status("cancel"))["state"] == "cancelled"


@pytest.mark.asyncio
async def test_job_recovery_and_expiry(job_store):
    async with job_store() as db:
        recent = jobs._now()
        db.add_all([
            jobs.MaintenanceJob(job_id="a" * 32, kind="test", state="running", started_at=recent),
            jobs.MaintenanceJob(job_id="b" * 32, kind="test", state="completed", result=2,
                                started_at=recent - 2 * jobs.RETENTION, finished_at=recent - 2 * jobs.RETENTION),
        ])
        await db.commit()
    await jobs.recover()
    result = await jobs.status("test", "a" * 32)
    assert result["state"] == "interrupted"
    assert "result" not in result
    with pytest.raises(HTTPException) as exc:
        await jobs.status("test", "b" * 32)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("policy,expected", [("passive", "run_passive_discovery_cycle"), ("adaptive", "run_discovery_cycle"), ("scheduled", "run_scheduled_full_scan"), ("on_demand", "run_scheduled_full_scan")])
async def test_discovery_policy_dispatch(policy, expected, job_store, monkeypatch):
    from app import main

    monkeypatch.setattr(main.app.state, "maintenance_ready", True, raising=False)
    action = AsyncMock(return_value=1)
    with patch.object(type(main.settings), "effective_discovery_policy", new_callable=PropertyMock, return_value=policy), patch.object(main.settings, "scan_disabled", False), patch.object(main, expected, action):
        started = await main.trigger_discovery_cycle(None)
        await jobs._tasks[started["job_id"]]
        action.assert_awaited_once()


def test_disabled_discovery_and_removed_contracts():
    from app import main

    async def run():
        with patch.object(main.settings, "scan_disabled", True):
            with pytest.raises(HTTPException) as exc:
                await main.trigger_discovery_cycle(None)
            assert exc.value.status_code == 403
        with patch.object(main.settings, "scan_disabled", False), patch.object(type(main.settings), "effective_discovery_policy", new_callable=PropertyMock, return_value="adaptive"), patch.object(main, "_scan_in_progress", return_value=True):
            with pytest.raises(HTTPException) as exc:
                await main.trigger_discovery_cycle(None)
            assert exc.value.status_code == 409
    asyncio.run(run())
    paths = main.app.openapi()["paths"]
    for path in ("/api/services/import/homer", "/api/scan/ui-attempt", "/api/discovery/passive-cycle", "/api/network/arp-lookup", "/api/mcp/audit", "/api/mcp/card-access"):
        assert path not in paths
    for ids in ([], [0], [-1], list(range(1, 102))):
        with pytest.raises(ValueError):
            EnrichRequest(service_ids=ids)


def test_network_info_read_does_not_probe_or_write():
    from app import main

    async def run():
        from types import SimpleNamespace
        db = AsyncMock()
        db.get.return_value = SimpleNamespace(host="192.0.2.1", mac_address=None)
        with patch.object(main, "lookup_mac_for_ip", AsyncMock()) as lookup:
            result = await main.service_network_info(1, db, None)
        assert not result.found
        lookup.assert_not_awaited()
        db.commit.assert_not_awaited()
    asyncio.run(run())
