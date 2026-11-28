from playwright.sync_api import sync_playwright, expect

with sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page(viewport={'width':1074,'height':884})
    errors=[]; requests=[]; jobs=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    config={'title':'NodeDeck','theme':'light','scan_cidr_default':'192.0.2.0/28','runtime_options':{'scan_port_profile':'safe'}}
    profiles={'safe':{'name':'Безопасный список','ports':[22,80]},'custom_test':{'name':'Мои порты','ports':[8443]}}
    def route(r):
        path=r.request.url.split('/api')[-1]
        if r.request.method=='POST':
            requests.append((path,r.request.post_data_json))
            if path=='/scan': jobs.append({'id':1,'cidr':requests[-1][1]['cidr'],'status':'running','found_count':0,'activity':[{'hosts':['192.0.2.10'],'ports':[8000,8001,8002],'kind':'ports'}]})
            if path.endswith('/cancel'): jobs.clear()
        if path=='/settings' and r.request.method=='PATCH':
            config['runtime_options'].update(r.request.post_data_json['runtime_options'])
            profiles.update(config['runtime_options']['scan_port_catalog'])
        data={'/auth/setup':{'setup_required':False},'/auth/me':{'username':'Test'},'/settings':config,'/scan/port-catalog':{'profiles':profiles},'/services':[],'/hosts':[],'/service-groups':[],'/service-groups/layout/order':{},'/scans':jobs,'/discovery/status':{}}
        r.fulfill(json=data.get(path,{}))
    page.route('**/api/**',route)
    page.goto('http://127.0.0.1:18791/ui/')
    page.locator('.sidebar').get_by_role('button',name='Обзор сети').click()
    targets=page.get_by_label('IP-адреса и диапазоны')
    catalog=page.get_by_label('Справочник TCP-портов')
    expect(targets).to_have_value('192.0.2.0/28')
    expect(catalog).to_have_value('safe')
    targets.fill('192.0.2.10-192.0.2.30,192.0.2.40')
    catalog.select_option('custom_test')
    page.get_by_role('button',name='Запустить',exact=True).click()
    expect(targets).to_be_disabled()
    expect(catalog).to_be_disabled()
    expect(page.get_by_label('Текущая проверка')).to_contain_text('TCP 8000–8002')
    page.screenshot(path='D:/data/it-workspace/.tmp/netdash-scan-current.png')
    assert requests[0]==('/scan',{'cidr':'192.0.2.10-192.0.2.30,192.0.2.40','port_profile':'custom_test','full_scan':False})
    page.get_by_role('button',name='Остановить',exact=True).click()
    expect(targets).to_be_enabled()
    expect(catalog).to_have_value('custom_test')
    page.get_by_role('button',name='Редактировать справочник',exact=True).click()
    dialog=page.get_by_role('dialog',name='Справочник портов')
    dialog.get_by_label('TCP-порты и диапазоны').fill('8443,9000-9002')
    dialog.get_by_role('button',name='Применить',exact=True).click()
    expect(dialog).not_to_be_visible()
    assert profiles['custom_test']['ports']==[8443,9000,9001,9002]
    page.get_by_label('Вручную').check()
    page.get_by_label('TCP-порты и диапазоны').fill('22,8000-8010')
    page.get_by_role('button',name='Запустить',exact=True).click()
    expect(targets).to_be_disabled()
    assert requests[-1][1]=={'cidr':'192.0.2.10-192.0.2.30,192.0.2.40','ports':'22,8000-8010','full_scan':False}
    page.get_by_role('button',name='Остановить',exact=True).click()
    expect(targets).to_be_enabled()
    targets.fill('')
    page.get_by_role('button',name='Запустить',exact=True).click()
    assert len(requests)==4
    for width in (1074,390):
        page.set_viewport_size({'width':width,'height':884})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert not errors,errors
    browser.close()
print('PASS: defaults, custom catalog, explicit targets, per-run payload, cancellation, validation, responsive layout')
