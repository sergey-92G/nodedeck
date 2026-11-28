"""Vault confidentiality and bounded query count with synthetic secrets only."""
import asyncio

import httpx
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.database import Base, get_db
from app.models import User


def test_vault_metadata_queries_and_cache_policy(tmp_path):
    async def run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'vault.db'}")
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async def database():
            async with factory() as session:
                yield session

        queries = []
        event.listen(engine.sync_engine, 'before_cursor_execute',
                     lambda conn, cursor, statement, parameters, context, many: queries.append(statement))
        main.app.dependency_overrides[get_db] = database
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username='test', password_hash='unused')
        secret = 'SYNTHETIC-private-material-DO-NOT-RETURN'
        passphrase = 'SYNTHETIC-passphrase-DO-NOT-RETURN'
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
                for index in range(40):
                    response = await client.post('/api/keys', json={
                        'name': f'Key {index}', 'kind': 'ssh', 'secret': secret,
                        'passphrase': passphrase, 'public_key': 'ssh-ed25519 synthetic',
                    })
                    assert response.status_code == 200, response.text
                    assert secret not in response.text and passphrase not in response.text
                    assert response.headers['cache-control'] == 'no-store'
                queries.clear()
                response = await client.get('/api/keys')
                assert response.status_code == 200
                assert len(response.json()) == 40
                assert all(item['has_passphrase'] for item in response.json())
                assert secret not in response.text and passphrase not in response.text
                assert 'secret_encrypted' not in response.text
                assert len([q for q in queries if q.lstrip().upper().startswith("SELECT")]) <= 6, queries
                key_id = response.json()[0]['id']
                reveal = await client.get(f'/api/keys/{key_id}/reveal')
                assert reveal.json()['secret'] == secret
                assert reveal.headers['cache-control'] == 'no-store'
                exported = await client.get('/api/settings/export')
                assert exported.status_code == 200
                assert secret in exported.text  # Explicit authenticated backup.
                assert exported.headers['cache-control'] == 'no-store'
                invalid = await client.post('/api/keys', json={'name': 'invalid', 'secret': {'value': secret}})
                assert invalid.status_code == 422
                assert secret not in invalid.text
                assert invalid.headers['cache-control'] == 'no-store'
                main.app.dependency_overrides.pop(main.get_current_user)
                for path in ('/api/keys', f'/api/keys/{key_id}/reveal', '/api/settings/export'):
                    denied = await client.get(path)
                    assert denied.status_code == 401, (path, denied.status_code)
                    assert secret not in denied.text
                    assert denied.headers['cache-control'] == 'no-store'
        finally:
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())
