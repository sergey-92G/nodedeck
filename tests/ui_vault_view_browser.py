"""Vault view switching with synthetic metadata; no secret requests."""
from pathlib import Path

from playwright.sync_api import sync_playwright, expect
import ui_mcp_browser as harness

harness.HARNESS = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module">
import React from 'react';import {createRoot} from 'react-dom/client';
import {VaultPage} from './src/Vault.jsx';import './src/style.css';import './src/service-card.css';
const apps=[{id:1,name:'App A',host:'one.test'},{id:2,name:'App B',host:'two.test'}];
const groups=[{id:1,name:'Parent',service_ids:[]},{id:2,name:'Child',parent_id:1,service_ids:[]},{id:3,name:'Deep',parent_id:2,service_ids:[1]},{id:4,name:'Sibling',service_ids:[2]}];
createRoot(document.getElementById('root')).render(React.createElement('main',{style:{padding:16,maxWidth:1000,margin:'auto'}},React.createElement(VaultPage,{apps,groups,renderApp:app=>React.createElement('article',{className:'app-card service-tile'},app.name)})));
</script>"""

with harness.temporary_harness(Path(__file__).resolve().parents[1]) as fixture, sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width': 1138, 'height': 892})
    errors, requests = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    rows = [dict(id=i, name=f'Credential {i}', kind='password', username='test',
                 service_ids=[i] if i < 3 else [], manual_service_ids=[], auto_service_ids=[])
            for i in range(1, 5)]

    def route(request):
        requests.append(request.request.url)
        request.fulfill(json=rows if request.request.url.endswith('/keys') else {})

    page.route('**/api/**', route)
    page.goto('http://127.0.0.1:18796/ui/' + fixture.name)
    expect(page.locator('.credential-info')).to_have_count(4)
    page.get_by_role('button', name='Свернуть всё', exact=True).click()
    groups = page.locator('.vault-board > .group-collection > section')
    assert groups.nth(1).bounding_box()['y'] > groups.nth(0).bounding_box()['y']
    page.get_by_role('button', name='Список', exact=True).click()
    expect(page.get_by_role('button', name='Список', exact=True)).to_have_attribute('aria-pressed', 'true')
    assert groups.nth(1).bounding_box()['y'] > groups.nth(0).bounding_box()['y']
    page.get_by_role('button', name='Развернуть всё', exact=True).click()
    expect(page.locator('.vault-board .app-grid:not(.list-view)')).to_have_count(0)
    expect(page.locator('.credential-info')).to_have_count(4)
    page.get_by_role('button', name='Мои группы', exact=True).click()
    expect(page.get_by_role('region', name='Группа Deep', exact=True)).to_be_visible()
    expect(page.locator('.credential-info')).to_have_count(4)
    page.get_by_role('button', name='Карточки', exact=True).click()
    expect(page.locator('.vault-board .groups-list')).to_have_count(0)
    expect(page.locator('.vault-board .list-view')).to_have_count(0)
    page.get_by_label('Поиск в хранилище').fill('Credential 1')
    expect(page.get_by_role('region', name='Группа Deep', exact=True)).to_be_visible()
    expect(page.locator('.credential-info')).to_have_count(1)
    page.get_by_label('Поиск в хранилище').fill('')
    for view in ('Список', 'Карточки'):
        page.get_by_role('button', name=view, exact=True).click()
        page.set_viewport_size({'width': 390, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert not errors, errors
    assert all(url.endswith('/keys') for url in requests), requests
    browser.close()
print('PASS: vault grid/list, IP/manual/deep groups, unlinked records, search, mobile; no secret requests')
