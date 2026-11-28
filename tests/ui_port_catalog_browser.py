from playwright.sync_api import sync_playwright, expect

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={'width': 1074, 'height': 884})
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    defaults = {'safe': {'name': 'Безопасный список', 'ports': [22, 80, 443]}}
    config = {'title': 'NodeDeck', 'runtime_options': {'scan_port_profile': 'safe', 'scan_port_catalog': {}}}
    saved = []

    def route(r):
        path = r.request.url.split('/api')[-1]
        if path == '/settings' and r.request.method == 'PATCH':
            saved.append(r.request.post_data_json)
            config.update(saved[-1])
        payload = {'/auth/setup': {'setup_required': False}, '/auth/me': {'username': 'Test'},
                   '/settings': config, '/settings/schema': {'settings': {'properties': {}}, 'runtime': {'properties': {}}},
                   '/scan/port-catalog': {'defaults': defaults}, '/services': [], '/hosts': [],
                   '/service-groups': [], '/service-groups/layout/order': {}, '/scans': [], '/discovery/status': {}}
        r.fulfill(json=payload.get(path, {}))

    page.route('**/api/**', route)
    page.goto('http://127.0.0.1:18791/ui/')
    page.locator('.sidebar').get_by_role('button', name='Настройки').click()
    page.get_by_role('button', name='Сканирование', exact=True).click()
    page.get_by_role('button', name='Редактировать справочник').click()
    dialog = page.get_by_role('dialog')
    dialog.get_by_label('TCP-порты и диапазоны').fill('90-80')
    dialog.get_by_role('button', name='Применить').click()
    expect(dialog.get_by_role('alert')).to_be_visible()
    dialog.get_by_label('TCP-порты и диапазоны').fill('443,8000-8002,443')
    dialog.get_by_role('button', name='Применить').click()
    expect(dialog).to_have_count(0)
    assert not saved
    page.get_by_role('button', name='Сохранить', exact=True).click()
    expect(page.get_by_role('button', name='Сохранить', exact=True)).to_be_disabled()
    assert saved[-1]['runtime_options']['scan_port_catalog']['safe']['ports'] == [443, 8000, 8001, 8002]
    page.get_by_role('button', name='Создать справочник').click()
    dialog.get_by_label('Название', exact=True).fill('Мои порты')
    dialog.get_by_label('TCP-порты и диапазоны').fill('22,8443')
    for width in (1074, 390):
        page.set_viewport_size({'width': width, 'height': 884})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    dialog.get_by_role('button', name='Применить').click()
    page.get_by_role('button', name='Сохранить', exact=True).click()
    expect(page.get_by_role('button', name='Сохранить', exact=True)).to_be_disabled()
    key = config['runtime_options']['scan_port_profile']
    assert config['runtime_options']['scan_port_catalog'][key]['ports'] == [22, 8443]
    page.get_by_role('button', name='Редактировать справочник').click()
    dialog.get_by_label('Название', exact=True).fill('Отменено')
    dialog.get_by_role('button', name='Отмена', exact=True).click()
    expect(page.get_by_role('button', name='Сохранить', exact=True)).to_be_disabled()
    assert not errors, errors
    browser.close()
print('PASS: edit, ranges, validation, explicit save, custom profile, cancel, responsive layout')
