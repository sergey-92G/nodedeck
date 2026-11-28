"""Availability acceptance with mocked API; no infrastructure probes."""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

now = datetime.now(timezone.utc)
rows = [dict(id=i, name=name, host="192.0.2.10", port=8000+i, protocol="http", url=f"http://192.0.2.10:{8000+i}", availability={"status":state,"reason":reason,"checked_at":now.isoformat(),"expires_at":(now+timedelta(minutes=3)).isoformat()}) for i,name,state,reason in [(1,"Grafana","online","Сервис доступен"),(2,"Gitea","warning","HTTP 503"),(3,"Files","offline","Нет ответа от сервиса"),(4,"New app","unknown","Ещё не проверен")]]
groups = [{"id":1,"name":"Сервер","service_ids":[1,4]}, {"id":2,"parent_id":1,"name":"Разработка","service_ids":[2,3]}]
requests=[]
with sync_playwright() as p:
 browser=p.chromium.launch()
 page=browser.new_page(viewport={"width":1366,"height":1000})
 errors=[]
 page.on("pageerror",lambda e:errors.append(str(e)))
 def api(route):
  path=route.request.url.split("/api")[-1]
  if path=="/services/health-check":
   requests.append(route.request.post_data_json)
   route.fulfill(status=202,json={"started":True});return
  data={"/auth/setup":{"setup_required":False},"/auth/me":{"username":"test"},"/settings":{"title":"NodeDeck","theme":"light","home_show_discovered_apps":True},"/services":rows,"/service-groups":groups,"/hosts":[],"/scans":[],"/discovery/status":{}}
  route.fulfill(json=data.get(path,{}))
 page.route("**/api/**",api)
 page.goto(os.environ.get("NETDASH_UI_TEST_URL","http://127.0.0.1:18789/ui/"))
 expect(page.locator(".app-card")).to_have_count(4)
 for state in ("online","warning","offline","unknown"):
  expect(page.locator(f".app-card .availability-led.{state}")).to_have_count(1)
 page.get_by_label("Gitea: Есть проблемы",exact=True).click()
 expect(page.locator(".availability[open] .availability-popover")).to_contain_text("HTTP 503")
 page.get_by_label("Gitea: Есть проблемы",exact=True).click()
 page.get_by_label("Действия Grafana 192.0.2.10:8001",exact=True).click()
 page.get_by_role("button",name="Проверить доступность",exact=True).click()
 expect(page.get_by_text("Проверка запущена",exact=True)).to_be_visible()
 assert requests[-1]=={"service_ids":[1]}
 page.get_by_role("button",name="Мои группы",exact=True).click()
 expect(page.locator('[data-group="manual:1"] > header .availability-led.warning')).to_have_count(1)
 expect(page.locator('[data-group="manual:2"] > header .availability-led.warning')).to_have_count(1)
 page.get_by_label("Поиск приложений",exact=True).fill("Grafana")
 expect(page.locator(".app-card")).to_have_count(1)
 expect(page.locator('[data-group="manual:1"] > header .availability-led.warning')).to_have_count(1)
 page.get_by_label("Проверить доступность группы Сервер",exact=True).click()
 page.wait_for_timeout(200)
 assert set(requests[-1]["service_ids"])=={1,2,3,4}
 page.get_by_label("Поиск приложений",exact=True).fill("")
 rows[1]["availability"]={"status":"online","reason":"Сервис доступен","checked_at":now.isoformat(),"expires_at":(now+timedelta(minutes=3)).isoformat(),"checking":True}
 expect(page.locator(".app-card .availability-led.online")).to_have_count(2,timeout=7000)
 expect(page.locator(".app-card .availability-led.checking")).to_have_count(1)
 for width in (1366,390,320):
  page.set_viewport_size({"width":width,"height":1000})
  page.wait_for_timeout(250)
  assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
  page.screenshot(path=str(Path("data").resolve()/f"availability-{width}.png"),full_page=True)
 # Both representations use the same card contract, including long names and addresses.
 rows[0]["name"]="Очень длинное название приложения на домашнем сервере"
 rows[0]["host"]="long-server-name.internal.example.test"
 expect(page.get_by_role("heading",name=rows[0]["name"],exact=True)).to_be_visible(timeout=7000)
 for mode in ("Список","Карточки"):
  page.get_by_role("button",name=mode,exact=True).click()
  for width in (1366,1024,768,390,320):
   page.set_viewport_size({"width":width,"height":1000})
   page.wait_for_timeout(200)
   assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),(mode,width)
   heights=page.locator(".service-tile").evaluate_all("cards=>cards.map(c=>Math.round(c.getBoundingClientRect().height))")
   assert max(heights)-min(heights)<=1,(mode,width,heights)
   expect(page.locator(".service-tile .service-open:visible")).to_have_count(4)
   page.screenshot(path=str(Path("data").resolve()/f"service-cards-{mode}-{width}.png"),full_page=True)
 page.evaluate("document.documentElement.dataset.theme='dark'")
 page.screenshot(path=str(Path("data").resolve()/"service-cards-dark.png"),full_page=True)
 page.emulate_media(reduced_motion="reduce")
 assert page.locator(".app-card .availability-led.checking").evaluate("e=>getComputedStyle(e).animationName")=="none"
 assert not errors,errors
 browser.close()
 print("Availability browser acceptance passed (1366, 390, 320)")
