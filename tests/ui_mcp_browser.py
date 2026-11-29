"""MCP UI acceptance against Vite; all API traffic is synthetic and intercepted."""
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from playwright.sync_api import sync_playwright, expect


HARNESS = '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><body><div id="root"></div><script type="module">\nimport React from \'react\';\nimport {createRoot} from \'react-dom/client\';\nimport {McpSettings} from \'./src/McpSettings.jsx\';\nimport \'./src/style.css\';\ncreateRoot(document.getElementById(\'root\')).render(React.createElement(\'main\',{style:{padding:\'16px\',maxWidth:\'1100px\',margin:\'auto\'}},React.createElement(McpSettings,{notify:()=>{},onDirty:value=>{document.body.dataset.dirty=String(value)}})));\n</script></body></html>\n'

@contextmanager
def temporary_harness(root):
    with tempfile.NamedTemporaryFile(mode="w", suffix=".html", prefix="mcp-audit-", dir=root / "ui-prototype", encoding="utf-8", delete=False) as file:
        file.write(HARNESS)
        path = Path(file.name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def main():
    root = Path(__file__).resolve().parents[1]
    with temporary_harness(root) as harness, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': 1366, 'height': 900})
        errors, calls, queries = [], [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        fail_first = [True]
        delayed_create = []
        fail_logs = [False]
        log_items = []
        fail_permissions = [True]
        permission_writes = []
        saved_settings = {'enabled': False, 'public_url': ''}
        settings_writes = []
        client = {'id': 1, 'name': 'Synthetic agent', 'scopes': ['cards:read'],
                  'expires_at': (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                  'revoked_at': None, 'last_used_at': None, 'active': True}

        card_ids = [1]
        cards = [{'id': i, 'name': f'Card {i}', 'host': f'host{i}', 'port': 80} for i in (1, 2)]

        def api(route):
            request = route.request
            path = urlsplit(request.url).path
            calls.append((request.method, path))
            if path == '/api/mcp/clients' and request.method == 'GET':
                if fail_first[0]:
                    fail_first[0] = False
                    route.fulfill(status=503, json={'detail': 'Synthetic initial failure'})
                else:
                    route.fulfill(json={'clients': [], 'scopes': {'cards:read': 'Просмотр карточек'}})
            elif path == '/api/mcp/network-settings':
                route.fulfill(json={'enabled': False, 'allowed_cidrs': [], 'exclusions': [], 'max_hosts': 32})
            elif path == '/api/mcp/settings':
                if request.method == 'PUT':
                    saved_settings.update(request.post_data_json)
                    settings_writes.append(request.post_data_json)
                route.fulfill(json=saved_settings)
            elif path == '/api/mcp/clients' and request.method == 'POST':
                assert request.post_data_json == {'name': 'Synthetic agent', 'scopes': ['cards:read'], 'expires_days': 90, 'allow_existing_cards': False}
                delayed_create.append(route)
            elif path == '/api/mcp/clients/1' and request.method == 'PATCH':
                permission_writes.append(request.post_data_json)
                if fail_permissions[0]:
                    fail_permissions[0] = False
                    route.fulfill(status=503, json={'detail': 'Synthetic permissions failure'})
                else:
                    client.update(request.post_data_json)
                    route.fulfill(json=client)
            elif path == '/api/mcp/clients/1' and request.method == 'DELETE':
                route.fulfill(json={'ok': True})
            elif path.endswith('/credential-access'):
                route.fulfill(json={'total': 0, 'enabled': 0, 'credential_ids': [], 'credentials': []})
            elif path == '/api/mcp/clients/1/card-access':
                if request.method == 'PUT':
                    card_ids[:] = request.post_data_json['service_ids']
                route.fulfill(json={'total': 2, 'enabled': len(card_ids), 'service_ids': card_ids, 'cards': cards})
            elif path == '/api/mcp/logs':
                queries.append(parse_qs(urlsplit(request.url).query))
                if fail_logs[0]:
                    route.fulfill(status=503, json={'detail': 'Synthetic log failure'})
                else:
                    route.fulfill(json={'items': log_items, 'next_before': None})
            else:
                raise AssertionError(f'Unexpected API request: {request.method} {path}')

        page.route('**/api/**', api)
        base = os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18789/ui/')
        page.goto(base + harness.name)
        page.get_by_role('button', name='Повторить загрузку').click()
        expect(page.get_by_role('button', name='Новый токен', exact=True)).to_be_visible()
        assert page.locator('details[open]').count() == 0
        assert not queries
        address = page.get_by_label('Адрес подключения', exact=True)
        expect(address).to_have_value('')
        page.get_by_role('switch', name='Включить MCP-сервер').check()
        page.get_by_role('button', name='Сохранить настройки', exact=True).click()
        expect(page.get_by_text('Введите адрес подключения или используйте адрес этого приложения.', exact=True)).to_be_visible()
        expect(address).to_be_focused()
        assert not settings_writes
        page.get_by_role('button', name='Использовать адрес этого приложения').click()
        expected_url = urlsplit(base)._replace(path='/mcp/', query='', fragment='').geturl()
        expect(address).to_have_value(expected_url)
        expect(address).to_have_attribute('aria-invalid', 'false')
        page.get_by_role('button', name='Сохранить настройки', exact=True).click()
        expect(page.get_by_role('button', name='Сохранить настройки', exact=True)).to_be_disabled()
        assert settings_writes == [{'enabled': True, 'public_url': expected_url}]
        page.get_by_role('button', name='Новый токен', exact=True).click()
        page.get_by_label('Имя агента или приложения', exact=True).fill('Synthetic agent')
        page.get_by_label('Просмотр карточек', exact=True).check()
        page.get_by_role('button', name='Создать токен', exact=True).click()
        expect(page.locator('body')).to_have_attribute('data-dirty', 'true')
        assert len(delayed_create) == 1
        delayed_create.pop().fulfill(json={'client': client, 'token': 'ndmcp_' + 'x' * 43})
        expect(page.get_by_label('Новый токен', exact=True)).to_have_value('ndmcp_' + 'x' * 43)
        expect(page.get_by_role('button', name='Создать токен', exact=True)).to_have_count(0)
        assert calls.count(('POST', '/api/mcp/clients')) == 1
        assert calls.count(('GET', '/api/mcp/clients')) == 2
        page.get_by_role('button', name='Сохранён — скрыть').click()
        page.locator('summary').filter(has_text='Клиенты').click()
        page.get_by_role('button', name='Выбрать карточки', exact=True).click()
        expect(page.get_by_role('heading', name='Доступ ключа «Synthetic agent»')).to_be_visible()
        expect(page.get_by_label('Card 1', exact=True)).to_be_checked()
        page.get_by_label('Card 1', exact=True).uncheck()
        page.get_by_label('Поиск карточек').fill('host2')
        expect(page.get_by_label('Card 1', exact=True)).to_have_count(0)
        page.get_by_role('button', name='Выбрать найденные', exact=True).click()
        page.get_by_role('button', name='Сохранить выбранные карточки').click()
        expect(page.get_by_role('button', name='Сохранить выбранные карточки')).to_be_disabled()
        assert card_ids == [2]
        page.get_by_role('button', name='Назад к клиентам').click()
        page.get_by_role('button', name='Выбрать карточки', exact=True).click()
        expect(page.get_by_label('Card 2', exact=True)).to_be_checked()
        page.get_by_label('Card 1', exact=True).check()
        page.get_by_role('button', name='Назад к клиентам').click()
        assert card_ids == [2]
        page.get_by_role('button', name='Изменить права', exact=True).click()
        editor = page.get_by_role('group', name='Права клиента Synthetic agent')
        expect(editor.get_by_role('button', name='Сохранить права')).to_be_disabled()
        editor.get_by_label('Просмотр карточек', exact=True).uncheck()
        for width in (1366, 390, 320):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'editor overflow at {width}px'
        editor.get_by_role('button', name='Сохранить права').click()
        expect(page.get_by_text('Synthetic permissions failure', exact=True)).to_be_visible()
        expect(editor.get_by_label('Просмотр карточек', exact=True)).not_to_be_checked()
        editor.get_by_role('button', name='Сохранить права').click()
        expect(editor).to_have_count(0)
        expect(page.get_by_text('Нет разрешённых действий', exact=True)).to_be_visible()
        expect(page.locator('body')).to_have_attribute('data-dirty', 'false')
        page.get_by_role('button', name='Изменить права', exact=True).click()
        editor.get_by_label('Просмотр карточек', exact=True).check()
        editor.get_by_role('button', name='Отмена', exact=True).click()
        assert len(permission_writes) == 2
        page.get_by_role('button', name='Изменить права', exact=True).click()
        expect(editor.get_by_label('Просмотр карточек', exact=True)).not_to_be_checked()
        editor.get_by_label('Просмотр карточек', exact=True).check()
        editor.get_by_role('button', name='Сохранить права').click()
        expect(editor).to_have_count(0)
        assert permission_writes == [{'scopes': []}, {'scopes': []}, {'scopes': ['cards:read']}]
        assert calls.count(('POST', '/api/mcp/clients')) == 1
        page.get_by_role('button', name='Отозвать токен').click()
        expect(page.get_by_text('Отозван', exact=True)).to_be_visible()
        expect(page.get_by_role('button', name='Изменить права', exact=True)).to_have_count(0)
        expect(page.get_by_label('Новый токен', exact=True)).to_have_count(0)
        page.locator('summary').filter(has_text='Журнал MCP').click()
        page.get_by_label('По (включая выбранную минуту)').fill('2026-11-20T12:34')
        page.get_by_role('button', name='Применить фильтры').click()
        expect(page.get_by_text('Событий по выбранным условиям нет.')).to_be_visible()
        assert queries[-1]['until'][0].endswith(':59.999Z')
        log_items.extend([
            dict(id=1, operation='move_group', outcome='denied', created_at='2026-11-20T12:00:00Z',
                 client_id=1, details={'required_scope': 'cards:read', 'error_code': 'group_cycle'}),
            dict(id=2, operation='toString', outcome='toString', created_at='2026-11-20T12:00:00Z',
                 client_id=1, details={}),
        ])
        page.locator('select:has(option[value="move_group"])').select_option('move_group')
        page.get_by_role('button', name='Применить фильтры').click()
        event = page.locator('.mcp-log-event').filter(has_text='Перенос группы')
        event.locator('summary').click()
        expect(event.get_by_text('Группу нельзя переместить внутрь себя или своей подгруппы', exact=True)).to_be_visible()
        expect(event.get_by_text('Просмотр карточек', exact=True)).to_be_visible()
        expect(page.get_by_text('Неизвестная операция', exact=True)).to_be_visible()
        expect(page.get_by_text('Неизвестный результат', exact=True)).to_be_visible()
        assert queries[-1]['operation'] == ['move_group']
        fail_logs[0] = True
        page.get_by_role('button', name='Обновить', exact=True).click()
        expect(page.get_by_text('Synthetic log failure', exact=True)).to_be_visible()
        expect(page.locator('.mcp-log-status')).not_to_contain_text('Обновлено')
        for width in (1366, 390, 320):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'overflow at {width}px'
        assert not errors, errors
        browser.close()
    print('MCP browser acceptance passed: retry, create, revoke, filters, 1366/390/320px')


if __name__ == '__main__':
    main()
