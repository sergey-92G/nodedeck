import asyncio
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main, scanner
from app.database import Base, get_db
from app.models import User


def test_manual_groups_roundtrip_and_discovery_preservation(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "groups.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async def db():
            async with factory() as session:
                yield session
        main.app.dependency_overrides[get_db] = db
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username='test', password_hash='unused')
        try:
            with patch.object(main, 'async_session', factory), patch.object(main, 'lookup_mac_for_ip', AsyncMock(return_value=None)):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
                    assert (await client.put('/api/hosts',json={'host':'invalid','name':'Lab'})).status_code==422
                    assert (await client.put('/api/hosts',json={'host':'192.0.2.20','name':' Lab '})).status_code==200
                    assert (await client.get('/api/hosts')).json()==[{'host':'192.0.2.20','name':'Lab'}]
                    assert (await client.put('/api/hosts',json={'host':'192.0.2.20','name':'Server'})).status_code==200
                    ids=[]
                    for port in (8000, 8001):
                        r=await client.post('/api/services',json={'name':f'App {port}','url':f'http://192.0.2.20:{port}'})
                        assert r.status_code == 200, r.text
                        ids.append(r.json()['id'])
                    scope = 'ip:192.0.2.20'
                    ordered = await client.put('/api/service-groups/layout/order', json={'scope': scope, 'service_ids': ids[::-1]})
                    assert ordered.status_code == 200, ordered.text
                    assert ordered.json() == ids[::-1]
                    assert (await client.get('/api/service-groups/layout/order')).json()[scope] == ids[::-1]
                    # A filtered drag must preserve the hidden card's position.
                    assert (await client.put('/api/service-groups/layout/order', json={'scope': scope, 'service_ids': [ids[0]]})).json() == ids[::-1]
                    for invalid in ([ids[0], ids[0]], [99999]):
                        assert (await client.put('/api/service-groups/layout/order', json={'scope': scope, 'service_ids': invalid})).status_code == 409
                    assert (await client.put('/api/service-groups/layout/order', json={'scope': 'ip:192.0.2.21', 'service_ids': ids})).status_code == 409
                    for action in ('copy', 'open', 'auto', 'copy'):
                        changed = await client.patch(f'/api/services/{ids[0]}', json={'primary_action': action})
                        assert changed.status_code == 200, changed.text
                        assert changed.json()['primary_action'] == action
                    assert (await client.patch(f'/api/services/{ids[0]}', json={'primary_action': 'invalid'})).status_code == 422
                    r=await client.post('/api/service-groups',json={'name':' Lab ', 'service_ids':ids})
                    assert r.status_code == 200, r.text
                    gid=r.json()['id']
                    assert r.json()['name']=='Lab'
                    manual_scope = f'manual:{gid}'
                    assert (await client.put('/api/service-groups/layout/order', json={'scope': manual_scope, 'service_ids': ids})).json() == ids
                    assert (await client.get('/api/service-groups/layout/order')).json()[scope] == ids[::-1]
                    assert (await client.put('/api/service-groups/layout/order', json={'scope': 'manual:none', 'service_ids': ids})).status_code == 409

                    assert (await client.post('/api/service-groups',json={'name':'Lab'})).status_code==409
                    assert (await client.post('/api/service-groups',json={'name':' '})).status_code==422
                    assert (await client.put(f'/api/service-groups/{gid}',json={'name':'Lab','service_ids':[99999]})).status_code==422
                    await main._upsert_service(scanner.DiscoveredService(host='192.0.2.20',port=8000,name='Detected',url='http://192.0.2.20:8000',protocol='http',icon='globe'))
                    assert next(s for s in (await client.get('/api/services')).json() if s['id']==ids[0])['primary_action']=='copy'
                    assert (await client.get('/api/service-groups')).json()[0]['service_ids']==ids
                    second=(await client.post('/api/service-groups',json={'name':'Media','service_ids':[ids[0]]})).json()
                    groups=(await client.get('/api/service-groups')).json()
                    assert next(g for g in groups if g['id']==gid)['service_ids']==[ids[1]]
                    assert (await client.put(f'/api/service-groups/{gid}',json={'name':'Server','service_ids':ids})).status_code==200
                    other=await client.post('/api/services',json={'name':'Other server','url':'http://192.0.2.21:9000'})
                    other_id=other.json()['id']
                    accepted=await client.put(f'/api/service-groups/{gid}',json={'name':'Server','service_ids':ids+[other_id]})
                    assert accepted.status_code==200
                    assert (await client.put(f'/api/service-groups/members/{other_id}',json={'group_id':second['id']})).status_code==200
                    assert (await client.patch(f'/api/services/{other_id}',json={'name':'Changed IP','url':'http://192.0.2.22:9000'})).status_code==200
                    assert next(g for g in (await client.get('/api/service-groups')).json() if g['id']==second['id'])['service_ids']==[other_id]
                    await client.delete(f'/api/services/{other_id}')
                    assert (await client.put(f'/api/service-groups/members/{ids[0]}',json={'group_id':second['id']})).status_code==200
                    assert (await client.put(f'/api/service-groups/members/{ids[0]}',json={'group_id':None})).status_code==200
                    assert (await client.put(f'/api/service-groups/members/{ids[0]}',json={'group_id':gid})).status_code==200
                    assert (await client.put(f'/api/service-groups/members/{ids[0]}',json={'group_id':99999})).status_code==404
                    assert (await client.put('/api/service-groups/members/99999',json={'group_id':gid})).status_code==404
                    assert (await client.post('/api/server-groups',json={'name':'Removed'})).status_code==404
                    backup=(await client.get('/api/settings/export')).json()
                    assert 'server_groups' not in backup
                    assert 'group_scopes' not in backup
                    assert backup['host_names']==[{'host':'192.0.2.20','name':'Server'}]
                    await client.put('/api/hosts',json={'host':'192.0.2.20','name':''})
                    assert (await client.get('/api/hosts')).json()==[]
                    assert set(backup['service_groups'])=={'Server','Media'}
                    assert all(s['manual_group']=='Server' for s in backup['services'])
                    backup['settings']['gptwol_url'] = 'https://old-tool.example.test/'
                    backup['settings']['runtime_options'].update(
                        arp_ping_fallback=True, arp_ping_max_hosts=8, arp_ping_delay=0.4, arp_interval=731,
                    )
                    from app.mcp_access import McpClientCredentials
                    async with factory() as session:
                        session.add(McpClientCredentials(client_id=999, credential_ids=[1, 2]))
                        await session.commit()
                    with (
                        patch.object(main.settings, 'arp_interval', main.settings.arp_interval),
                        patch.object(main, '_apply_discovery_schedulers', AsyncMock()),
                    ):
                        restored=await client.post('/api/settings/import',json=backup)
                    async with factory() as session:
                        assert (await session.get(McpClientCredentials, 999)).credential_ids == []
                    assert restored.status_code==200, restored.text
                    assert 'gptwol_url' not in restored.json()
                    options = restored.json()['runtime_options']
                    assert options['arp_interval'] == 731
                    assert not {'arp_ping_fallback', 'arp_ping_max_hosts', 'arp_ping_delay'} & options.keys()
                    assert (await client.get('/api/hosts')).json()==backup['host_names']
                    groups=(await client.get('/api/service-groups')).json()
                    gid=next(g['id'] for g in groups if g['name']=='Server')
                    second=next(g for g in groups if g['name']=='Media')
                    ids=next(g['service_ids'] for g in groups if g['name']=='Server')
                    assert len(ids)==2
                    assert 'host' not in second
                    assert second['service_ids']==[]
                    assert (await client.delete(f'/api/services/{ids[1]}')).status_code==200
                    groups=(await client.get('/api/service-groups')).json()
                    assert next(g for g in groups if g['id']==gid)['service_ids']==[ids[0]]
                    assert (await client.delete(f'/api/service-groups/{gid}')).status_code==200
                    assert len((await client.get('/api/services')).json())==1
                    assert (await client.delete(f'/api/service-groups/{second["id"]}')).status_code==200
                    assert (await client.get('/api/service-groups')).json()==[]
                    assert len((await client.get('/api/services')).json())==1
                    quick={'name':'Quick', 'service_ids':[ids[0]], 'ungrouped_only':True}
                    assert (await client.post('/api/service-groups',json={**quick,'service_ids':[]})).status_code==422
                    assert (await client.post('/api/service-groups',json={**quick,'service_ids':[99999]})).status_code==422
                    assert (await client.get('/api/service-groups')).json()==[]
                    created=await client.post('/api/service-groups',json=quick)
                    assert created.status_code==200,created.text
                    before=(await client.get('/api/service-groups')).json()
                    conflict=await client.post('/api/service-groups',json={**quick,'name':'Conflict'})
                    assert conflict.status_code==409
                    assert (await client.get('/api/service-groups')).json()==before
                    assert (await client.post('/api/service-groups',json=quick)).status_code==409
                    parent=created.json()['id']
                    child_request={'name':'Proxmox','parent_id':parent,'service_ids':[ids[0]],'from_parent_only':True}
                    child=await client.post('/api/service-groups',json=child_request)
                    assert child.status_code==200,child.text
                    child_id=child.json()['id']
                    assert child.json()['parent_id']==parent
                    assert next(g for g in (await client.get('/api/service-groups')).json() if g['id']==parent)['service_ids']==[]
                    assert (await client.post('/api/service-groups',json={**child_request,'name':'Stale'})).status_code==409
                    third = await client.post('/api/service-groups',json={'name':'Third','parent_id':child_id})
                    assert third.status_code == 200
                    assert (await client.post('/api/service-groups',json={'name':'Missing','parent_id':99999})).status_code==404
                    renamed=await client.put(f'/api/service-groups/{child_id}',json={'name':'Virtualization','service_ids':[ids[0]]})
                    assert renamed.json()['parent_id']==parent
                    fourth = await client.post('/api/service-groups', json={
                        'name': 'Fourth', 'parent_id': third.json()['id'],
                    })
                    assert fourth.status_code == 200
                    backup = (await client.get('/api/settings/export')).json()
                    parents = {'Virtualization': 'Quick', 'Third': 'Virtualization', 'Fourth': 'Third'}
                    assert backup['service_group_parents'] == parents
                    before_restore = (await client.get('/api/service-groups')).json()
                    with patch.object(main, '_apply_discovery_schedulers', AsyncMock()):
                        cyclic = {**backup, 'service_group_parents': {**parents, 'Quick': 'Fourth'}}
                        assert (await client.post('/api/settings/import', json=cyclic)).status_code == 422
                        assert (await client.get('/api/service-groups')).json() == before_restore
                        restored = await client.post('/api/settings/import', json=backup)
                    assert restored.status_code == 200, restored.text
                    assert (await client.get('/api/settings/export')).json()['service_group_parents'] == parents
                    restored_groups=(await client.get('/api/service-groups')).json()
                    parent=next(g['id'] for g in restored_groups if g['name']=='Quick')
                    child=next(g for g in restored_groups if g['name']=='Virtualization')
                    assert child['parent_id']==parent
                    sid=child['service_ids'][0]
                    assert (await client.delete(f'/api/service-groups/{child["id"]}')).status_code==200
                    assert next(g for g in (await client.get('/api/service-groups')).json() if g['id']==parent)['service_ids']==[sid]
                    assert next(g for g in (await client.get('/api/service-groups')).json() if g['name']=='Third')['parent_id']==parent
                    child=(await client.post('/api/service-groups',json={**child_request,'parent_id':parent,'service_ids':[sid]})).json()
                    assert (await client.put(f'/api/service-groups/members/{sid}',json={'group_id':parent})).status_code==200
                    assert (await client.put(f'/api/service-groups/members/{sid}',json={'group_id':child['id']})).status_code==200
                    assert (await client.delete(f'/api/service-groups/{parent}')).status_code==200
                    assert (await client.get('/api/service-groups')).json()==[]
                    assert len((await client.get('/api/services')).json())==1
                    main.app.dependency_overrides.pop(main.get_current_user)
                    assert (await client.get('/api/hosts')).status_code==401
                    assert (await client.put('/api/hosts',json={'host':'192.0.2.20','name':'Forbidden'})).status_code==401
                    assert (await client.put(f'/api/service-groups/members/{ids[0]}',json={'group_id':None})).status_code==401
                    assert (await client.get('/api/service-groups')).status_code==401
                    assert (await client.post('/api/service-groups',json={'name':'No access'})).status_code==401
        finally:
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())


def test_protocol_grouping_route_removed():
    from app.service_groups import router
    assert not any(route.path.endswith("/organize/protocol") for route in router.routes)
