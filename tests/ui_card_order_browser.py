"""Local browser acceptance for card ordering with a fixture API."""
from playwright.sync_api import sync_playwright, expect

orders = {}
groups = [dict(id=1, name='Server', service_ids=[1, 2, 3])]
rows = [dict(id=i, name=f'App {i}', host='192.0.2.10', port=8000+i, url=f'http://192.0.2.10:{8000+i}', protocol='http') for i in range(1,4)]
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width':1366,'height':1000})
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    def route(r):
        path = r.request.url.split('/api')[-1]
        if path == '/service-groups/layout/order':
            if r.request.method == 'PUT':
                data = r.request.post_data_json
                orders[data['scope']] = data['service_ids']
                r.fulfill(json=data['service_ids'])
            else:
                r.fulfill(json=orders)
            return
        payload = {'/auth/setup':{'setup_required':False}, '/auth/me':{'username':'Test'}, '/settings':{'title':'NodeDeck','home_show_discovered_apps':True}, '/services':rows, '/hosts':[], '/service-groups':groups, '/scans':[], '/discovery/status':{}}
        r.fulfill(json=payload.get(path, {}))
    page.route('**/api/**', route)
    page.goto('http://127.0.0.1:18790/ui/')
    expect(page.locator('.app-card')).to_have_count(3)
    def drag(first, second):
        handle = page.get_by_label(f'Перетащить App {first}', exact=True)
        target = page.get_by_label(f'Перетащить App {second}', exact=True)
        expect(handle).to_be_enabled()
        a, z = handle.bounding_box(), target.bounding_box()
        page.mouse.move(a['x']+8, a['y']+8)
        page.mouse.down()
        page.mouse.move(a['x']+20, a['y']+15, steps=4)
        page.mouse.move(z['x']+8, z['y']+8, steps=12)
        page.mouse.up()
    drag(1, 3)
    expect(page.locator('.drag-handle').last).to_have_attribute('aria-label','Перетащить App 1')
    assert orders['ip:192.0.2.10'] == [2,3,1]
    page.reload()
    expect(page.locator('.drag-handle').last).to_have_attribute('aria-label','Перетащить App 1')
    page.get_by_role('button',name='Мои группы',exact=True).click()
    expect(page.locator('.drag-handle').first).to_have_attribute('aria-label','Перетащить App 1')
    drag(3, 1)
    expect(page.locator('.drag-handle').first).to_have_attribute('aria-label','Перетащить App 3')
    assert orders['manual:1'] == [3,1,2]
    assert orders['ip:192.0.2.10'] == [2,3,1]
    for width in (1366,390):
        page.set_viewport_size({'width':width,'height':1000})
        page.wait_for_timeout(400)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), page.evaluate('({width:innerWidth,scroll:document.documentElement.scrollWidth})')
    assert not errors, errors
    browser.close()
print('PASS: IP/manual drag, independent persisted order, reload, narrow viewport, no JS errors')
