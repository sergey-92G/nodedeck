"""Actual update form with synthetic manager responses."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
import ui_mcp_browser as harness

harness.HARNESS = '''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module">
import React from 'react';import {createRoot} from 'react-dom/client';
import {UpdateModal} from './src/Updates.jsx';import './src/style.css';
createRoot(document.getElementById('root')).render(React.createElement(UpdateModal,{onClose:()=>{}}));
</script>'''

with harness.temporary_harness(Path(__file__).resolve().parents[1]) as fixture, sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width': 1074, 'height': 892})
    errors, saves = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    cfg = dict(check_enabled=False, auto_install=False, interval=15, window='02:00-04:00', timezone='UTC', retention=7)

    def route(route):
        url = route.request.url
        if route.request.method == 'PUT':
            saves.append(route.request.post_data_json)
            cfg.update(saves[-1])
            route.fulfill(json={'ok': True})
        elif url.endswith('/backups'):
            route.fulfill(json={'backups': []})
        else:
            route.fulfill(json={'automation': cfg, 'operation': 'idle'})

    page.route('**/api/**', route)
    page.goto(os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18796/ui/') + fixture.name)
    limit = page.get_by_label('Автоочистка: сколько последних копий хранить')
    expect(limit).to_have_value('7')
    interval = page.get_by_label('Интервал проверки, минут')
    interval.fill('30')
    page.get_by_role('button', name='Оставлять 3 копии', exact=True).click()
    page.get_by_role('button', name='Сохранить автоочистку', exact=True).click()
    expect(limit).to_be_enabled()
    assert saves[-1]['retention'] == 3 and saves[-1]['interval'] == 15
    expect(interval).to_have_value('30')
    page.get_by_role('button', name='Сохранить расписание', exact=True).click()
    expect(limit).to_be_enabled()
    assert saves[-1]['retention'] == 3 and saves[-1]['interval'] == 30
    limit.fill('0')
    page.get_by_role('button', name='Сохранить автоочистку', exact=True).click()
    assert len(saves) == 2
    limit.fill('3')
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert not errors, errors
    browser.close()
print('PASS: retention preset/save, independent schedule draft, validation, mobile')
