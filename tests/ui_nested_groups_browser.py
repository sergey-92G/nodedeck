import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
import ui_mcp_browser as harness

harness.HARNESS = """<!doctype html><div id="root"></div><script type="module">
import React from 'react';import {createRoot} from 'react-dom/client';import {GroupBoard} from './src/GroupBoard.jsx';import './src/style.css';
const groups=Array.from({length:4},(_,i)=>({id:i+1,name:`Level ${i+1}`,parent_id:i||null,service_ids:i===3?[1]:[]}));
const noop=()=>{};
createRoot(document.getElementById('root')).render(React.createElement(GroupBoard,{sort:'name',apps:[{id:1,name:'Deep card',host:'example.test',port:80}],groups,mode:'manual',hostName:x=>x,isCollapsed:()=>false,toggle:noop,collapseAll:noop,view:'grid',onHealthCheck:noop,onSaved:noop,renderCard:a=>React.createElement('div',{className:'test-card'},a.name)}));
</script>"""
with harness.temporary_harness(Path(__file__).resolve().parents[1]) as fixture, sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.route('**/api/**', lambda r: r.fulfill(json={}))
    page.goto(os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18790/ui/') + fixture.name)
    expect(page.locator('[data-group="manual:1"] [data-group="manual:2"] [data-group="manual:3"] [data-group="manual:4"] .test-card')).to_have_text('Deep card')
    expect(page.locator('[data-group="manual:1"] > header .count-badge')).to_have_text('1')
    assert not errors, errors
    browser.close()
print('PASS: four nested levels rendered with descendant count')
