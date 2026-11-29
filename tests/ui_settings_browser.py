"""Settings acceptance with synthetic API data; no production changes."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect
import ui_mcp_browser as harness_module


def main():
    harness_module.HARNESS = '''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><body><div id="root"></div><script type="module">
import React from 'react';
import {createRoot} from 'react-dom/client';
import {SettingsPage} from './src/Settings.jsx';
import './src/style.css';
createRoot(document.getElementById('root')).render(React.createElement('main',{style:{padding:16}},React.createElement(SettingsPage,{config:{title:'Test',arp_scan_enabled:false,runtime_options:{}},onSaved:()=>{},onOpenAccount:()=>{document.body.dataset.accountOpened='yes'},onRestored:()=>{document.body.dataset.restored='yes'},notify:(message)=>{document.body.dataset.notification=message}})));
</script></body></html>'''
    root = Path(__file__).resolve().parents[1]
    with harness_module.temporary_harness(root) as harness, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': 1138, 'height': 892})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))

        imports = []

        def api(route):
            path = urlsplit(route.request.url).path
            if path == '/api/settings/import':
                assert route.request.method == 'POST'
                imports.append(route.request.post_data_json)
                route.fulfill(json=imports[-1]['settings'])
                return
            assert route.request.method == 'GET', 'Only the synthetic restore may write settings'
            responses = {
                '/api/settings/schema': {'settings': {'properties': {'title': {'type': 'string'}, 'arp_scan_enabled': {'type': 'boolean'}}}, 'runtime': {'properties': {}}},
                '/api/mcp/settings': {'enabled': False, 'public_url': ''},
                '/api/mcp/clients': {'clients': [], 'scopes': {'cards:read': 'Просмотр карточек'}},
                '/api/mcp/network-settings': {'enabled': False, 'allowed_cidrs': [], 'exclusions': [], 'max_hosts': 32},
                '/api/mcp/logs': {'items': [], 'next_before': None},
            }
            assert path in responses, path
            route.fulfill(json=responses[path])

        page.route('**/api/**', api)
        page.goto(os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18789/ui/') + harness.name)
        search = page.get_by_role('searchbox')
        expect(page.get_by_label('Название пространства', exact=True)).to_be_visible()
        assert search.evaluate('(el)=>el.form === null')
        expect(search).to_have_attribute('autocomplete', 'off')
        search.fill('sergey')
        expect(page.get_by_text('Настройки не найдены.', exact=True)).to_be_visible()
        expect(page.get_by_text('Справочник TCP-портов', exact=True)).to_have_count(0)
        page.get_by_role('button', name='Сеть и здоровье', exact=True).click()
        expect(search).to_have_value('')
        switch = page.get_by_role('switch', name='ARP-обнаружение', exact=True)
        help_button = page.get_by_role('button', name='Справка: ARP-обнаружение', exact=True)
        help_button.click()
        expect(page.get_by_role('dialog', name='ARP-обнаружение')).to_be_visible()
        expect(switch).not_to_be_checked()
        page.keyboard.press('Escape')
        expect(page.get_by_role('dialog')).to_have_count(0)
        help_button.focus()
        page.keyboard.press('Enter')
        expect(page.get_by_role('dialog')).to_be_visible()
        page.get_by_role('button', name='Закрыть справку').click()
        expect(switch).not_to_be_checked()
        expect(page.locator('.settings-nav').get_by_role('button', name='MCP', exact=True)).to_have_count(0)
        page.get_by_role('button', name='Интеграции', exact=True).click()
        expect(page.get_by_role('heading', name='MCP', exact=True)).to_be_visible()
        mcp_switch = page.get_by_role('switch', name='Включить MCP-сервер', exact=True)
        mcp_save = page.get_by_role('button', name='Сохранить настройки', exact=True)
        expect(mcp_save).to_be_disabled()
        mcp_switch.check()
        expect(mcp_save).to_be_enabled()
        mcp_switch.uncheck()
        expect(mcp_save).to_be_disabled()
        for width in (1138, 390, 320):
            page.set_viewport_size({'width': width, 'height': 892})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), f'overflow at {width}'
        page.get_by_role('button', name='Обслуживание', exact=True).click()
        page.get_by_role('button', name='Открыть личный аккаунт').click()
        expect(page.locator('body')).to_have_attribute('data-account-opened', 'yes')
        picker = page.get_by_label('Восстановить резервную копию', exact=True)
        assert picker.evaluate('(el)=>el.form === null')
        confirm = page.get_by_role('button', name='Заменить данные из копии')

        def select_backup(name, body):
            picker.set_input_files({'name': name, 'mimeType': 'application/json', 'buffer': body})

        valid = b'{"format":"netdash-backup","format_version":1,"settings":{"title":"Restored"}}'
        select_backup('previous.json', valid)
        expect(confirm).to_be_visible()
        select_backup('broken.json', b'{')
        expect(confirm).to_have_count(0)
        expect(page.locator('body')).to_have_attribute('data-notification', 'Не удалось прочитать JSON-файл.')
        assert not imports
        page.evaluate("""() => {
            const read = File.prototype.text;
            File.prototype.text = function() {
                return this.name === 'slow.json'
                    ? new Promise(resolve => { window.finishSlowBackup = () => read.call(this).then(resolve); })
                    : read.call(this);
            };
        }""")
        select_backup('slow.json', valid.replace(b'Restored', b'Old'))
        page.wait_for_function('typeof window.finishSlowBackup === "function"')
        select_backup('current.json', valid)
        expect(page.get_by_text('current.json', exact=True)).to_be_visible()
        page.evaluate('window.finishSlowBackup()')
        expect(page.get_by_text('slow.json', exact=True)).to_have_count(0)
        confirm.click()
        expect(page.locator('body')).to_have_attribute('data-restored', 'yes')
        assert len(imports) == 1 and imports[0]['settings']['title'] == 'Restored'
        assert not errors, errors
        browser.close()
    print('Settings acceptance passed: search isolation, results, help mouse/keyboard, MCP integration, responsive layout, backup selection races, and restore')


if __name__ == '__main__':
    main()
