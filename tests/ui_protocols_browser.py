from playwright.sync_api import sync_playwright, expect

rows = [dict(id=i, name=name, host='192.0.2.10', port=port, protocol=protocol, url=url, primary_action=action) for i,name,port,protocol,url,action in [
    (1,'Web',8006,'https','https://192.0.2.10:8006','auto'),
    (2,'SSH',2222,'ssh','ssh://192.0.2.10:2222','auto'),
    (3,'Manual',9000,'tcp','https://192.0.2.10:9000','open'),
    (4,'Copy',8080,'http','http://192.0.2.10:8080','copy'),
]]
with sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page(viewport={'width':1074,'height':884})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    payload={'/auth/setup':{'setup_required':False},'/auth/me':{'username':'Test'},'/settings':{'home_show_discovered_apps':True},'/services':rows,'/hosts':[], '/service-groups':[], '/scans':[], '/discovery/status':{}}
    page.route('**/api/**',lambda r:r.fulfill(json=payload.get(r.request.url.split('/api')[-1],{})))
    page.goto('http://127.0.0.1:18790/ui/')
    expect(page.locator('.app-card')).to_have_count(4)
    expect(page.get_by_role('link',name='Открыть')).to_have_count(2)
    expect(page.get_by_role('button',name='Копировать адрес')).to_have_count(2)
    expect(page.get_by_role('button',name='Авто по IP',exact=True)).to_be_visible()
    expect(page.get_by_role('button',name='Мои группы',exact=True)).to_be_visible()
    page.locator('.library-filters summary').click()
    expect(page.locator('.library-filters select')).to_have_count(2)
    page.get_by_label('Протокол',exact=True).select_option('ssh')
    expect(page.locator('.app-card')).to_have_count(1)
    expect(page.locator('.app-card h3')).to_have_text('SSH')
    page.get_by_role('button',name='Сбросить',exact=True).click()
    expect(page.locator('.app-card')).to_have_count(4)
    page.get_by_role('button',name='Добавить',exact=True).click()
    editor=page.get_by_role('dialog',name='Новое приложение')
    expect(editor.get_by_label('Категория',exact=True)).to_have_count(0)
    expect(editor.get_by_label('Назначение (ручная настройка)',exact=True)).to_have_count(0)
    assert not errors,errors
    browser.close()
print('PASS: protocol filter, HTTP/SSH automatic actions, manual overrides, only IP/manual groups, no purpose fields')
