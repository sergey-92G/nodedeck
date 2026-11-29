"""Visual/layout acceptance for shared UI components, using mock API only."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

BASE = os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18789/ui/')
OUTPUT = Path('data/design-system')
OUTPUT.mkdir(parents=True, exist_ok=True)
HTML = '''<html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><body><div id="root"></div><script type="module">
import React from '/ui/node_modules/.vite/deps/react.js';
import ReactDOM from '/ui/node_modules/.vite/deps/react-dom_client.js';
import {SettingsPage,Login} from '/ui/src/Settings.jsx';
import {Setup} from '/ui/src/Setup.jsx';
import {NotesPage} from '/ui/src/Resources.jsx';
import {VaultPage} from '/ui/src/Vault.jsx';
import {DevicesPage} from '/ui/src/Infrastructure.jsx';
import '/ui/node_modules/@fontsource-variable/manrope/index.css';
import '/ui/src/style.css';
const config={title:'Домашняя инфраструктура',theme:'light',home_show_discovered_apps:true,accent_color:'#7855d8'};
const props={config,onSaved:()=>{},notify:()=>{},onComplete:()=>{},onLogin:()=>{},apps:[],onServices:()=>{}};
const kind=new URLSearchParams(location.search).get('screen');
const component={settings:SettingsPage,login:Login,setup:Setup,devices:DevicesPage,notes:NotesPage,keys:VaultPage}[kind];
ReactDOM.createRoot(document.getElementById('root')).render(React.createElement('main',{},React.createElement(component,props)));
</script></body></html>'''
DEVICE = dict(id=1,name='Домашний сервер с длинным названием',host='192.168.1.70',mac_address='00:11:22:33:44:55',netmask='255.255.255.0',wol_port=9,check_ports=[22,8006],wake_timeout=120,status='online',description='Приложения и резервные копии',last_checked=None,source='manual')

def mock(route):
    path=route.request.url.split('/api')[-1]
    values={
        '/devices':[DEVICE], '/devices/actions':[],
        '/notes':[dict(id=1,title='Домашняя инфраструктура',content='Адреса серверов и инструкции',pinned=True)],
        '/keys':[dict(id=1,name='Сервер приложений',kind='password',service_ids=[],manual_service_ids=[],auto_service_ids=[],mcp_enabled=False)],
        '/settings/schema':{'settings':{'properties':{'title':{'type':'string'},'theme':{'type':'string'},'home_show_discovered_apps':{'type':'boolean'},'accent_color':{'type':'string'}}},'runtime':{'properties':{}}},
    }
    route.fulfill(json=values.get(path,{'method':'disabled'}))

def fits(page):
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), 'Page overflow'
    for dialog in page.locator('dialog[open]').all():
        assert dialog.evaluate('(el)=>el.scrollWidth<=el.clientWidth'), 'Dialog overflow'
    for container in page.locator('.device-buttons,.device-settings,.dialog-actions,.resource-actions').all():
        boxes=[b.bounding_box() for b in container.locator('button:visible,a:visible').all()]
        for index,a in enumerate(boxes):
            for b in boxes[index+1:]:
                assert not(a['x']<b['x']+b['width']-1 and a['x']+a['width']>b['x']+1 and a['y']<b['y']+b['height']-1 and a['y']+a['height']>b['y']+1), 'Actions overlap'

with sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page()
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.route('**/api/**',mock)
    page.route('**/design-check?*',lambda r:r.fulfill(body=HTML,content_type='text/html'))
    for screen in ['settings','devices','notes','keys','login','setup']:
        for width in [1440,768,390,320]:
            page.set_viewport_size({'width':width,'height':1000})
            page.goto(BASE+'design-check?screen='+screen)
            expect(page.locator('h1')).to_be_visible()
            if screen=='devices':expect(page.locator('.device-card')).to_have_count(1)
            if screen=='notes':expect(page.locator('.resource-card')).to_have_count(1)
            if screen=='keys':expect(page.locator('.credential-standalone')).to_have_count(1)
            for theme in ['light','dark']:
                page.evaluate('(theme)=>document.documentElement.dataset.theme=theme',theme)
                page.wait_for_timeout(220)
                fits(page)
                page.screenshot(path=str(OUTPUT/f'{screen}-{width}-{theme}.png'),full_page=True)
            if screen in ['notes','keys','devices']:
                if screen=='devices':
                    page.locator('.device-settings summary').click()
                    page.locator('.device-settings').get_by_role('button',name='Параметры устройства',exact=True).click()
                else:
                    button = 'Изменить' if screen=='keys' else 'Редактировать'
                    page.get_by_role('button',name=button,exact=True).click()
                expect(page.locator('dialog')).to_be_visible()
                page.wait_for_timeout(220)
                fits(page)
                page.screenshot(path=str(OUTPUT/f'{screen}-{width}-editor.png'),full_page=True)
            print(screen,width,'OK',flush=True)
    # A touch viewport must retain useful hit targets.
    touch=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    tp=touch.new_page();tp.route('**/api/**',mock);tp.route('**/design-check?*',lambda r:r.fulfill(body=HTML,content_type='text/html'))
    tp.goto(BASE+'design-check?screen=devices');expect(tp.locator('.device-card')).to_be_visible();fits(tp)
    tp.locator('.device-settings summary').click()
    for target in tp.locator('.device-buttons button,.device-settings summary,.device-settings button').all():
        box=target.bounding_box()
        assert box['height']>=44 and box['width']>=44, 'Device touch target below 44px'
    fits(tp)
    assert not errors,errors
    browser.close()
print('PASS: six screens, four widths, both themes, editors, touch targets; mock API only')
