"""Independent card/credential picker drafts and saves in real React UI."""
import os
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect
from ui_mcp_browser import temporary_harness


def main():
    with temporary_harness(Path(__file__).resolve().parents[1]) as harness, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': 1100, 'height': 900})
        errors, writes = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        cards, credentials = [], []
        fail_save = [True]
        def api(route):
            path = urlsplit(route.request.url).path
            if path.endswith('/clients'):
                value = {'clients': [{'id': 1, 'name': 'Synthetic', 'scopes': ['credentials:read'], 'expires_at': '2099-01-01T00:00:00Z'}], 'scopes': {'credentials:read': 'Чтение записей'}}
            elif path.endswith('/credential-access'):
                if route.request.method == 'PUT':
                    if fail_save[0]:
                        fail_save[0] = False
                        route.fulfill(status=503, json={'detail': 'Synthetic retry'})
                        return
                    credentials[:] = route.request.post_data_json['credential_ids']
                    writes.append('credentials')
                rows = []
                for record_id, name, enabled in [(11, 'Standalone secret', True), (12, 'Globally closed', False)]:
                    blockers = []
                    if record_id not in credentials:
                        blockers.append('not_selected')
                    if not enabled:
                        blockers.append('record_disabled')
                    rows.append({'id': record_id, 'name': name, 'mcp_enabled': enabled,
                                 'metadata_blocked_by': blockers, 'secret_blocked_by': [*blockers, 'scope_missing']})
                value = {'total': 2, 'enabled': len(credentials), 'credential_ids': credentials,
                         'effective_metadata': sum(not row['metadata_blocked_by'] for row in rows),
                         'effective_secrets': 0, 'credentials': rows}
            elif path.endswith('/card-access'):
                if route.request.method == 'PUT':
                    cards[:] = route.request.post_data_json['service_ids']
                    writes.append('cards')
                value = {'total': 1, 'enabled': len(cards), 'service_ids': cards, 'cards': [{'id': 1, 'name': 'Server', 'host': 'test.local', 'port': 443, 'url': 'https://test.local'}]}
            elif path.endswith('/network-settings'):
                value = {'enabled': False, 'allowed_cidrs': [], 'exclusions': [], 'max_hosts': 32}
            elif path.endswith('/settings'):
                value = {'enabled': True, 'public_url': 'https://test.local/mcp/'}
            else:
                value = {'items': [], 'next_before': None}
            route.fulfill(json=value)
        page.route('**/api/**', api)
        page.goto(os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18789/ui/') + harness.name)
        page.locator('details').filter(has=page.get_by_role('heading', name='Клиенты', exact=True)).locator('summary').click()
        page.get_by_role('button', name='Выбрать записи', exact=True).click()
        page.get_by_label('Standalone secret', exact=True).check()
        expect(page.get_by_text('Закрыто общим переключателем', exact=False)).to_be_visible()
        expect(page.get_by_role('region', name='Доступ к записям хранилища по MCP').get_by_text('Доступны метаданные: 0 · Доступны секреты: 0', exact=True)).to_be_visible()
        expect(page.get_by_text('Доступ показан по сохранённым настройкам', exact=False)).to_be_visible()
        expect(page.get_by_text('Метаданные: запись не выбрана, в записи выключено «Доступно по MCP»', exact=True)).to_be_visible()
        page.get_by_role('button', name='Карточки', exact=True).click()
        page.get_by_role('checkbox', name='Server', exact=True).check()
        page.get_by_role('button', name='Хранилище', exact=True).click()
        expect(page.get_by_label('Standalone secret', exact=True)).to_be_checked()
        page.get_by_role('button', name='Сохранить выбранные записи').click()
        expect(page.get_by_role('alert')).to_have_text('Synthetic retry')
        expect(page.get_by_label('Standalone secret', exact=True)).to_be_checked()
        page.get_by_role('button', name='Сохранить выбранные записи').click()
        expect(page.get_by_role('button', name='Сохранить выбранные записи')).to_be_disabled()
        assert credentials == [11] and cards == []
        expect(page.get_by_role('region', name='Доступ к записям хранилища по MCP').get_by_text('Доступны метаданные: 1 · Доступны секреты: 0', exact=True)).to_be_visible()
        expect(page.get_by_text('Метаданные: доступно', exact=True)).to_be_visible()
        expect(page.get_by_text('Секрет: у ключа нет права', exact=True)).to_be_visible()
        page.get_by_role('button', name='Карточки', exact=True).click()
        expect(page.get_by_role('checkbox', name='Server', exact=True)).to_be_checked()
        page.get_by_role('button', name='Сохранить выбранные карточки').click()
        expect(page.get_by_role('button', name='Сохранить выбранные карточки')).to_be_disabled()
        assert cards == [1] and writes == ['credentials', 'cards']
        page.get_by_role('button', name='Хранилище', exact=True).click()
        for width in [1100, 390, 320]:
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        page.get_by_label('Globally closed', exact=True).check()
        page.get_by_role('button', name='Назад к клиентам').click()
        expect(page.get_by_text('Выбрано записей: 1 из 2', exact=True)).to_be_visible()
        page.get_by_role('button', name='Выбрать записи', exact=True).click()
        expect(page.get_by_label('Globally closed', exact=True)).not_to_be_checked()
        assert not errors, errors
        browser.close()
        print('Credential picker: independent drafts/saves, retry, back, counts and 3 viewport widths passed')


if __name__ == '__main__':
    main()
