"""Autofill policy and form behavior on synthetic, local-only fields."""
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
import ui_mcp_browser as harness_module


def main():
    harness_module.HARNESS = '''<!doctype html><html><body><div id="root"></div><script type="module">
import React from 'react';
import {createRoot} from 'react-dom/client';
import {AppInput,AppTextarea} from './src/FormFields.jsx';
function Fixture(){
 const [visible,setVisible]=React.useState(false), ref=React.useRef(null);
 return React.createElement('form',{onSubmit:e=>{e.preventDefault();window.submitted=Object.fromEntries(new FormData(e.currentTarget))}},
  React.createElement(AppInput,{name:'search',type:'search',ref}),
  React.createElement(AppInput,{name:'secret',type:visible?'text':'password'}),
  React.createElement(AppInput,{name:'export',type:'password',autoComplete:'new-password'}),
  React.createElement(AppInput,{name:'username',authentication:true,autoComplete:'username'}),
  React.createElement(AppInput,{name:'password',type:'password',authentication:true,autoComplete:'current-password'}),
  React.createElement(AppTextarea,{name:'notes'}),
  React.createElement('button',{type:'button',onClick:()=>setVisible(!visible)},'Reveal'),
  React.createElement('button',{type:'button',onClick:()=>ref.current.focus()},'Focus'),
  React.createElement('button',{type:'submit'},'Save'));
}
createRoot(document.getElementById('root')).render(React.createElement(Fixture));
</script></body></html>'''
    root = Path(__file__).resolve().parents[1]
    with harness_module.temporary_harness(root) as harness, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(os.environ.get('NETDASH_UI_TEST_URL', 'http://127.0.0.1:18789/ui/') + harness.name)
        for name, policy in [('search', 'off'), ('secret', 'new-password'), ('export', 'new-password'), ('notes', 'off')]:
            field = page.locator(f'[name="{name}"]')
            expect(field).to_have_attribute('autocomplete', policy)
            for attribute in ('data-1p-ignore', 'data-lpignore', 'data-bwignore'):
                expect(field).to_have_attribute(attribute, 'true')
            field.fill('synthetic-' + name)
        for name, policy in [('username', 'username'), ('password', 'current-password')]:
            field = page.locator(f'[name="{name}"]')
            expect(field).to_have_attribute('autocomplete', policy)
            assert field.get_attribute('data-1p-ignore') is None
        page.get_by_text('Reveal', exact=True).click()
        expect(page.locator('[name="secret"]')).to_have_attribute('autocomplete', 'off')
        expect(page.locator('[name="secret"]')).to_have_value('synthetic-secret')
        page.get_by_text('Focus', exact=True).click()
        expect(page.get_by_role('searchbox')).to_be_focused()
        page.get_by_text('Save', exact=True).click()
        assert page.evaluate('window.submitted.secret') == 'synthetic-secret'
        assert page.evaluate('window.submitted.notes') == 'synthetic-notes'
        browser.close()
    print('Autofill acceptance passed: policy, authentication, reveal, refs, submission')


if __name__ == '__main__':
    main()
