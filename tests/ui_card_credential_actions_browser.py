"""Проверка копирования из рабочей карточки на синтетических данных."""
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

import ui_mcp_browser as harness

harness.HARNESS = '''<!doctype html><meta charset="utf-8"><div id="root"></div><script type="module">
import React from 'react';
import {createRoot} from 'react-dom/client';
import {Server} from 'lucide-react';
import {ServiceDetail} from './src/ServiceDetail.jsx';
import './src/style.css';
window.writes = [];
navigator.clipboard.writeText = async value => window.writes.push(value);
const root = createRoot(document.getElementById('root'));
const app = {id:1, title:'Router', host:'192.0.2.1', url:'http://192.0.2.1', protocol:'http', Icon:Server};
root.render(React.createElement(ServiceDetail, {
    app, apps:[app], groups:[], vaultEnabled:true,
    notify:text => document.body.dataset.notice = text,
    onClose:() => root.unmount()
}));
</script>'''

with harness.temporary_harness(Path(__file__).resolve().parents[1]) as fixture, sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    errors, calls = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    rows = [
        dict(id=1, kind='password', name='Synthetic 1', username='demo'),
        dict(id=2, kind='token', name='Synthetic 2', username=''),
    ]
    allowed = True
    values = {'username': 'synthetic-login', 'secret': 'synthetic-value'}

    def route(request):
        url = request.request.url.split('/api/', 1)[1]
        calls.append(url)
        if url == 'keys/for-service/1':
            request.fulfill(json=rows)
            return
        for action, value in values.items():
            if url == f'keys/1/card-action?service_id=1&action={action}':
                if allowed:
                    request.fulfill(json={'value': value})
                else:
                    request.fulfill(status=404, json={'detail': 'Связанные учётные данные не найдены'})
                return
        request.fulfill(status=500, json={'detail': 'unexpected request'})

    page.route('**/api/**', route)
    page.goto('http://127.0.0.1:18796/ui/' + fixture.name)
    expect(page.locator('.detail-access-row')).to_have_count(2)
    expect(page.get_by_role('button', name='Копировать логин: Synthetic 2')).to_have_count(0)
    assert calls == ['keys/for-service/1']

    login = page.get_by_role('button', name='Копировать логин: Synthetic 1')
    secret = page.get_by_role('button', name='Секрет: Synthetic 1')
    allowed = False
    login.click()
    expect(page.get_by_role('alert')).to_have_text('Связанные учётные данные не найдены')
    assert page.evaluate('writes') == []

    allowed = True
    page.evaluate("() => { navigator.clipboard.writeText = async () => { throw new Error('Clipboard permission denied'); }; }")
    login.click()
    expect(page.get_by_role('alert')).to_have_text('Не удалось скопировать в буфер обмена')
    assert page.evaluate('writes') == []
    page.evaluate('() => { navigator.clipboard.writeText = async value => window.writes.push(value); }')
    login.click()
    expect(page.locator('body')).to_have_attribute('data-notice', 'Логин скопирован')
    secret.click()
    expect(page.locator('body')).to_have_attribute('data-notice', 'Секрет скопирован')
    assert page.evaluate('writes') == list(values.values())

    allowed = False
    secret.click()
    expect(page.get_by_role('alert')).to_have_text('Связанные учётные данные не найдены')
    assert page.evaluate('writes') == list(values.values())
    assert calls == ['keys/for-service/1'] + [
        f'keys/1/card-action?service_id=1&action={action}'
        for action in ['username', 'username', 'username', 'secret', 'secret']
    ]
    assert not errors, errors
    browser.close()

print('PASS: service detail copies scoped values and leaves clipboard unchanged after unlinking')
