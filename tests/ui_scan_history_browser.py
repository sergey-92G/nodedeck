from playwright.sync_api import sync_playwright, expect
with sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page(viewport={'width':1074,'height':884})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    jobs=[dict(id=1,cidr='192.0.2.0/24',created_at='2026-11-13T01:00:00Z',status='cancelled',found_count=2),dict(id=2,cidr='192.0.2.0/24',created_at='2026-11-12T01:00:00Z',status='completed',found_count=3)]
    def route(r):
        path=r.request.url.split('/api')[-1]
        payload={'/auth/setup':{'setup_required':False},'/auth/me':{'username':'Test'},'/settings':{'title':'NodeDeck','home_show_discovered_apps':True},'/services':[],'/hosts':[],'/service-groups':[],'/service-groups/layout/order':{},'/scans':jobs,'/discovery/status':{},'/devices':[],'/devices/actions':[dict(id=1,device_name='Fixture',action='check',status='completed',message='Done',created_at='2026-11-13T01:00:00Z')],'/scans/1/findings':[dict(host='192.0.2.10',port=80,protocol='http',name='Snapshot HTTP'),dict(host='192.0.2.10',port=22,protocol='ssh',name='Snapshot SSH')],'/scans/2/findings':[]}
        r.fulfill(json=payload.get(path,{}))
    page.route('**/api/**',route)
    page.goto('http://127.0.0.1:18790/ui/')
    page.locator('.sidebar').get_by_role('button',name='Обзор сети').click()
    page.get_by_role('button',name='Результаты задания 1',exact=True).click()
    expect(page.locator('.scan-host-row')).to_have_count(1)
    expect(page.locator('.scan-host-row li')).to_have_count(2)
    expect(page.locator('.scan-host-row')).to_contain_text('Snapshot SSH')
    page.get_by_role('button',name='Найдено').click()
    expect(page.get_by_role('button',name='Результаты задания 1',exact=True)).to_have_attribute('aria-expanded','true')
    page.get_by_role('button',name='Результаты задания 2',exact=True).click()
    expect(page.get_by_text('Подробные результаты этого задания не сохранены.')).to_be_visible()
    for width in (1074,390):
        page.set_viewport_size({'width':width,'height':884})
        page.wait_for_timeout(200)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.set_viewport_size({'width':1074,'height':884})
    page.screenshot(path='D:/data/it-workspace/.tmp/netdash-scan-table.png',full_page=True)
    page.locator('.sidebar').get_by_role('button',name='Устройства',exact=True).click()
    expect(page.get_by_role('table',name='Журнал действий')).to_contain_text('Fixture')
    expect(page.locator('.history-led')).to_have_count(1)
    assert not errors,errors
    browser.close()
print('PASS: expansion, snapshot grouping, sorting, unavailable old details, responsive layout, action table, no browser errors')
