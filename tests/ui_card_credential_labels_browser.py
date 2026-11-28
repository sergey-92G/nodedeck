"""Visible credential references in both card layouts, without secret values."""
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
import ui_mcp_browser as harness

harness.HARNESS = '''<!doctype html><meta charset="utf-8"><div id="root"></div><script type="module">
import React from 'react';import {createRoot} from 'react-dom/client';import {ServiceCard} from './src/ServiceCard.jsx';import {Server} from 'lucide-react';import './src/style.css';
const app={id:1,name:'Router',title:'Router',host:'192.0.2.1',port:80,url:'http://192.0.2.1',protocol:'http',Icon:Server,credential_counts:{secret:2,username:1},credential_links:[{id:1,name:'Router administration',automatic:true},{id:2,name:'Emergency account',automatic:false}]};
createRoot(document.getElementById('root')).render(React.createElement('div',{className:'group-board'},React.createElement('div',{className:'app-grid'},React.createElement(ServiceCard,{app,index:0,favorites:[],setCredentialService:()=>document.body.dataset.opened='yes'}))));
</script>'''
with harness.temporary_harness(Path(__file__).resolve().parents[1]) as fixture, sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page(viewport={'width':900,'height':600})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto('http://127.0.0.1:18796/ui/'+fixture.name)
    expect(page.get_by_text('Router administration',exact=True)).to_be_visible()
    expect(page.get_by_text('По IP:порту',exact=True)).to_be_visible()
    expect(page.get_by_text('Связано вручную',exact=True)).to_be_visible()
    page.get_by_role('button',name='Router administration По IP:порту').click()
    expect(page.locator('body')).to_have_attribute('data-opened','yes')
    for list_view in [False,True]:
        page.locator('.app-grid').evaluate('(el,list)=>el.classList.toggle("list-view",list)',list_view)
        page.wait_for_timeout(300)
        assert page.locator('.card-credential-links').evaluate('(el)=>{const a=el.getBoundingClientRect(), b=el.closest("article").getBoundingClientRect();return a.bottom<=b.bottom && a.right<=b.right}')
        page.screenshot(path=str(Path('build')/('credential-labels-list.png' if list_view else 'credential-labels-grid.png')))
    assert not errors,errors
    browser.close()
print('PASS: named automatic/manual references in grid and list; opens linked credentials')
