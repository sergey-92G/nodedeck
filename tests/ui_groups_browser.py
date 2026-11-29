"""Browser acceptance with mocked API; run against local Vite, never the LAN scanner."""
import os
from playwright.sync_api import sync_playwright,expect
from pathlib import Path
hosts=[]
orders={}
fail_move=False
fail_create=False
moves=[]
scan_requests=[]
groups=[{'id':1,'name':'Мой сервер','service_ids':[1,2]}]
rows=[dict(id=i,name=name,host=host,port=port,protocol='http',url=f'http://{host}:{port}') for i,name,host,port in [(1,'Grafana','192.168.1.70',3000),(2,'Gitea','192.168.1.70',3001),(3,'Proxmox','192.168.1.10',8006)]]
with sync_playwright() as p:
 b=p.chromium.launch();page=b.new_page(viewport={'width':1366,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 def api(r):
  path=r.request.url.split('/api')[-1]
  data={'/auth/setup':{'setup_required':False},'/auth/me':{'username':'Test'},'/settings':{'title':'NodeDeck','theme':'light','accent_color':'#7855d8','services_columns':'comfortable','home_show_discovered_apps':True,'show_service_urls':False,'show_ports':False},'/services':rows,'/scans':[],'/service-groups':groups,'/discovery/status':{}}
  if path=='/service-groups/layout/order':
   if r.request.method=='PUT':
    item=r.request.post_data_json;orders[item['scope']]=item['service_ids'];r.fulfill(json=item['service_ids'])
   else:r.fulfill(json=orders)
   return
  if path=='/scan' and r.request.method=='POST':
   scan_requests.append(r.request.post_data_json);r.fulfill(json={'id':9,'status':'pending'});return
  if path.startswith('/service-groups/members/'):
   if fail_move:
    r.fulfill(status=500,json={'detail':'Test save failed'});return
   sid=int(path.rsplit('/',1)[1]);gid=r.request.post_data_json['group_id'];moves.append((sid,gid))
   for g in groups:
    g['service_ids']=[i for i in g['service_ids'] if i!=sid]
    if g['id']==gid:g['service_ids'].append(sid)
   r.fulfill(json={'service_id':sid,'group_id':gid});return
  if path.startswith('/service-groups') and r.request.method!='GET':
   if r.request.method=='DELETE':
    removed=next(g for g in groups if g['id']==int(path.rsplit('/',1)[1]))
    if removed.get('parent_id'):
     next(g for g in groups if g['id']==removed['parent_id'])['service_ids'].extend(removed['service_ids'])
    groups[:]=[g for g in groups if g['id']!=removed['id'] and g.get('parent_id')!=removed['id']]
    r.fulfill(json={'ok':True});return
   if fail_create:
    r.fulfill(status=409,json={'detail':'Группа с таким названием уже существует'});return
   item=r.request.post_data_json
   if r.request.method=='PUT':item['parent_id']=next(g for g in groups if g['id']==int(path.rsplit('/',1)[1])).get('parent_id')
   gid=int(path.rsplit('/',1)[1]) if r.request.method=='PUT' else max([g['id'] for g in groups]+[0])+1
   for g in groups:g['service_ids']=[sid for sid in g['service_ids'] if sid not in item['service_ids']]
   groups[:]=[g for g in groups if g['id']!=gid]
   groups.append(dict(item,id=gid));r.fulfill(json=groups[-1]);return
  if path=='/hosts':
   if r.request.method=='PUT':
    hosts[:]=[r.request.post_data_json]
   r.fulfill(json=hosts);return
  r.fulfill(json=data.get(path,{}))
 page.route('**/api/**',api);page.goto(os.environ.get('NETDASH_UI_TEST_URL','http://127.0.0.1:18789/ui/'))
 expect(page.locator('.server-group')).to_have_count(2)
 expect(page.get_by_label('Группировка',exact=True)).to_have_count(0)
 assert page.locator('.server-group-header').first.inner_text().startswith('192.168.1.10')
 expect(page.locator('.app-card')).to_have_count(3)
 expect(page.locator('.endpoint').filter(has_text='192.168.1.70:3001')).to_have_count(1)
 rows.append(dict(rows[0],id=4,name='Files',port=8080,url='http://192.168.1.70:8080'))
 expect(page.locator('.app-card')).to_have_count(4,timeout=7000)
 expect(page.locator('.server-group-header').filter(has_text='192.168.1.70').locator('.count-badge')).to_have_text('3')
 page.locator('.host-group-toggle').filter(has_text='192.168.1.70').click()
 expect(page.locator('.app-card')).to_have_count(1)
 page.reload();expect(page.locator('.app-card')).to_have_count(1)
 page.get_by_label('Название группы 192.168.1.70',exact=True).click()
 page.get_by_label('Название',exact=True).fill('Сервер лаборатории')
 page.get_by_role('button',name='Сохранить',exact=True).click()
 expect(page.locator('.host-group-toggle').filter(has_text='Сервер лаборатории')).to_have_count(1)
 page.locator('.host-group-toggle').filter(has_text='Сервер лаборатории').click()
 expect(page.locator('.app-card')).to_have_count(4)
 page.get_by_label('Поиск приложений',exact=True).fill('Сервер лаборатории')
 expect(page.locator('.app-card')).to_have_count(3)
 page.get_by_label('Поиск приложений',exact=True).fill('')
 page.reload();expect(page.locator('.host-group-toggle').filter(has_text='Сервер лаборатории')).to_have_count(1)
 for w in [1366,390]:
  page.set_viewport_size({'width':w,'height':1000});page.wait_for_timeout(500);page.screenshot(path=str(Path('data').resolve()/f'host-names-{w}.png'),full_page=True)
  assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')

 page.set_viewport_size({'width':1366,'height':1600})
 page.get_by_role('button',name='Мои группы',exact=True).click()
 expect(page.locator('[data-group="manual:1"] .app-card')).to_have_count(2)
 expect(page.locator('[data-group="manual:none"] .app-card')).to_have_count(2)
 page.get_by_role('button',name='Управление группами',exact=True).click()
 page.get_by_label('Название группы',exact=True).fill('Разработка')
 expect(page.locator('.manual-group-item')).to_have_count(4)
 page.get_by_role('button',name='Сохранить',exact=True).click()
 expect(page.locator('[data-group="manual:2"]')).to_be_visible()
 def drag(name,target):
  page.wait_for_timeout(350)
  handle=page.get_by_label('Перетащить '+name,exact=True);handle.scroll_into_view_if_needed();a=handle.bounding_box()
  dest=page.locator('[data-group="'+target+'"] > .server-group-header');dest.scroll_into_view_if_needed();z=dest.bounding_box();a=handle.bounding_box()
  page.mouse.move(a['x']+a['width']/2,a['y']+a['height']/2);page.mouse.down();page.mouse.move(a['x']+20,a['y']+10,steps=4);page.mouse.move(z['x']+z['width']/2,z['y']+z['height']/2,steps=15);page.mouse.up()
 drag('Proxmox','manual:1')
 expect(page.locator('[data-group="manual:1"] .app-card')).to_have_count(3)
 assert moves[-1]==(3,1)
 page.locator('[data-group="manual:2"] .host-group-toggle').click()
 drag('Grafana','manual:2')
 expect(page.locator('[data-group="manual:1"] .app-card')).to_have_count(2)
 assert moves[-1]==(1,2)
 page.locator('[data-group="manual:2"] .host-group-toggle').click()
 expect(page.locator('[data-group="manual:2"] .app-card')).to_have_count(1)
 fail_move=True
 drag('Gitea','manual:2')
 expect(page.get_by_role('alert')).to_contain_text('Test save failed')
 expect(page.locator('[data-group="manual:1"] .app-card')).to_have_count(2)
 fail_move=False
 drag('Grafana','manual:none')
 expect(page.locator('[data-group="manual:none"] .app-card')).to_have_count(2)
 page.get_by_label('Перетащить Gitea',exact=True).focus()
 page.keyboard.press('Space');page.wait_for_timeout(200);page.keyboard.press('ArrowDown');page.wait_for_timeout(200);page.keyboard.press('ArrowDown');page.wait_for_timeout(300);page.keyboard.press('Space');page.wait_for_timeout(300)
 expect(page.locator('[data-group="manual:2"] .app-card')).to_have_count(1)
 assert moves[-1]==(2,2)
 page.get_by_label('Перетащить Gitea',exact=True).focus()
 page.keyboard.press('Space');page.keyboard.press('ArrowDown');page.keyboard.press('Escape')
 expect(page.locator('[data-group="manual:2"] .app-card')).to_have_count(1)
 drag('Gitea','manual:1')
 expect(page.locator('[data-group="manual:1"] .app-card')).to_have_count(2)
 page.reload()
 expect(page.get_by_role('button',name='Мои группы',exact=True)).to_have_attribute('aria-pressed','true')
 page.get_by_role('button',name='Авто по IP',exact=True).click()
 expect(page.locator('.server-group')).to_have_count(2)
 expect(page.locator('[data-group="ip:192.168.1.70"] .app-card')).to_have_count(3)
 expect(page.locator('.drag-handle')).to_have_count(4)
 page.get_by_role('button',name='Мои группы',exact=True).click()
 page.get_by_label('Изменить группу Мой сервер',exact=True).click()
 page.get_by_role('button',name='Удалить группу',exact=True).click()
 page.get_by_role('alertdialog').get_by_role('button',name='Удалить',exact=True).click()
 expect(page.locator('[data-group="manual:none"] .app-card')).to_have_count(4)
 for w in [1366,390]:
  page.set_viewport_size({'width':w,'height':1000});page.wait_for_timeout(300)
  assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
  page.screenshot(path=str(Path('data').resolve()/f'two-views-{w}.png'),full_page=True)
 page.locator('[data-group="manual:none"] .host-group-toggle').click()
 page.get_by_label('Создать группу из выбранных',exact=True).click()
 expect(page.locator('[data-group="manual:none"] .app-card')).to_have_count(4)
 expect(page.get_by_role('button',name='Создать группу',exact=True)).to_be_disabled()
 expect(page.locator('.drag-handle:enabled')).to_have_count(0)
 page.get_by_role('checkbox',name='Выбрать Grafana 192.168.1.70:3000',exact=True).check()
 expect(page.locator('.selection-toolbar')).to_contain_text('Выбрано: 1')
 page.locator('[data-group="manual:none"] .card-footer').filter(has_text='192.168.1.70:3000').click()
 expect(page.locator('.selection-toolbar')).to_contain_text('Выбрано: 0')
 page.get_by_label('Поиск приложений',exact=True).fill('Files')
 page.get_by_role('button',name='Выбрать все',exact=True).click()
 expect(page.locator('.selection-toolbar')).to_contain_text('Выбрано: 1')
 page.get_by_label('Поиск приложений',exact=True).fill('')
 expect(page.locator('.selection-toolbar')).to_contain_text('Выбрано: 1')
 page.get_by_role('button',name='Создать группу',exact=True).click()
 page.get_by_label('Название группы',exact=True).fill('Быстрая группа')
 fail_create=True
 page.get_by_role('button',name='Создать',exact=True).click()
 expect(page.get_by_role('alert')).to_contain_text('уже существует')
 expect(page.get_by_label('Название группы',exact=True)).to_have_value('Быстрая группа')
 fail_create=False
 page.get_by_role('button',name='Создать',exact=True).click()
 expect(page.locator('dialog')).to_have_count(0)
 expect(page.locator('.server-group').filter(has=page.locator('strong',has_text='Быстрая группа')).locator('.app-card')).to_have_count(1)
 expect(page.locator('.selection-toolbar')).to_have_count(0)
 expect(page.locator('[data-group="manual:none"] .app-card')).to_have_count(3)
 page.get_by_label('Создать группу из выбранных',exact=True).click()
 page.get_by_role('button',name='Выбрать все',exact=True).click()
 for w in [1366,390,320]:
  page.set_viewport_size({'width':w,'height':1000});page.wait_for_timeout(300)
  assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
  page.screenshot(path=str(Path('data').resolve()/f'quick-group-{w}.png'),full_page=True)
 page.get_by_role('button',name='Отмена',exact=True).click()
 expect(page.locator('.card-select')).to_have_count(0)
 page.set_viewport_size({'width':1366,'height':1800})
 parent=next(g['id'] for g in groups if g['name']=='Быстрая группа')
 page.get_by_label('Создать подгруппу в Быстрая группа',exact=True).click()
 page.get_by_role('checkbox',name='Выбрать Files 192.168.1.70:8080',exact=True).check()
 page.get_by_role('button',name='Создать подгруппу',exact=True).click()
 page.get_by_label('Название группы',exact=True).fill('Proxmox')
 page.get_by_role('button',name='Создать',exact=True).click()
 expect(page.locator('dialog')).to_have_count(0)
 child=next(g['id'] for g in groups if g['name']=='Proxmox')
 nested=page.locator(f'[data-group="manual:{parent}"] [data-group="manual:{child}"]')
 expect(nested.locator('.app-card')).to_have_count(1)
 expect(page.get_by_label('Создать подгруппу в Proxmox',exact=True)).to_be_visible()
 drag('Grafana',f'manual:{child}')
 expect(nested.locator('.app-card')).to_have_count(2)
 assert moves[-1]==(1,child)
 drag('Files',f'manual:{parent}')
 expect(nested.locator('.app-card')).to_have_count(1)
 assert moves[-1]==(4,parent)
 page.get_by_label('Перетащить Grafana',exact=True).focus()
 page.keyboard.press('Space');page.wait_for_timeout(200);page.keyboard.press('ArrowUp');page.wait_for_timeout(200);page.keyboard.press('ArrowUp');page.wait_for_timeout(200);page.keyboard.press('Space')
 expect(nested.locator('.app-card')).to_have_count(0)
 assert moves[-1]==(1,parent)
 drag('Grafana',f'manual:{child}')
 expect(nested.locator('.app-card')).to_have_count(1)
 nested.locator('.host-group-toggle').click()
 drag('Files',f'manual:{child}')
 expect(nested.locator('.count-badge')).to_have_text('2')
 assert moves[-1]==(4,child)
 nested.locator('.host-group-toggle').click()
 expect(nested.locator('.app-card')).to_have_count(2)
 for w in [1366,390,320]:
  page.set_viewport_size({'width':w,'height':1000});page.wait_for_timeout(300)
  assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
  page.screenshot(path=str(Path('data').resolve()/f'subgroups-{w}.png'),full_page=True)
 page.get_by_label('Изменить группу Proxmox',exact=True).click()
 page.get_by_role('button',name='Удалить группу',exact=True).click()
 expect(page.get_by_role('alertdialog')).to_contain_text('Карточки вернутся')
 page.get_by_role('alertdialog').get_by_role('button',name='Удалить',exact=True).click()
 expect(nested).to_have_count(0)
 expect(page.locator(f'[data-group="manual:{parent}"] .app-card')).to_have_count(2)
 assert not errors,errors
 print('PASS: subgroup selection, nested and collapsed drag targets, keyboard parent transfer, subgroup deletion, IP rename/collapse/search, manual CRUD, cross-IP drag, empty and collapsed targets, failed save, ungrouping, mode persistence, deletion preserves cards, desktop/mobile')
 b.close()
