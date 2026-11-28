"""Network policy editing in the actual MCP settings component, synthetic APIs."""
import os
from urllib.parse import urlsplit
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from ui_mcp_browser import temporary_harness


def main():
    root = Path(__file__).resolve().parents[1]
    with temporary_harness(root) as harness, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': 1100, 'height': 900})
        errors, writes = [], []
        page.on('pageerror', lambda e: errors.append(str(e)))
        fail_load = [True]
        policy = {'enabled': False, 'allowed_cidrs': [], 'exclusions': [], 'max_hosts': 32}

        def api(route):
            path = urlsplit(route.request.url).path
            if path.endswith('/network-settings'):
                if fail_load[0]:
                    fail_load[0] = False
                    route.fulfill(status=503, json={'detail': 'Temporary error'})
                    return
                if route.request.method == 'PUT':
                    policy.update(route.request.post_data_json)
                    writes.append(dict(policy))
                route.fulfill(json=policy)
            elif path.endswith('/clients'):
                route.fulfill(json={'clients': [{'id': 1, 'name': 'Synthetic', 'scopes': [], 'expires_at': '2099-01-01T00:00:00Z'}], 'scopes': {'network:analyze': 'Анализ занятости IP без резервирования'}})
            elif path.endswith('/credential-access'):
                route.fulfill(json={'total': 0, 'enabled': 0, 'credential_ids': [], 'credentials': []})
            elif path.endswith('/card-access'):
                route.fulfill(json={'service_ids': [], 'cards': [], 'total': 0, 'enabled': 0})
            elif path.endswith('/settings'):
                route.fulfill(json={'enabled': True, 'public_url': 'https://test.local/mcp/'})
            else:
                route.fulfill(json={'items': [], 'next_offset': None})

        page.route('**/api/**', api)
        page.goto(os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18788/ui/') + harness.name)
        section = page.locator('details').filter(has=page.get_by_role('heading', name='Анализ IP', exact=True))
        expect(section).not_to_have_attribute('open', '')
        section.locator('summary').click()
        section.get_by_role('button', name='Повторить загрузку анализа IP').click()
        section.get_by_label('Разрешённые сети IPv4', exact=True).fill('192.168.1.0/24')
        section.get_by_label('Исключённые IP и сети', exact=True).fill('192.168.1.1,192.168.1.128/25')
        section.get_by_label('Разрешить анализ IP', exact=True).check()
        section.get_by_label('Адресов за запрос', exact=True).fill('16')
        expect(page.locator('body')).to_have_attribute('data-dirty', 'true')
        page.locator('details').filter(has=page.get_by_role('heading', name='Клиенты', exact=True)).locator('summary').click()
        page.get_by_role('button', name='Выбрать карточки', exact=True).click()
        expect(page.locator('body')).to_have_attribute('data-dirty', 'true')
        page.get_by_role('button', name='Назад к клиентам').click()
        expect(section.get_by_label('Адресов за запрос', exact=True)).to_have_value('16')
        section.get_by_role('button', name='Сохранить анализ IP').click()
        expect(page.locator('body')).to_have_attribute('data-dirty', 'false')
        assert writes == [{'enabled': True, 'allowed_cidrs': ['192.168.1.0/24'], 'exclusions': ['192.168.1.1', '192.168.1.128/25'], 'max_hosts': 16}]
        for width in (1100, 390, 320):
            page.set_viewport_size({'width': width, 'height': 900})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.get_by_role('button', name='Новый токен', exact=True).click()
        expect(page.get_by_label('Анализ занятости IP без резервирования', exact=True)).not_to_be_checked()
        assert not errors, errors
        browser.close()
    print('IP analysis UI: defaults, save, dirty state, token scope, responsive layouts passed')


if __name__ == '__main__':
    main()
