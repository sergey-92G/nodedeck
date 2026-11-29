"""Search/batch optimizations must preserve per-client grants and metadata boundaries."""
import json

import pytest
from sqlalchemy import event

import test_mcp_contract as contract
from app import mcp_access as access
from app.models import ApiKey, CredentialMcpAccess, Service
from app.service_groups import ServiceGroup, GroupMember
from app.vault_records import CredentialDetails, CredentialLink, CredentialPublicKey

harness = contract.harness
call = contract.call


async def invoke(client, action, data):
    response = await call(client, 'tools/call', {'name': 'nodedeck_' + action, 'arguments': {'data': data}})
    assert response.status_code == 200
    return json.loads(response.json()['result']['content'][0]['text'])


async def seed(sessions):
    async with sessions() as db:
        (await db.get(Service, 1)).url = 'https://10.1.1.1/'
        (await db.get(Service, 1)).name = 'Роутер TP-Link 100%_'
        for i in (1, 2, 3):
            db.add(ApiKey(id=i, name=f'Доступ {i}', secret_encrypted='CIPHERTEXT_CANARY', secret_hint='',
                          url='https://10.1.1.1:443/path' if i != 3 else None,
                          notes='LONG_PRIVATE_METADATA', username='user'))
            db.add(CredentialDetails(key_id=i, kind='ssh', passphrase_encrypted='PASSPHRASE_CANARY'))
            db.add(CredentialMcpAccess(key_id=i, enabled=True))
            db.add(CredentialPublicKey(key_id=i, value='PUBLIC_KEY_CANARY'))
        db.add(CredentialLink(key_id=1, service_id=1))
        db.add(CredentialLink(key_id=1, service_id=2))
        db.add(access.McpClientCredentials(client_id=1, credential_ids=[1, 3]))
        db.add(ServiceGroup(id=1, name='Сеть'))
        db.add(GroupMember(group_id=1, service_id=1))
        db.add(GroupMember(group_id=1, service_id=2))
        await db.commit()


@pytest.mark.asyncio
async def test_summary_full_and_filters(harness):
    client, sessions = harness
    await seed(sessions)
    for data in ({'q': 'роутер'}, {'q': 'TP-link'}, {'q': '100%_'}, {'ids': [1, 2, 999, 1]}):
        result = (await invoke(client, 'list_cards', data))['result']
        assert [r['id'] for r in result['items']] == [1]
        assert set(result['items'][0]) == {'id', 'name', 'url', 'group_id'}
    assert (await invoke(client, 'list_cards', {'q': 'not_here%'}))['result']['items'] == []
    card = (await invoke(client, 'get_card', {'id': 1}))['result']
    assert (await invoke(client, 'list_cards', {'ids': [1], 'view': 'full'}))['result']['items'] == [card]
    keys = (await invoke(client, 'list_credentials', {}))['result']['items']
    assert [r['id'] for r in keys] == [1, 3]  # Independent, unattached credential survives.
    assert keys[0]['service_ids'] == [1]  # Hidden manual link never leaks.
    assert not {'notes', 'public_key', 'secret', 'secret_masked', 'passphrase'} & set(keys[0])
    assert (await invoke(client, 'list_credentials', {'q': 'дОСТУП 1'}))['result']['items'] == [keys[0]]
    assert (await invoke(client, 'list_credentials', {'service_id': 1}))['result']['items'] == [keys[0]]
    assert (await invoke(client, 'list_credentials', {'service_id': 2}))['error'] == 'not_found_or_not_allowed'
    assert (await invoke(client, 'list_credentials', {'ids': [2, 999]}))['result']['items'] == []
    single = (await invoke(client, 'get_credential', {'id': 1}))['result']
    full = (await invoke(client, 'list_credentials', {'ids': [1], 'view': 'full'}))['result']['items'][0]
    assert full == single
    group = (await invoke(client, 'list_groups', {'q': 'сЕТЬ'}))['result']['items'][0]
    assert group == {'id': 1, 'name': 'Сеть', 'parent_id': None, 'card_count': 1}
    assert (await invoke(client, 'list_groups', {'view': 'full'}))['result']['items'][0]['service_ids'] == [1]


@pytest.mark.asyncio
async def test_paging_applies_after_authorization_and_filtering(harness):
    client, sessions = harness
    await seed(sessions)
    first = (await invoke(client, 'list_credentials', {'limit': 1, 'ids': [1, 2, 3]}))['result']
    assert first['items'][0]['id'] == 1 and first['next_offset'] == 1
    last = (await invoke(client, 'list_credentials', {'limit': 1, 'offset': 1, 'ids': [1, 2, 3]}))['result']
    assert last['items'][0]['id'] == 3 and last['next_offset'] is None
    assert (await invoke(client, 'list_credentials', {'limit': 1, 'offset': 2}))['result']['items'] == []


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['scope', 'token', 'cards', 'credentials', 'enabled', 'server'])
async def test_optimized_reads_observe_revocation_immediately(harness, change):
    client, sessions = harness
    await seed(sessions)
    assert (await invoke(client, 'list_credentials', {'service_id': 1}))['result']['items']
    async with sessions() as db:
        actor = await db.get(access.McpClient, 1)
        if change == 'scope':
            actor.scopes = ['cards:read']
        elif change == 'token':
            from datetime import datetime
            actor.revoked_at = datetime.utcnow()
        elif change == 'cards':
            (await db.get(access.McpClientCards, 1)).service_ids = []
        elif change == 'credentials':
            (await db.get(access.McpClientCredentials, 1)).credential_ids = []
        elif change == 'enabled':
            (await db.get(CredentialMcpAccess, 1)).enabled = False
        else:
            (await db.get(access.McpSettings, 1)).enabled = False
        await db.commit()
    response = await call(client, 'tools/call', {'name': 'nodedeck_list_credentials',
                                               'arguments': {'data': {'service_id': 1, 'view': 'full'}}})
    if response.status_code != 200:
        assert change in ('token', 'server')
        assert response.status_code in (401, 403, 404, 503)
    else:
        payload = json.loads(response.json()['result']['content'][0]['text'])
        assert not payload['ok'] or payload['result']['items'] == []


@pytest.mark.asyncio
@pytest.mark.parametrize('data', [{'ids': []}, {'ids': [True]}, {'ids': list(range(1, 102))},
                                  {'q': ''}, {'q': ' '}, {'q': 'a' * 129}, {'view': 'secret'},
                                  {'service_id': True}, {'limit': 101}])
async def test_search_inputs_are_bounded(harness, data):
    assert (await invoke(harness[0], 'list_credentials', data))['error'] == 'invalid_input'


@pytest.mark.asyncio
async def test_summary_does_not_fetch_ciphertext_notes_or_public_keys(harness):
    client, sessions = harness
    await seed(sessions)
    statements = []
    def capture(conn, cursor, statement, *args):
        statements.append(statement)
    engine = sessions.kw['bind'].sync_engine
    event.listen(engine, 'before_cursor_execute', capture)
    try:
        result = await invoke(client, 'list_credentials', {})
    finally:
        event.remove(engine, 'before_cursor_execute', capture)
    assert result['ok']
    for statement in statements:
        if statement.lstrip().upper().startswith('SELECT'):
            assert not any(field in statement for field in ('secret_encrypted', 'passphrase_encrypted',
                                                            'api_keys.notes', 'credential_public_keys'))
