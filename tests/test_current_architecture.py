import asyncio

import httpx
from sqlalchemy import create_engine, inspect, text

from app import main
from app.auth import _candidate_auth_tokens
from starlette.requests import Request


def test_removed_ui_and_arp_routes_return_not_found():
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://localhost') as client:
            for path in ['/legacy', '/static/index.html', '/static/app.js', '/static/i18n/en.json', '/api/discovery/arp-status']:
                assert (await client.get(path)).status_code == 404
            assert (await client.post('/api/discovery/arp-cycle')).status_code == 404
    asyncio.run(run())


def test_old_cookie_is_not_an_authentication_candidate():
    request = Request({'type': 'http', 'headers': [(b'cookie', b'netdash_token=old-token')]})
    assert _candidate_auth_tokens(request, None) == []
    assert _candidate_auth_tokens(request, 'current-token') == ['current-token']


def test_create_schema_does_not_upgrade_existing_tables(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "old.db"}')
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT)'))
        main.Base.metadata.create_all(conn)
        assert {c['name'] for c in inspect(conn).get_columns('services')} == {'id', 'name'}
    engine.dispose()
    assert not hasattr(main, '_migrate_db')


def test_settings_expose_only_current_controls():
    from app.schemas import AppSettingsUpdate, NetworkInfo
    from app.config import Settings
    from app.runtime_options import RuntimeOptions
    assert 'language' not in AppSettingsUpdate.model_fields
    for name in ['scan_all_ports', 'manual_scan_internal_chunk', 'manual_scan_work_chunk_prefix']:
        assert name not in RuntimeOptions.model_fields
        assert name not in Settings.model_fields
    assert 'discovery_mode' not in NetworkInfo.model_fields
    for name in ['discovery_mode', 'sync_admin_password', 'default_admin_password']:
        assert name not in Settings.model_fields
