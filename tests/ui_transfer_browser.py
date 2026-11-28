"""Transfer interaction acceptance with synthetic files and intercepted API only."""
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
import ui_mcp_browser as harness

harness.HARNESS = """<!doctype html><meta charset="utf-8"><div id="root"></div>
<script type="module">
import React from 'react';import {createRoot} from 'react-dom/client';
import {TransferModal} from './src/Transfer.jsx';import './src/style.css';
createRoot(document.getElementById('root')).render(React.createElement(TransferModal,
{onClose:()=>{},onSaved:async()=>{},notify:()=>{}}));
</script>"""


def main():
    cards = [dict(name=f'Card {i:02}', host=f'host{i}.test', port=443,
                  protocol='https', refs=[f'service:{i}']) for i in range(30)]
    calls = []

    def api(route):
        body = route.request.post_data_json
        calls.append((route.request.url.rsplit('/', 1)[-1], body))
        if route.request.url.endswith('/preview'):
            route.fulfill(json={'cards': cards, 'groups': 1, 'unlinked_credentials': 1})
        elif route.request.url.endswith('/import'):
            route.fulfill(json=dict(groups=1, cards=1, updated_cards=0,
                                    credentials=0, reused_credentials=0))
        else:
            raise AssertionError('Unexpected API request')

    with harness.temporary_harness(Path(__file__).resolve().parents[1]) as fixture, sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        context.route('**/api/**', api)
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18802/ui/') + fixture.name)

        def upload(name, document):
            page.locator('input[type=file]').set_input_files(dict(
                name=name, mimeType='application/json', buffer=document.encode()))

        upload('valid.json', json.dumps({'format': 'netdash'}))
        expect(page.get_by_text('Выбрано: 30', exact=True)).to_be_visible()
        expect(page.locator('.transfer-selection-list > label')).to_have_count(24)
        page.get_by_role('button', name='Показать ещё').click()
        expect(page.locator('.transfer-selection-list > label')).to_have_count(30)
        upload('invalid.json', '{broken')
        expect(page.get_by_role('alert')).to_contain_text('Некорректный JSON')
        expect(page.locator('.transfer-file strong')).to_have_text('valid.json')
        expect(page.get_by_text('Выбрано: 30', exact=True)).to_be_visible()

        with page.expect_popup() as popup_info:
            page.get_by_role('button', name='Предпросмотр · 30', exact=True).click()
        popup = popup_info.value
        popup.get_by_role('textbox', name='Поиск в предпросмотре').fill('Card 00')
        expect(popup.locator('.app-card')).to_have_count(1)
        popup.get_by_label('Выбрать найденные').uncheck()
        expect(page.get_by_text('Выбрано: 29', exact=True)).to_be_visible()
        popup.get_by_role('button', name='Вернуться').click()
        page.get_by_role('button', name='Импортировать', exact=True).click()
        expect(page.get_by_role('button', name='Импортировать', exact=True)).to_be_enabled()
        imported = [body for name, body in calls if name == 'import'][-1]
        assert 'service:0' not in imported['selected_refs']
        assert len(imported['selected_refs']) == 29
        assert 'password' not in imported

        upload('encrypted.json', json.dumps({'format': 'netdash-encrypted'}))
        field = page.get_by_label('Пароль импорта')
        field.fill('synthetic-password')
        preview_count = len([name for name, _ in calls if name == 'preview'])
        page.wait_for_timeout(500)
        assert len([name for name, _ in calls if name == 'preview']) == preview_count
        page.get_by_role('button', name='Открыть предпросмотр').click()
        expect(page.get_by_text('Выбрано: 30', exact=True)).to_be_visible()
        assert calls[-1][1]['password'] == 'synthetic-password'
        upload('replacement.json', json.dumps({'format': 'netdash-encrypted', 'changed': True}))
        expect(field).to_have_value('')
        expect(page.get_by_role('button', name='Импортировать', exact=True)).to_be_disabled()
        assert not errors, errors
        browser.close()
    print('PASS: transfer file errors, pagination, filtered selection, import payload, explicit decryption and password reset')


if __name__ == '__main__':
    main()
