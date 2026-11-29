import asyncio

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.database import Base, get_db
from app.models import ApiKey, Service, User


def test_credentials_and_transfer(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "vault.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async def db():
            async with factory() as session:
                yield session

        main.app.dependency_overrides[get_db] = db
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username="test", password_hash="unused")
        try:
            async with factory() as session:
                session.add_all([
                    Service(id=1, name="Web", url="https://example.invalid:8443/", host="example.invalid", port=8443),
                    Service(id=2, name="Other", url="https://example.invalid/", host="example.invalid", port=443),
                ])
                await session.commit()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                for kind in ("password", "ssh"):
                    response = await client.post('/api/keys', json={"name": kind, "kind": kind, "secret": "private-value", "passphrase": "private-phrase" if kind == "ssh" else None, "service_ids": [1, 2]})
                    assert response.status_code == 200, response.text
                    assert "private-value" not in response.text
                rows = (await client.get('/api/keys')).json()
                assert len(rows) == 2
                key_id = rows[0]['id']
                assert set(rows[0]['service_ids']) == {1, 2}
                assert (await client.put(f'/api/keys/{key_id}/links', json={'service_ids': [2]})).status_code == 200
                assert len((await client.get('/api/keys')).json()) == 2
                assert (await client.put(f'/api/keys/{key_id}/links', json={'service_ids': [999]})).status_code == 422
                async with factory() as session:
                    for key in (await session.scalars(select(ApiKey))).all():
                        assert "private-value" not in key.secret_encrypted

                csv = 'name,url,username,password\nAccount,https://example.invalid:8443/login,admin,browser-secret\nOther,http://example.invalid:8443/,admin,another-secret\n'
                preview = await client.post('/api/keys/import/preview', json={'text': csv})
                assert preview.status_code == 200, preview.text
                assert 'browser-secret' not in preview.text
                data = preview.json()
                assert data[0]['service_ids'] == [1]
                assert data[1]['service_ids'] == []
                invalid = await client.post('/api/keys/import/apply', json={'text': csv, 'selections': {'0': [1], '1': [999]}})
                assert invalid.status_code == 422, invalid.text
                assert len((await client.get('/api/keys')).json()) == 2
                imported = await client.post('/api/keys/import/apply', json={'text': csv, 'selections': {'0': [1]}})
                assert imported.status_code == 200, imported.text
                assert (await client.post('/api/keys/import/preview', json={'text': csv})).json()[0]['status'] == 'duplicate'

                plain = await client.post('/api/transfer/export', json={})
                assert plain.status_code == 200, plain.text
                assert plain.json()['credentials'] == []
                assert 'private-value' not in plain.text
                encrypted = await client.post('/api/transfer/export', json={'password': 'test-export-password'})
                assert encrypted.status_code == 200, encrypted.text
                assert 'browser-secret' not in encrypted.text
                assert (await client.post('/api/transfer/import', json={'document': encrypted.json(), 'password': 'incorrect-password'})).status_code == 422
                template = await client.get('/api/transfer/template')
                assert template.status_code == 200
                assert 'attachment' in template.headers['content-disposition']
                assert (await client.post('/api/transfer/import', json={'document': template.json()})).status_code == 422
                filled = template.json()
                filled['credentials'] = []
                result = await client.post('/api/transfer/import', json={'document': filled})
                assert result.status_code == 200, result.text
                assert result.json()['cards'] == len(filled['cards'])
                repeat = await client.post('/api/transfer/import', json={'document': filled})
                assert repeat.status_code == 200, repeat.text
                assert repeat.json()['cards'] == 0
                backup = await client.post('/api/transfer/vault-export', json={'password': 'test-export-password'})
                restored = await client.post('/api/transfer/import', json={'document': backup.json(), 'password': 'test-export-password'})
                assert restored.status_code == 200, restored.text
                assert restored.json()['credentials'] == 0
                standalone = {"format": "netdash-cards", "version": 1, "cards": [],
                              "groups": [{"ref": "empty", "name": "Empty import group", "parent": None}],
                              "credentials": [{"name": "Standalone API", "kind": "api_key",
                                               "secret": "test-api-secret", "cards": []}]}
                preview = await client.post('/api/transfer/preview', json={'document': standalone})
                assert preview.status_code == 200, preview.text
                assert preview.json() == {'cards': [], 'unlinked_credentials': 1, 'groups': 1,
                                          'merge_warning': None}
                request = {'document': standalone, 'selected_refs': [],
                           'include_unlinked_credentials': True, 'include_all_groups': True}
                first = await client.post('/api/transfer/import', json=request)
                assert first.status_code == 200, first.text
                assert first.json()['credentials'] == 1
                assert first.json()['groups'] == 1
                again = await client.post('/api/transfer/import', json=request)
                assert again.status_code == 200, again.text
                assert again.json()['credentials'] == 0
                assert again.json()['groups'] == 0
                backup = await client.post('/api/transfer/vault-export', json={'password': 'test-export-password'})
                preview = await client.post('/api/transfer/preview', json={
                    'document': backup.json(), 'password': 'test-export-password'})
                assert preview.status_code == 200, preview.text
                assert preview.json()['unlinked_credentials'] == 1
                main.app.dependency_overrides.pop(main.get_current_user)
                assert (await client.get('/api/keys')).status_code == 401
                assert (await client.post('/api/transfer/export', json={})).status_code == 401
        finally:
            main.app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
