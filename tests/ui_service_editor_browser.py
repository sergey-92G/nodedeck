from playwright.sync_api import sync_playwright, expect
saved=[]
with sync_playwright() as p:
 b=p.chromium.launch(); page=b.new_page(viewport={'width':1059,'height':892}); errors=[]
 page.on('pageerror',lambda e:errors.append(str(e)))
 def route(r):
  path=r.request.url.split('/api')[-1]
  if r.request.method in ('POST','PATCH'):
   saved.append((path,r.request.post_data_json));r.fulfill(json={'id':2});return
  data={'/auth/setup':{'setup_required':False},'/auth/me':{'username':'sergey'},'/settings':{'title':'NodeDeck','theme':'light','show_stats':True},'/services':[], '/hosts':[], '/service-groups':[], '/devices':[], '/devices/actions':[], '/scans':[dict(id=1,status='completed',cidr='192.0.2.1/32',created_at='2026-11-14T00:00:00',found_count=0,can_repeat=True),dict(id=2,status='completed',cidr='192.0.2.2/32',created_at='2026-11-13T00:00:00',found_count=0,can_repeat=False)],'/discovery/status':{}}
  r.fulfill(json=data.get(path,{}))
 page.route('**/api/**',route);page.goto('http://127.0.0.1:18789/ui/')
 page.get_by_role('button',name='Действия',exact=True).click()
 page.get_by_role('button',name='Добавить',exact=True).click()
 page.get_by_label('Название',exact=True).fill('Test server')
 page.get_by_label('URL приложения',exact=True).fill('https://192.0.2.1:8006/')
 page.get_by_label('Значок с сервера').click()
 expect(page.get_by_label('URL значка',exact=True)).to_have_value('https://192.0.2.1/favicon.ico')
 page.get_by_label('Выбрать значок').click();page.get_by_label('Поиск значка').fill('Сервер')
 page.get_by_role('button',name='Сервер',exact=True).click()
 expect(page.get_by_label('URL значка',exact=True)).to_have_value('')
 for width in (1059,390,320):
  page.set_viewport_size({'width':width,'height':892})
  assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
  assert page.get_by_role('dialog').bounding_box()['width']<=width
 page.set_viewport_size({'width':1059,'height':892});page.screenshot(path='D:/data/it-workspace/.tmp/netdash-editor.png')
 page.get_by_role('button',name='Сохранить',exact=True).click();expect(page.get_by_role('dialog')).to_have_count(0)
 assert saved[-1][1]['icon']=='server' and saved[-1][1]['icon_url']==''
 page.locator('nav').get_by_role('button',name='Обзор сети',exact=True).click()
 buttons=page.get_by_label('Повторить сканирование',exact=True)
 expect(buttons).to_have_count(2);expect(buttons.nth(1)).to_be_disabled();buttons.first.click()
 expect(page.get_by_role('dialog')).to_have_count(0)
 assert saved[-1][0]=='/scans/1/repeat',saved
 assert not errors,errors
 b.close()
print('PASS: editor, favicon, icon selection, responsive layout, repeat action; mocked API')
