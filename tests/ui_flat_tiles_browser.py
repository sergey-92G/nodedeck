"""Flat tiles in the real application; synthetic API, local Vite only."""
import os
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width': 1074, 'height': 892})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    cards = [dict(id=i, name=f'Synthetic {i}', url=f'https://192.0.2.{i}',
                  host=f'192.0.2.{i}', port=443, protocol='https', pinned=i == 1,
                  status='online', icon='server') for i in (1, 2)]
    def route_api(route):
        path = urlsplit(route.request.url).path.removeprefix('/api')
        value = {
            '/auth/setup': {'setup_required': False}, '/auth/me': {'username': 'test'},
            '/settings': {'theme': 'light', 'title': 'Fixture', 'show_vault': True,
                          'services_columns': 'compact', 'card_style': 'default'},
            '/services': cards, '/service-groups': [], '/scans': [], '/hosts': [],
            '/discovery/status': {},
        }.get(path, [])
        route.fulfill(json=value)
    page.route('**/api/**', route_api)
    page.goto(os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18802/ui/'))
    page.get_by_role('button', name='Только плитки', exact=True).click()
    expect(page.locator('.library .app-grid > article')).to_have_count(2)
    expect(page.locator('.server-group')).to_have_count(0)
    page.locator('.sidebar nav').get_by_role('button', name='Избранное').click()
    expect(page.locator('.library .app-grid > article')).to_have_count(1)
    page.reload()
    expect(page.get_by_role('button', name='Только плитки', exact=True)).to_have_attribute('aria-pressed', 'true')
    page.get_by_role('button', name='Авто по IP', exact=True).click()
    expect(page.locator('.server-group').first).to_be_visible()
    page.get_by_role('button', name='Только плитки', exact=True).click()
    page.get_by_role('textbox', name='Поиск приложений').fill('absent')
    expect(page.get_by_role('heading', name='Ничего не нашлось')).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert not errors, errors
    browser.close()
print('PASS: flat tiles, favorites, persisted mode, grouping return, search, mobile width')
