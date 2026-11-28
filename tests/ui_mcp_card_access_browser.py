import os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
import ui_mcp_browser as harness
harness.HARNESS = """<!doctype html><div id="root"></div><script type="module">
import React from 'react';import {createRoot} from 'react-dom/client';import {McpCardAccess} from './src/McpCardAccess.jsx';import './src/style.css';
createRoot(document.getElementById('root')).render(React.createElement(McpCardAccess,{notify:()=>{},clientId:7}));
</script>"""
with harness.temporary_harness(Path(__file__).resolve().parents[1]) as fixture,sync_playwright() as p:
 browser=p.chromium.launch();page=browser.new_page();state={'total':145,'enabled':31,'service_ids':list(range(1,32)),'cards':[]};calls=[]
 def route(r):
  if r.request.method=='PUT':
   enabled=r.request.post_data_json['enabled'];calls.append(enabled);state['enabled']=145 if enabled else 0;state['service_ids']=list(range(1,146)) if enabled else []
  r.fulfill(json=state)
 page.route('**/api/mcp/clients/7/card-access',route)
 page.goto(os.environ.get('NETDASH_UI_TEST_URL','http://127.0.0.1:18790/ui/')+fixture.name)
 expect(page.get_by_role('status')).to_have_text('Доступно карточек: 31 из 145')
 page.get_by_role('button',name='Разрешить все карточки',exact=True).click()
 expect(page.get_by_role('status')).to_have_text('Доступно карточек: 145 из 145')
 page.get_by_role('button',name='Закрыть все карточки',exact=True).click()
 expect(page.get_by_role('status')).to_have_text('Доступно карточек: 0 из 145')
 assert calls==[True,False]
 page.set_viewport_size({'width':390,'height':844})
 assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
 browser.close()
print('PASS: mixed visibility, enable, disable, mobile layout')
