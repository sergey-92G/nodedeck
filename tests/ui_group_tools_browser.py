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
        if path == '/service-groups' and r.request.method == 'POST':
            data=r.request.post_data_json
            groups.clear()
            groups.append(dict(id=2,name=data['name'],service_ids=data['service_ids']))
            r.fulfill(json=groups[0])
            return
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
    expect(page.locator('.service-group-label')).to_have_count(3)
    page.locator('.card-menu summary').first.click()
    page.get_by_role('button',name='Переместить',exact=True).first.click()
    dialog=page.get_by_role('dialog',name='Переместить приложение')
    dialog.get_by_label('Размещение',exact=True).select_option('new')
    dialog.get_by_label('Название группы',exact=True).fill('New group')
    dialog.get_by_role('button',name='Создать и переместить').click()
    expect(page.locator('.service-group-label').first).to_have_text('New group')
    page.get_by_role('button',name='Мои группы',exact=True).click()
    expect(page.get_by_role('button',name='Создать группы по протоколам',exact=True)).to_have_count(0)
    sorting=page.get_by_label('Сортировка группы Без группы',exact=True)
    sorting.select_option('port')
    expect(page.locator('[data-group="manual:none"] .group-sort-divider')).to_have_count(2)
    sorting.select_option('protocol')
    expect(page.locator('[data-group="manual:none"] .group-sort-divider')).to_have_count(1)
    page.reload()
    expect(page.get_by_label('Сортировка группы Без группы',exact=True)).to_have_value('protocol')
    page.get_by_role('button',name='Добавить',exact=True).click()
    editor=page.get_by_role('dialog',name='Новое приложение')
    expect(editor.get_by_label('Категория',exact=True)).to_have_count(0)
    expect(editor.get_by_label('Назначение (ручная настройка)',exact=True)).to_have_count(0)
    editor.get_by_role('button',name='Закрыть',exact=True).click()
    for width in (1366,1074,390):
        page.set_viewport_size({'width':width,'height':884})
        page.wait_for_timeout(300)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        for header in page.locator('.server-group-header').all():
            bounds = header.bounding_box()
            assert bounds['height'] <= 64, bounds
            controls = header.locator('.group-tools button, .group-sort-control').all()
            centers = [control.bounding_box()['y'] + control.bounding_box()['height']/2 for control in controls]
            assert max(centers)-min(centers) <= 1, centers
            assert header.locator('.group-sort-control select').count() == 1
        page.screenshot(path=f'data/group-header-{width}.png')
    assert not errors,errors
    browser.close()
print('PASS: group labels, create and move, per-group sorting persistence and removed legacy controls, responsive layout')
