"""Account dialog acceptance with synthetic API responses only."""
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
import ui_mcp_browser as harness_module


def main():
    harness_module.HARNESS = '''<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><body><div id="root"></div>
<script type="module">
import React from 'react';import {createRoot} from 'react-dom/client';
import {AccountModal} from './src/Account.jsx';import './src/style.css';
function Fixture(){const [open,setOpen]=React.useState(false);return React.createElement(React.Fragment,null,React.createElement('button',{onClick:()=>setOpen(true)},'Аккаунт'),open&&React.createElement(AccountModal,{username:'demo',onClose:()=>setOpen(false),onLogout:()=>setOpen(false)}))}
createRoot(document.getElementById('root')).render(React.createElement(Fixture));
</script></body></html>'''
    root = Path(__file__).resolve().parents[1]
    with harness_module.temporary_harness(root) as harness, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': 882, 'height': 892})
        errors, passwords = [], []
        unavailable = [False]
        page.on('pageerror', lambda error: errors.append(str(error)))

        def api(route):
            path = route.request.url.split('/api/')[-1]
            if path == 'auth/password':
                passwords.append(route.request.post_data_json)
                route.fulfill(status=204)
            elif path == 'auth/logout':
                route.fulfill(status=204)
            elif path == 'updates/status':
                route.fulfill(status=503 if unavailable[0] else 200,
                              json={'detail': 'Менеджер недоступен'} if unavailable[0] else {'operation': 'idle'})
            elif path == 'updates/backups':
                route.fulfill(json={'backups': [{'name': 'demo.tar.gz', 'created_at': '2026-11-22T00:00:00Z', 'size': 1024, 'commit': 'abcdef123'}]})
            elif path == 'updates/backups/demo.tar.gz':
                route.fulfill(body='synthetic archive', headers={'Content-Disposition': 'attachment; filename="demo.tar.gz"'})
            else:
                raise AssertionError(path)

        page.route('**/api/**', api)
        page.goto('http://127.0.0.1:18789/ui/' + harness.name)
        page.get_by_role('button', name='Аккаунт', exact=True).click()
        page.get_by_label('Текущий пароль', exact=True).fill('old-password')
        page.get_by_label('Новый пароль', exact=True).fill('new-password')
        page.get_by_label('Повторите новый пароль').fill('different-password')
        page.get_by_role('button', name='Изменить пароль').click()
        expect(page.get_by_role('alert')).to_have_text('Новые пароли не совпадают.')
        assert not passwords
        page.get_by_label('Повторите новый пароль').fill('new-password')
        page.get_by_role('button', name='Изменить пароль').click()
        expect(page.get_by_role('status')).to_contain_text('Пароль изменён')
        expect(page.get_by_label('Текущий пароль', exact=True)).to_have_value('')
        page.get_by_role('button', name='Резервные копии', exact=True).click()
        download = page.get_by_role('link', name='Скачать копию от')
        expect(download).to_be_visible()
        with page.expect_download() as result:
            download.click()
        assert result.value.suggested_filename == 'demo.tar.gz'
        unavailable[0] = True
        page.get_by_role('button', name='Обновить резервные копии').click()
        expect(page.get_by_role('alert')).to_contain_text('Менеджер недоступен')
        for width in (882, 390):
            page.set_viewport_size({'width': width, 'height': 892})
            assert page.locator('dialog').evaluate('(el)=>el.scrollWidth<=el.clientWidth')
        page.get_by_role('button', name='Выйти из аккаунта').click()
        expect(page.locator('dialog')).to_have_count(0)
        assert not errors, errors
        browser.close()
    print('Account UI passed: password validation, reset, backup download, manager failure, narrow layout, logout')


if __name__ == '__main__':
    main()
