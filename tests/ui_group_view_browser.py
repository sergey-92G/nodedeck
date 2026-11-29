"""Group view acceptance on a local Vite server with synthetic data."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright, expect
import ui_mcp_browser as harness

harness.HARNESS = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><div id="root"></div><script type="module">
import React,{useState} from 'react';import {createRoot} from 'react-dom/client';
import {GroupBoard} from './src/GroupBoard.jsx';import './src/style.css';
const noop=()=>{};
const groups=[{id:1,name:'Parent',service_ids:[]},{id:2,name:'Sibling',service_ids:[]},{id:3,name:'Child A',parent_id:1,service_ids:[1]},{id:4,name:'Child B',parent_id:1,service_ids:[]}];
function Fixture(){const [view,setView]=useState('grid'),[closed,setClosed]=useState(['manual:1','manual:2','manual:3','manual:4','manual:none','ip:one.test','ip:two.test']),[mode,setMode]=useState('manual');return React.createElement('main',{style:{padding:16,maxWidth:1000,margin:'auto'}},React.createElement('button',{onClick:()=>setView(view==='grid'?'list':'grid')},'Switch view'),React.createElement('button',{onClick:()=>setMode(mode==='manual'?'ip':'manual')},'Switch grouping'),React.createElement(GroupBoard,{sort:'name',apps:[{id:1,name:'App',host:'one.test',port:80},{id:2,name:'Other',host:'two.test',port:80}],groups,mode,hostName:x=>x,isCollapsed:key=>closed.includes(key),toggle:key=>setClosed(old=>old.includes(key)?old.filter(x=>x!==key):[...old,key]),collapseAll:noop,view,onHealthCheck:noop,onSaved:noop,renderCard:a=>React.createElement('div',null,a.name)}))}
createRoot(document.getElementById('root')).render(React.createElement(Fixture));
</script>"""

with harness.temporary_harness(Path(__file__).resolve().parents[1]) as fixture, sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width': 1138, 'height': 892})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/api/**', lambda route: route.fulfill(json={}))
    page.goto(os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18796/ui/') + fixture.name)

    def bounds(key):
        return page.locator(f'[data-group="{key}"]').bounding_box()

    expect(page.locator('.group-collection')).to_have_count(1)
    assert bounds('manual:2')['y'] > bounds('manual:1')['y']
    page.get_by_text('Switch view', exact=True).click()
    expect(page.locator('.group-collection')).to_have_count(1)
    assert bounds('manual:2')['y'] > bounds('manual:1')['y']
    page.get_by_text('Switch view', exact=True).click()
    page.locator('[data-group="manual:1"] > header .host-group-toggle').click()
    expect(page.locator('.group-collection')).to_have_count(2)
    assert bounds('manual:4')['y'] > bounds('manual:3')['y']
    assert bounds('manual:1')['width'] > 900
    page.get_by_text('Switch view', exact=True).click()
    expect(page.locator('.group-collection')).to_have_count(2)
    assert bounds('manual:4')['y'] > bounds('manual:3')['y']
    page.get_by_text('Switch view', exact=True).click()
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.set_viewport_size({'width': 1138, 'height': 892})
    page.get_by_text('Switch grouping', exact=True).click()
    expect(page.locator('[data-group="ip:one.test"]')).to_be_visible()
    assert bounds('ip:two.test')['y'] > bounds('ip:one.test')['y']
    page.get_by_text('Switch view', exact=True).click()
    expect(page.locator('.group-collection')).to_have_count(1)
    assert bounds('ip:two.test')['y'] > bounds('ip:one.test')['y']
    assert not errors, errors
    browser.close()
print('PASS: manual, nested and IP groups stay in rows in both card views; mobile width; expansion preserved')
