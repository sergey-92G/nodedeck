import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import health, main
from app.database import Base, get_db
from app.models import Service, User


def service(**kwargs):
    values = dict(id=1, name="Test", host="192.0.2.1", port=8080, url="http://192.0.2.1:8080", protocol="http", is_online=True, health_fail_streak=0)
    return Service(**(values | kwargs))


def test_transitions_and_expiry():
    async def run():
        svc = service()
        assert health.availability(svc)["status"] == "unknown"
        with patch.object(health.settings, "health_offline_after_failures", 3):
            for expected in ("warning", "warning", "offline"):
                await health.apply_health_result(None, svc, False)
                assert health.availability(svc)["status"] == expected
            await health.apply_health_result(None, svc, True, "HTTP 503")
            assert health.availability(svc)["status"] == "warning"
            assert svc.health_fail_streak == 0
            await health.apply_health_result(None, svc, True)
            assert health.availability(svc)["status"] == "online"
            svc.last_checked = datetime.now(timezone.utc) - timedelta(seconds=181)
            assert health.availability(svc)["status"] == "unknown"
            assert health.availability(svc, 120)["status"] == "online"
    with patch("app.analytics.record_observation", AsyncMock()):
        asyncio.run(run())


def test_http_errors_remain_reachable_and_udp_never_uses_tcp():
    async def run():
        for code in (200, 401, 403, 404, 500, 503):
            real_client = httpx.AsyncClient
            transport = httpx.MockTransport(lambda request: httpx.Response(code, stream=httpx.ByteStream(b"")))
            with patch.object(health.httpx, "AsyncClient", side_effect=lambda **kw: real_client(**kw, transport=transport)):
                online, detail = await health._check_http_url("http://192.0.2.1")
            assert online
            assert bool(detail) == (code in (404, 500, 503))
        with patch.object(health, "_check_tcp_port", AsyncMock()) as tcp:
            svc = service(protocol="udp")
            online, detail = await health.check_service_online(svc)
            assert online is None
            await health.apply_health_result(None, svc, online, detail)
            assert health.availability(svc)["status"] == "unknown"
            tcp.assert_not_awaited()
        with patch.object(health, "_check_http_url", AsyncMock(return_value=(True, None))) as probe:
            await health.check_service_online(service(protocol="https", url=""))
            probe.assert_awaited_once_with("https://192.0.2.1:8080/")
    with patch("app.analytics.record_observation", AsyncMock()):
        asyncio.run(run())


def test_targeted_api_during_scan_and_deleted_service(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "availability.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as db:
            db.add_all([service(), service(id=2, port=8081)])
            await db.commit()
        async def dependency():
            async with factory() as db:
                yield db
        main.app.dependency_overrides[get_db] = dependency
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username="test", password_hash="unused")
        entered, release = asyncio.Event(), asyncio.Event()
        async def probe(svc):
            entered.set()
            await release.wait()
            return True, None
        try:
            with patch.object(main, "async_session", factory), patch.object(main, "_scan_in_progress", return_value=True), patch.object(health, "check_service_online", probe):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                    assert (await client.post("/api/services/health-check", json={"service_ids":[]})).status_code == 422
                    assert (await client.post("/api/services/health-check", json={"service_ids":[999]})).status_code == 404
                    response = await client.post("/api/services/health-check", json={"service_ids":[1]})
                    assert response.status_code == 202 and response.json()["started"]
                    await asyncio.wait_for(entered.wait(), 2)
                    rows = (await client.get("/api/services")).json()
                    assert next(row for row in rows if row["id"] == 1)["availability"]["checking"]
                    assert (await client.post("/api/services/health-check")).json()["skipped"] == "already_running"
                    # Concurrent deletion must not resurrect a service or fail the pass.
                    async with factory() as db:
                        await db.delete(await db.get(Service, 1))
                        await db.commit()
                    release.set()
                    await main.manual_health_task
                    async with factory() as db:
                        assert await db.get(Service, 1) is None
                        assert (await db.get(Service, 2)).last_checked is None
                    assert not health.health_check_in_progress()
                    assert not health._checking_ids
        finally:
            release.set()
            if main.manual_health_task:
                await main.manual_health_task
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())


def test_discovery_preserves_health_and_endpoint_edit_invalidates_it(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "discovery-health.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        checked = datetime.now(timezone.utc)
        async with factory() as db:
            db.add(service(customized=True, is_online=False, health_fail_streak=3, last_checked=checked, health_detail="Нет ответа от сервиса"))
            await db.commit()
        async def dependency():
            async with factory() as db:
                yield db
        main.app.dependency_overrides[get_db] = dependency
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username="test", password_hash="unused")
        try:
            with patch.object(main, "async_session", factory), patch.object(main, "lookup_mac_for_ip", AsyncMock(return_value=None)):
                await main._upsert_service(main.DiscoveredService(host="192.0.2.1", port=8080, name="Detected", url="http://192.0.2.1:8080", protocol="http", icon="globe"))
                async with factory() as db:
                    svc = await db.get(Service, 1)
                    assert not svc.is_online
                    assert svc.health_fail_streak == 3
                    assert svc.last_checked.replace(tzinfo=timezone.utc) == checked
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                    assert (await client.patch("/api/services/1", json={"url":"https://192.0.2.1:8443"})).status_code == 200
                    rows = (await client.get("/api/services")).json()
                    assert rows[0]["availability"]["status"] == "unknown"
                    assert rows[0]["last_checked"] is None
        finally:
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())
