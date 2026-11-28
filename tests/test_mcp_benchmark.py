"""Reproducible MCP benchmark: synthetic DB, actual HTTP transport, no production secrets."""
import json
import os
from pathlib import Path
from statistics import median
from time import perf_counter

import pytest
from sqlalchemy import event

import test_mcp_contract as contract
from app import mcp_access as access
from app.models import Service, ApiKey, CredentialMcpAccess
from app.service_groups import ServiceGroup, GroupMember
from app.vault_records import CredentialDetails, CredentialLink

harness = contract.harness
call = contract.call


@pytest.mark.asyncio
async def test_benchmark(harness):
    client, sessions = harness
    async with sessions() as db:
        for i in range(3, 201):
            db.add(Service(id=i, name=f'Device {i:03}', host=f'10.0.0.{i}', port=443,
                           url=f'https://10.0.0.{i}', description='Synthetic description. ' * 30,
                           service_notes='Synthetic operational note. ' * 30))
        for i in range(101, 201):
            db.add(ApiKey(id=i, name=f'Access {i}', url=f'https://10.0.0.{i}',
                          username='synthetic', secret_encrypted='NEVER_DECRYPT', secret_hint='', notes='Synthetic note. ' * 60))
            db.add(CredentialMcpAccess(key_id=i, enabled=True))
            db.add(CredentialDetails(key_id=i, kind='password'))
            db.add(CredentialLink(key_id=i, service_id=i))
        for i in range(1, 26):
            db.add(ServiceGroup(id=i, name=f'Group {i}'))
            db.add(GroupMember(group_id=i, service_id=i))
        (await db.get(access.McpClientCards, 1)).service_ids = list(range(1, 201))
        db.add(access.McpClientCredentials(client_id=1, credential_ids=list(range(101, 201))))
        await db.commit()
    optimized = os.getenv('MCP_BENCH_OPTIMIZED', '1') == '1'
    scenarios = {
        'cards_page': [('list_cards', {'limit': 50})],
        'credentials_page': [('list_credentials', {'limit': 50})],
        'groups_page': [('list_groups', {'limit': 50})],
        'find_card_and_access': ([('list_cards', {'q': 'Device 199'}), ('list_credentials', {'service_id': 199})]
            if optimized else [('list_cards', {'offset': n, 'limit': 50}) for n in range(0, 200, 50)]
            + [('list_credentials', {'offset': n, 'limit': 50}) for n in range(0, 100, 50)]),
        'five_full_cards': ([('list_cards', {'ids': [101, 102, 103, 104, 105], 'view': 'full'})]
            if optimized else [('get_card', {'id': i}) for i in range(101, 106)]),
    }
    tokenizer = None
    if os.getenv('MCP_BENCH_TOKENS') == '1':
        import tiktoken
        tokenizer = tiktoken.get_encoding('o200k_base')
    catalog = await call(client, 'tools/list')
    catalog_text = json.dumps(catalog.json()['result']['tools'], ensure_ascii=False, separators=(',', ':'))
    count = [0]
    def count_sql(*args):
        count[0] += 1
    engine = sessions.kw['bind'].sync_engine
    event.listen(engine, 'before_cursor_execute', count_sql)
    report = {}
    try:
        for name, requests in scenarios.items():
            samples = []
            for repeat in range(6):
                count[0] = 0
                started = perf_counter()
                size = 0
                texts = []
                for action, data in requests:
                    response = await call(client, 'tools/call', {'name': 'nodedeck_' + action, 'arguments': {'data': data}})
                    payload = json.loads(response.json()['result']['content'][0]['text'])
                    assert payload['ok'], payload
                    size += len(response.content)
                    texts.append(response.json()['result']['content'][0]['text'])
                if repeat:
                    samples.append(((perf_counter()-started)*1000, count[0], size))
            report[name] = {'calls': len(requests), 'median_ms': round(median(s[0] for s in samples), 2),
                            'sql_statements': median(s[1] for s in samples), 'response_bytes': median(s[2] for s in samples)}
            if tokenizer:
                report[name]['result_tokens_o200k_base'] = sum(len(tokenizer.encode(text)) for text in texts)
        if tokenizer:
            report['catalog'] = {'tokens_o200k_base': len(tokenizer.encode(catalog_text))}
    finally:
        event.remove(engine, 'before_cursor_execute', count_sql)
    if os.getenv('MCP_BENCH_OUTPUT'):
        Path(os.environ['MCP_BENCH_OUTPUT']).write_text(json.dumps(report, indent=2), encoding='utf-8')
