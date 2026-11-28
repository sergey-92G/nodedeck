import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import devices, main, power
from app.database import Base, get_db
from app.models import Device, DeviceAction, User


def test_provider_arguments_and_temporary_credentials():
    async def run():
        files = []
        async def execute(*args, **kwargs):
            assert "private-test-password" not in str(args)
            if args[0] == "net":
                path = Path(args[args.index("-A") + 1])
                assert "private-test-password" in path.read_text()
                files.append(path)
                assert "-f" not in args and "-r" not in args
            else:
                assert "StrictHostKeyChecking=yes" in args
                path = Path(args[args.index("-f") + 1])
                files.append(path)
                assert args[-1] == "sudo -n /sbin/shutdown -h now"
            return b""
        with patch.object(power, "run_process", execute):
            for method in ("ssh", "windows_rpc"):
                config = power.PowerConfig(method=method, username="operator", password="private-test-password", host_key="ssh-ed25519 AAAAtest")
                await power.send_shutdown("192.0.2.20", config)
        assert all(not path.exists() for path in files)
        requests = []
        def respond(request):
            requests.append(request)
            return httpx.Response(200, json={"data": None})
        real_client = httpx.AsyncClient
        with patch.object(power.httpx, "AsyncClient", side_effect=lambda **kw: real_client(**kw, transport=httpx.MockTransport(respond))):
            await power.send_shutdown("192.0.2.20", power.PowerConfig(method="proxmox", username="operator@pve!power", password="secret", node="pve", port=8006))
        assert str(requests[0].url) == "https://192.0.2.20:8006/api2/json/nodes/pve/status"
        assert requests[0].content == b"command=shutdown"
    asyncio.run(run())


def test_power_api_encryption_and_shutdown_state_machine(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "power.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async def get_session():
            async with factory() as db:
                yield db
        main.app.dependency_overrides[get_db] = get_session
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username="test", password_hash="unused")
        try:
            with patch.object(devices, "async_session", factory):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                    device = (await client.post('/api/devices', json={"name":"test", "host":"192.0.2.20", "mac_address":"00:11:22:33:44:55"})).json()
                    url = f'/api/devices/{device["id"]}'
                    config = {"method":"windows_rpc", "username":"operator", "password":"private-test-password"}
                    result = await client.put(url + '/power', json=config)
                    assert result.status_code == 200, result.text
                    rejected = await client.put(url + '/power', json={**config, 'username': '-bad'})
                    assert rejected.status_code == 422
                    assert 'private-test-password' not in rejected.text
                    assert result.json()['has_password']
                    assert 'private-test-password' not in result.text and '"password"' not in result.text
                    async with factory() as db:
                        profile = await db.get(power.PowerProfile, device['id'])
                        assert 'private-test-password' not in profile.configuration
                        assert power.decode(profile).password == 'private-test-password'
                    assert (await client.put(url + '/power', json={**config, "password":""})).json()['has_password']
                    ssh = {"method": "ssh", "username": "operator", "host_key": "ssh-ed25519 AAAAtest", "private_key": "test-key"}
                    assert (await client.put(url + '/power', json=ssh)).status_code == 200
                    replaced = await client.put(url + '/power', json={**ssh, "private_key": "", "password": "new-secret"})
                    assert replaced.status_code == 200
                    assert replaced.json()['has_password'] and not replaced.json()['has_private_key']
                    replaced = await client.put(url + '/power', json={**config, "clear_credentials": True})
                    assert replaced.status_code == 200 and replaced.json()['has_password']
                    with patch.object(devices, 'reachable', AsyncMock(side_effect=[True, False, True, False, False, False])), patch.object(devices, 'send_shutdown', AsyncMock()) as shutdown, patch.object(devices.asyncio, 'sleep', AsyncMock()):
                        result = await client.post(url + '/shutdown')
                        assert result.status_code == 202, result.text
                        await asyncio.gather(*list(devices.tasks.values()))
                        shutdown.assert_awaited_once()
                    async with factory() as db:
                        state = await db.get(Device, device['id'])
                        assert state.status == 'unreachable'
                        action = await db.get(DeviceAction, result.json()['id'])
                        assert action.status == 'completed'
                    assert (await client.post(url + '/shutdown')).status_code == 409
                    # Rebinding the device must never reuse the previous host's credentials.
                    await client.put(url, json={"name":"test", "host":"192.0.2.21", "mac_address":"00:11:22:33:44:55"})
                    assert (await client.get(url + '/power')).json()['method'] == 'disabled'
                    main.app.dependency_overrides.pop(main.get_current_user)
                    assert (await client.get(url + '/power')).status_code == 401
        finally:
            await devices.stop_actions()
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())


def test_profile_rejects_injection_and_missing_credentials():
    for change in ({"username":"-option"}, {"password":"a\nusername = root"}, {"node":"../status"}):
        with pytest.raises(ValueError):
            power.PowerConfig(**change)
    with pytest.raises(ValueError):
        power.PowerConfig(method="ssh", username="test", password="test").require_ready()


def test_no_legacy_power_routes():
    paths = {route.path for route in main.app.routes}
    assert '/api/services/{service_id}/wol' not in paths
    assert '/api/services/{service_id}/sleep' not in paths
