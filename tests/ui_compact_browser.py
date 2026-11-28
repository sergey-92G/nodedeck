from playwright.sync_api import sync_playwright, expect
rows=[dict(id=1,name='Proxmox',host='192.0.2.10',port=8006,url='https://192.0.2.10:8006',protocol='https')]
saved=[]
device_status='online'
scan_jobs=[]
manual_groups=[]
with sync_playwright() as p:
 b=p.chromium.launch();page=b.new_page(viewport={'width':894,'height':884});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 def route(r):
  path=r.request.url.split('/api')[-1]
  if r.request.method=='POST':saved.append((path,r.request.post_data_json));r.fulfill(json={'id':1});return
  data={'/auth/setup':{'setup_required':False},'/auth/me':{'username':'sergey'},'/settings':{'title':'NodeDeck','theme':'light','accent_color':'#22c55e','show_stats':True,'show_vault':True,'home_show_discovered_apps':True},'/services':rows,'/hosts':[],'/service-groups':manual_groups,'/scans':scan_jobs,'/discovery/status':{},'/keys':[],'/devices/actions':[dict(id=i,device_name='Proxmox',action=action,status=status,created_at='2026-11-13T01:00:00Z',message='Результат команды') for i,(action,status) in enumerate([('wake','completed'),('shutdown','failed'),('check','timeout'),('check','pending'),('wake','interrupted')])],'/devices':[dict(id=1,name='Proxmox',host='192.0.2.10',mac_address='AA:BB:CC:DD:EE:FF',check_ports=[8006,22],status=device_status,action_message='Устройство отвечает',last_checked=None)]}
  r.fulfill(json=data.get(path,{}))
 page.route('**/api/**',route);page.goto('http://127.0.0.1:18789/ui/')
 expect(page.locator('.app-card')).to_have_count(1)
 for selector in ('.workspace','.profile','.page-heading'):expect(page.locator(selector)).to_have_count(0)
 expect(page.locator('.breadcrumb button.breadcrumb-link')).to_have_count(2)
 page.locator('.library-filters summary').click();page.get_by_label('Протокол',exact=True).select_option('https');expect(page.locator('.app-card')).to_have_count(1)
 page.get_by_role('button',name='Сбросить',exact=True).click();page.locator('.library-filters summary').click()
 rows[0]['primary_action']='copy'
 expect(page.locator('.service-open').get_by_role('button',name='Копировать адрес')).to_be_visible(timeout=7000)
 rows[0]['primary_action']='open'
 expect(page.locator('.service-open').get_by_role('link',name='Открыть')).to_have_attribute('href',rows[0]['url'],timeout=7000)
 expect(page.locator('.network-summary')).to_be_visible()
 assert page.locator('.network-summary').bounding_box()['height']<110
 heading=page.locator('.library>.section-heading').bounding_box();actions=page.locator('.library-actions').bounding_box()
 assert abs(heading['x']+heading['width']-actions['x']-actions['width'])<3
 page.screenshot(path='data/review-apps.png',full_page=True)
 page.get_by_role('button',name='Добавить',exact=True).click();expect(page.get_by_role('dialog')).to_be_visible();page.screenshot(path='data/review-service.png');page.get_by_label('Закрыть',exact=True).click()
 page.locator('nav').get_by_role('button',name='Устройства',exact=True).click();expect(page.locator('.device-card')).to_have_count(1)
 assert page.locator('.device-card').bounding_box()['height']<300
 expect(page.get_by_label('Настройки Proxmox',exact=True).first).to_be_visible()
 expect(page.locator('.history-led')).to_have_count(5)
 rows.append(dict(rows[0],id=2,name='Other host',host='192.0.2.100'))
 manual_groups.extend([dict(id=1,name='Parent',service_ids=[],parent_id=None),dict(id=2,name='Child',service_ids=[1],parent_id=1),dict(id=3,name='Other',service_ids=[2],parent_id=None),dict(id=4,name='Empty',service_ids=[],parent_id=None)])
 page.wait_for_timeout(2500)
 page.locator('.device-services').click()
 expect(page.locator('.app-card')).to_have_count(1)
 expect(page.locator('.device-filter')).to_contain_text('192.0.2.10')
 page.get_by_role('button',name='Мои группы',exact=True).click()
 expect(page.locator('.server-group')).to_have_count(2)
 expect(page.locator('[data-group="manual:1"]')).to_be_visible()
 expect(page.locator('[data-group="manual:2"]')).to_be_visible()
 expect(page.locator('[data-group="manual:none"]')).to_have_count(0)
 page.get_by_label('Снять фильтр устройства',exact=True).click()
 expect(page.locator('.server-group')).to_have_count(5)
 page.get_by_label('Поиск приложений').fill('missing fixture')
 expect(page.locator('.server-group')).to_have_count(0)
 page.get_by_label('Очистить поиск',exact=True).click()
 page.get_by_role('button',name='Авто по IP',exact=True).click()
 page.locator('nav').get_by_role('button',name='Устройства',exact=True).click()
 expect(page.locator('.device-buttons button')).to_have_count(2)
 expect(page.get_by_role('button',name='Выключить',exact=True)).to_be_visible()
 device_status='unreachable'
 expect(page.get_by_role('button',name='Включить',exact=True)).to_be_visible(timeout=7000)
 device_status='waking'
 expect(page.get_by_role('button',name='Пробуждение…',exact=True)).to_be_disabled(timeout=7000)
 device_status='online'
 expect(page.get_by_role('button',name='Выключить',exact=True)).to_be_enabled(timeout=7000)
 for width in (1543,894,390,320):
  page.set_viewport_size({'width':width,'height':884});page.wait_for_timeout(100)
  assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
 page.set_viewport_size({'width':1543,'height':884})
 page.locator('.device-settings summary').click();expect(page.get_by_role('button',name='Настроить выключение')).to_be_visible();page.locator('.device-settings summary').click();page.screenshot(path='data/review-devices.png')
 page.locator('nav').get_by_role('button',name='Хранилище',exact=True).click();page.get_by_role('button',name='Добавить',exact=True).click();page.get_by_label('Приложение',exact=True).select_option('1');expect(page.get_by_label('Сервис',exact=True)).to_have_value('Proxmox');expect(page.get_by_label('Ссылка',exact=True)).to_have_value(rows[0]['url']);page.get_by_label('Секрет',exact=True).fill('fixture-only');page.screenshot(path='data/review-key.png');page.get_by_role('button',name='Сохранить',exact=True).click();expect(page.get_by_role('dialog')).to_have_count(0);assert saved[-1][1]['service']=='Proxmox';assert 'selectedApp' not in saved[-1][1]
 page.locator('.breadcrumb-link').first.click()
 for width in (1366,894,390,320):
  page.set_viewport_size({'width':width,'height':884});page.wait_for_timeout(150);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
 page.set_viewport_size({'width':1074,'height':884})
 page.locator('nav').get_by_role('button',name='Обзор сети',exact=True).click()
 scan_jobs.append(dict(id=1,status='cancelled',finished_at='2020-01-01T00:00:00',created_at='2020-01-01T00:00:00',cidr='192.0.2.0/24',found_count=1,error_message='Остановлено'))
 expect(page.locator('.scan-history .history-row')).to_have_count(1,timeout=7000)
 expect(page.locator('.scan-progress')).to_contain_text('Готовы исследовать сеть')
 expect(page.locator('.hosts-grid')).to_have_count(0)
 expect(page.locator('.network-panel>.error-banner')).to_have_count(0)
 page.locator('.breadcrumb-link').first.click()
 for control in page.locator('.group-tools button').all():
  assert control.get_attribute('title')
 assert not errors,errors
 b.close()
print('All nine review checks passed; mock API only')
