"""Card credential creation/editing uses explicit service IDs and preserves secrets."""
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
import ui_mcp_browser as harness

harness.HARNESS = '''<!doctype html><meta charset="utf-8"><div id="root"></div><script type="module">
import React from 'react';import {createRoot} from 'react-dom/client';import {VaultPage} from './src/Vault.jsx';import './src/style.css';
const apps=[{id:1,name:'Router',host:'192.0.2.1',url:'http://192.0.2.1:80'},{id:2,name:'Neighbour',host:'192.0.2.1',url:'http://192.0.2.1:81'}];
createRoot(document.getElementById('root')).render(React.createElement(VaultPage,{apps,service:apps[0]}));
</script>'''
with harness.temporary_harness(Path(__file__).resolve().parents[1]) as fixture, sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    rows, writes, errors = [], [], []
    page.on('pageerror',lambda e:errors.append(str(e)))
    def route(r):
        if r.request.method == 'GET':
            r.fulfill(json=rows)
            return
        body = r.request.post_data_json
        writes.append((r.request.method,body))
        row = dict(id=1,auto_service_ids=[1],manual_service_ids=body['service_ids'],mcp_enabled=False,**body)
        row.pop('secret',None)
        rows[:] = [row]
        r.fulfill(json=row)
    page.route('**/api/keys**',route)
    page.goto('http://127.0.0.1:18796/ui/'+fixture.name)
    page.get_by_role('button',name='Добавить',exact=True).first.click()
    dialog = page.get_by_role('dialog')
    dialog.get_by_label('Название',exact=True).fill('Synthetic router')
    dialog.get_by_label('Логин',exact=True).fill('synthetic-user')
    dialog.get_by_label('Пароль',exact=True).fill('synthetic-secret')
    expect(dialog.get_by_label('Адрес',exact=True)).to_have_value('http://192.0.2.1:80')
    dialog.get_by_role('button',name='Сохранить',exact=True).click()
    expect(dialog).to_have_count(0)
    assert writes[0][0] == 'POST'
    assert writes[0][1]['service_ids'] == [1]
    assert writes[0][1]['secret'] == 'synthetic-secret'
    page.get_by_role('button',name='Изменить',exact=True).click()
    dialog.get_by_label('Название',exact=True).fill('Renamed')
    expect(dialog.get_by_label('Пароль',exact=True)).to_have_value('')
    dialog.get_by_role('button',name='Сохранить',exact=True).click()
    expect(dialog).to_have_count(0)
    assert writes[1][0] == 'PATCH'
    assert writes[1][1]['service_ids'] == [1]
    assert 'secret' not in writes[1][1]
    assert 'mcp_enabled' not in writes[1][1]
    assert not errors, errors
    browser.close()
print('PASS: create from card targets only that card; edit preserves links and existing secret')
