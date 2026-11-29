import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.database import Base, get_db
from app.models import ApiKey, ScanJob, User
from app.scanner import DiscoveredService
from app.vault import encrypt_secret, decrypt_secret


def test_scan_snapshots_and_vault(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "test.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async def db():
            async with factory() as session:
                yield session
        main.app.dependency_overrides[get_db] = db
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username="test", password_hash="unused")
        async def scan(*args, **kwargs):
            item = DiscoveredService(host="192.0.2.10", port=8006, name="Proxmox", url="https://192.0.2.10:8006", protocol="https", icon="server")
            await kwargs['service_callback'](item)
            item.name = "Proxmox VE"
            await kwargs['service_callback'](item)
            raise asyncio.CancelledError
        try:
            async with factory() as session:
                session.add_all([ScanJob(id=1, cidr="192.0.2.10/32"), ScanJob(id=2, cidr="192.0.2.0/24", found_count=4)])
                await session.commit()
            with patch.object(main, 'async_session', factory), patch.object(main, 'scan_networks', scan), patch.object(main, '_upsert_service', AsyncMock(return_value=("192.0.2.10",8006))):
                with pytest.raises(asyncio.CancelledError):
                    await main._execute_scan(1, ["192.0.2.10/32"])
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                result = await client.get('/api/scans/1/findings')
                assert result.status_code == 200, result.text
                assert len(result.json()) == 1
                assert result.json()[0]['name'] == 'Proxmox VE'
                assert (await client.get('/api/scans/2/findings')).json() == []
                assert (await client.get('/api/scans/999/findings')).status_code == 404
                for secret in ('123', 'a-long-secret-value'):
                    result = await client.post('/api/keys', json={'name':'Test', 'secret':secret})
                    assert result.status_code == 200, result.text
                    assert secret not in result.text
                    key_id = result.json()['id']
                    async with factory() as session:
                        key = await session.get(ApiKey, key_id)
                        assert secret not in key.secret_encrypted
                        assert decrypt_secret(key.secret_encrypted) == secret
                        if len(secret) <= 4:
                            assert not key.secret_hint
                    reveal = await client.get(f'/api/keys/{key_id}/reveal')
                    assert reveal.json()['secret'] == secret
                    assert reveal.headers['cache-control'] == 'no-store'
                main.app.dependency_overrides.pop(main.get_current_user)
                assert (await client.get('/api/scans/1/findings')).status_code == 401
                assert (await client.get('/api/keys')).status_code == 401
        finally:
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())


def test_fernet_integrity():
    token = encrypt_secret('секрет')
    assert decrypt_secret(token) == 'секрет'
    assert encrypt_secret('секрет') != token
    with pytest.raises(ValueError):
        decrypt_secret(token[:20] + ('A' if token[20] != 'A' else 'B') + token[21:])
