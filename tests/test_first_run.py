import asyncio
import json
from io import BytesIO
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.auth import verify_password
from app.database import Base, get_db
from app.models import AppSettings, User


def test_first_run_setup_is_atomic_and_survives_restart(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "setup.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async def db():
            async with factory() as session:
                yield session
        main.app.dependency_overrides[get_db] = db
        try:
            with patch.object(main, 'engine', engine), patch.object(main, 'async_session', factory), \
                 patch.object(main, '_ensure_local_host_service', AsyncMock()), \
                 patch.object(main, '_sanitize_stored_urls', AsyncMock()), \
                 patch.object(main, '_cancel_stale_scan_jobs', AsyncMock()), \
                 patch.object(main.settings, 'seed_demo', False), \
                 patch.object(main, 'get_detected_cidrs', return_value=['192.168.50.0/24']):
                await main.init_db()
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://localhost') as client:
                    assert (await client.get('/api/auth/setup')).json()['setup_required'] is True
                    assert (await client.get('/api/services')).status_code == 401
                    assert (await client.post('/api/auth/login', json={'username':'admin','password':'changeme'})).status_code == 401
                    valid = {'username':'owner', 'password':'test-password-42', 'password_confirm':'test-password-42', 'scan_cidr':'192.168.50.17/24'}
                    for change in [{'scan_cidr':''}, {'scan_cidr':'bad'}, {'scan_cidr':'10.0.0.0/8'}, {'scan_cidr':'::1/128'}, {'username':'x'}, {'username':'bad name'}, {'password':'short','password_confirm':'short'}, {'password_confirm':'mismatch'}, {'password':'я'*40,'password_confirm':'я'*40}, {'password':' '*8,'password_confirm':' '*8}]:
                        assert (await client.post('/api/auth/setup',json={**valid,**change})).status_code == 422
                    assert (await client.get('/api/auth/setup')).json()['setup_required'] is True
                    # Separate connections serialize competing first-user requests in SQLite.
                    results = await asyncio.gather(*[client.post('/api/auth/setup', json={**valid,'username':name}) for name in ['owner','other']])
                    assert sorted(r.status_code for r in results) == [201,409]
                    assert (await client.get('/api/auth/setup')).json()['setup_required'] is False
                    assert (await client.get('/api/auth/me')).status_code == 200
                    username = (await client.get('/api/auth/me')).json()['username']
                    assert (await client.post('/api/auth/setup',json=valid)).status_code == 409
                    await main.init_db()
                    async with factory() as session:
                        users = (await session.scalars(select(User))).all()
                        assert len(users) == 1
                        assert users[0].username == username
                        assert users[0].password_hash != valid['password']
                        assert verify_password(valid['password'],users[0].password_hash)
                        assert (await session.scalar(select(AppSettings))).admin_password_user_set is True
                        assert (await session.scalar(select(AppSettings))).scan_cidr_default == '192.168.50.0/24'
                        assert (await session.scalar(select(AppSettings))).discovery_enabled is False
                        assert await main._admin_ready(session)
                    assert (await client.post('/api/auth/login',json={'username':username,'password':valid['password']})).status_code == 200
                    current = (await client.get('/api/settings')).json()
                    assert current['title'] == 'NodeDeck'
                    assert current['about_project'].startswith('NodeDeck')
                    for prior_name in ('NetDash', 'LanSvod'):
                        async with factory() as session:
                            saved = await session.scalar(select(AppSettings))
                            saved.title = prior_name
                            saved.about_project = current['about_project'].replace('NodeDeck', prior_name, 1)
                            await session.commit()
                        shown = (await client.get('/api/settings')).json()
                        assert shown['title'] == 'NodeDeck'
                        assert shown['about_project'] == current['about_project']
                    async with factory() as session:
                        saved = await session.scalar(select(AppSettings))
                        saved.title = 'My private dashboard'
                        saved.about_project = 'User-written description'
                        await session.commit()
                    shown = (await client.get('/api/settings')).json()
                    assert shown['title'] == 'My private dashboard'
                    assert shown['about_project'] == 'User-written description'

                    extension = await client.get('/api/browser/extension.zip')
                    assert extension.status_code == 200
                    assert extension.headers['Content-Disposition'] == 'attachment; filename="nodedeck-chrome.zip"'
                    with ZipFile(BytesIO(extension.content)) as archive:
                        manifest = json.loads(archive.read('manifest.json'))
                        assert manifest['name'].startswith('NodeDeck')
                        assert 'NodeDeck' in manifest['action']['default_title']
                        popup = archive.read(manifest['action']['default_popup']).decode()
                        assert 'NodeDeck' in popup
                        assert manifest['background']['service_worker'] in archive.namelist()
                    client.cookies.clear()
                    assert (await client.post('/api/auth/setup',json=valid)).status_code == 409
                    assert (await client.get('/api/auth/me')).status_code == 401
        finally:
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())


def test_existing_custom_user_closes_setup(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "existing.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as session:
            session.add(User(username='existing-owner',password_hash=main.hash_password('existing-password')))
            await session.commit()
            assert await main._admin_ready(session)
            assert len((await session.scalars(select(User))).all()) == 1
        await engine.dispose()
    asyncio.run(run())
