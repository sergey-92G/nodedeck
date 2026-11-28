import asyncio
from unittest.mock import patch

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.database import Base, get_db
from app.models import Service, User
from app.vault_records import card_credential_metadata


def test_card_copy_requires_current_link(tmp_path):
    async def run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'cards.db'}")
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async def database():
            async with factory() as db:
                yield db
        main.app.dependency_overrides[get_db] = database
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username='test', password_hash='unused')
        try:
            async with factory() as db:
                cards = [Service(name=f'Card {i}', host='192.0.2.1', port=80+i,
                                 url=f'http://192.0.2.1:{80+i}', protocol='http', icon='server') for i in range(2)]
                db.add_all(cards)
                await db.commit()
                a, b = [c.id for c in cards]
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
                key = (await client.post('/api/keys', json={'name':'Synthetic', 'secret':'synthetic-secret', 'username':'synthetic-user', 'service_ids':[a]})).json()
                kid = key['id']
                def action(sid, kind='secret'):
                    return f'/api/keys/{kid}/card-action?service_id={sid}&action={kind}'
                async with factory() as db:
                    assert (await card_credential_metadata(db, cards))[0] == {a:{'secret':1,'username':1},b:{'secret':0,'username':0}}
                for kind, expected in [('username','synthetic-user'),('secret','synthetic-secret')]:
                    result = await client.get(action(a,kind))
                    assert result.json() == {'value':expected}
                    assert result.headers['cache-control'] == 'no-store'
                assert (await client.get(action(a,'public_key'))).status_code == 404
                assert (await client.get(f'/api/keys/for-service/{b}')).json() == []
                assert len((await client.get(f'/api/keys/for-service/{a}')).json()) == 1
                with patch('app.vault_records.decrypt_secret', side_effect=AssertionError('must not decrypt')):
                    assert (await client.get(action(b))).status_code == 404
                    await client.put(f'/api/keys/{kid}/links',json={'service_ids':[]})
                    for kind in ['secret','username','public_key']:
                        assert (await client.get(action(a,kind))).status_code == 404
                # Existing documented IP:port auto links remain supported, without matching the neighbouring port.
                await client.patch(f'/api/keys/{kid}',json={'url':'http://192.0.2.1:80','username':None})
                async with factory() as db:
                    assert (await card_credential_metadata(db,cards))[0] == {a:{'secret':1,'username':0},b:{'secret':0,'username':0}}
                async with factory() as db:
                    refs = (await card_credential_metadata(db,cards))[1]
                    assert refs[a] == [{"id":kid,"name":"Synthetic","automatic":True}]
                    assert refs[b] == []
                assert (await client.get(action(a))).status_code == 200
                assert (await client.get(action(a,'username'))).status_code == 404
                assert (await client.get(action(b))).status_code == 404
                await client.patch(f'/api/keys/{kid}',json={'url':None})
                assert (await client.get(action(a))).status_code == 404
                await client.delete(f'/api/keys/{kid}')
                assert (await client.get(action(a))).status_code == 404
                assert (await client.get('/api/keys/for-service/99999')).status_code == 404
                main.app.dependency_overrides.pop(main.get_current_user)
                assert (await client.get(action(a))).status_code == 401
                assert (await client.get(f'/api/keys/for-service/{a}')).status_code == 401
        finally:
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())
