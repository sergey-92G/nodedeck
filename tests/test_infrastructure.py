import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main, devices, scanner
from app.database import Base, get_db
from app.device_schemas import DeviceSpec
from app.models import Device, DeviceAction, User
from app.wol import build_magic_packet


def test_ssh_on_arbitrary_port_without_commands():
    async def run():
        reader = SimpleNamespace(read=AsyncMock(return_value=b'SSH-2.0-OpenSSH_9.0\r\n'))
        writer = SimpleNamespace(close=Mock(), wait_closed=AsyncMock())
        with patch.object(scanner.asyncio, 'open_connection', AsyncMock(return_value=(reader,writer))):
            item = await scanner._identify_banner(scanner._tcp_fallback_service('192.0.2.20', 45678, protocol='tcp'))
        assert item.protocol == 'ssh'
        assert item.detection['confidence'] == 'confirmed'
        writer.close.assert_called_once()
    asyncio.run(run())


def test_wol_packet_and_validation():
    assert build_magic_packet('00:11:22:33:44:55') == b'\xff'*6 + bytes.fromhex('001122334455')*16
    assert devices.broadcast_address('192.168.10.20','255.255.252.0') == '192.168.11.255'
    for extra in [{'mac_address':'invalid'}, {'netmask':'255.0.255.0'}, {'check_ports':[65536]}, {'host':'192.168.1.255'}, {'wol_port':0}]:
        with pytest.raises(ValueError):
            DeviceSpec.model_validate({'name':'test','host':'192.168.1.20','mac_address':'00:11:22:33:44:55',**extra})


def test_devices_and_protocol_roundtrip(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "infra.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async def db():
            async with factory() as session:
                yield session
        main.app.dependency_overrides[get_db] = db
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username='test',password_hash='unused')
        try:
            with patch.object(main,'async_session',factory), patch.object(devices,'async_session',factory), patch.object(main,'lookup_mac_for_ip',AsyncMock(return_value=None)):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
                    r = await client.post('/api/services',json={'name':'Example','url':'http://192.0.2.20:45678'})
                    assert r.status_code == 200,r.text
                    assert isinstance(r.json()['id'], int)
                    await main._upsert_service(scanner.DiscoveredService(host='192.0.2.20',port=45678,name='Updated',url='http://192.0.2.20:45678',protocol='http',icon='globe',detection={'confidence':'confirmed','evidence':'Ответ HTTP'}))
                    rows = (await client.get('/api/services')).json()
                    assert rows[0]['protocol'] == 'http'
                    assert not {'category', 'classification', 'kind_override'} & rows[0].keys()
                    payload={'name':'Server','host':'192.0.2.20','mac_address':'00:11:22:33:44:55','check_ports':[22]}
                    r = await client.post('/api/devices',json=payload)
                    assert r.status_code == 200,r.text
                    did = r.json()['id']
                    assert (await client.post('/api/devices',json=payload)).status_code == 409
                    # Already reachable: no packet is sent. Real socket calls forbidden.
                    with patch.object(devices,'reachable',AsyncMock(return_value=True)), patch.object(devices,'send_magic_packet') as send:
                        r = await client.post(f'/api/devices/{did}/wake')
                        assert r.status_code == 202,r.text
                        await asyncio.gather(*list(devices.tasks.values()))
                        send.assert_not_called()
                        assert (await client.post(f'/api/devices/{did}/wake')).status_code == 409
                    assert (await client.get('/api/devices')).json()[0]['status'] == 'online'
                    assert (await client.post(f'/api/devices/{did}/shutdown')).status_code == 422
                    backup = (await client.get('/api/settings/export')).json()
                    assert backup['devices'][0]['mac_address'] == payload['mac_address']
                    assert backup['services'][0]['detection']['confidence'] == 'confirmed'
                    # Interrupted jobs remain unknown; recovery never dispatches packets.
                    async with factory() as session:
                        d = await session.get(Device,did);d.status='waking'
                        session.add(DeviceAction(device_id=did,device_name=d.name,action='wake'))
                        await session.commit()
                    with patch.object(devices,'send_magic_packet') as send:
                        await devices.recover_actions();send.assert_not_called()
                    assert (await client.get('/api/devices')).json()[0]['status'] == 'unknown'
                    assert (await client.get('/api/devices/actions')).json()[0]['status'] == 'interrupted'
                    updated = await client.put(f'/api/devices/{did}', json={**payload, 'name':'Renamed', 'wake_timeout':45})
                    assert updated.status_code == 200
                    assert updated.json()['wake_timeout'] == 45
                    with patch.object(devices,'reachable',AsyncMock(return_value=False)), patch.object(devices,'send_magic_packet') as send:
                        assert (await client.post(f'/api/devices/{did}/check')).status_code == 202
                        await asyncio.gather(*list(devices.tasks.values()))
                        send.assert_not_called()
                    assert (await client.get('/api/devices')).json()[0]['status'] == 'unreachable'
                    assert (await client.delete(f'/api/devices/{did}')).status_code == 200
                    assert (await client.get('/api/devices')).json() == []
                    assert (await client.post(f'/api/devices/{did}/wake')).status_code == 404
                    main.app.dependency_overrides.pop(main.get_current_user)
                    assert (await client.get('/api/devices')).status_code == 401
                    assert (await client.post(f'/api/devices/{did}/wake')).status_code == 401
        finally:
            await devices.stop_actions()
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())


@pytest.mark.parametrize('after_send,expected', [(True,'completed'),(False,'timeout'),(False,'failed')])
def test_wake_waits_for_response(tmp_path,after_send,expected):
    async def run():
        engine=create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "wake.db"}')
        factory=async_sessionmaker(engine,expire_on_commit=False)
        async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)
        async with factory() as db:
            device=Device(name='server',host='192.0.2.20',mac_address='00:11:22:33:44:55',wake_timeout=0 if not after_send else 5)
            db.add(device);await db.flush()
            action=DeviceAction(device_id=device.id,device_name='server',action='wake')
            db.add(action);await db.commit()
        with patch.object(devices,'async_session',factory),patch.object(devices,'reachable',AsyncMock(side_effect=[False,after_send])),patch.object(devices,'send_magic_packet') as send,patch.object(devices.asyncio,'sleep',AsyncMock()):
            if expected == 'failed':
                send.side_effect = OSError('Network unavailable')
            await devices.perform(action.id,device.id,'wake')
            send.assert_called_once_with(device.mac_address,broadcast_ip='192.0.2.255',port=9)
        async with factory() as db:
            action=await db.get(DeviceAction,action.id)
            assert action.status==expected
            assert (await db.get(Device,device.id)).status==('unknown' if expected=='failed' else 'online' if after_send else 'unreachable')
        await engine.dispose()
    asyncio.run(run())
