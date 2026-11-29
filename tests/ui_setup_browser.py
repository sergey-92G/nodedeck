"""First-run UI acceptance with mocked API, without network discovery."""
import os
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page()
    requests = []
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def api(route):
        if route.request.method == "POST":
            requests.append(route.request.post_data_json)
            route.fulfill(status=422, json={"detail": "Укажите IPv4-подсеть"})
        elif route.request.url.endswith("/auth/setup"):
            route.fulfill(json={"setup_required": True, "detected_cidrs": ["192.168.50.0/24"]})
        else:
            route.fulfill(status=401, json={"detail": "Требуется вход"})

    page.route("**/api/**", api)
    page.goto(os.environ.get("NETDASH_UI_TEST_URL", "http://127.0.0.1:18789/ui/"))
    expect(page).to_have_title("NodeDeck · Ваше цифровое пространство")
    expect(page.get_by_text("NODEDECK · ПЕРВЫЙ ЗАПУСК")).to_be_visible()
    expect(page.locator('input[name="scan_cidr"]')).to_be_visible()
    expect(page.locator("#setup-networks option")).to_have_attribute("value", "192.168.50.0/24")
    page.locator('[name="username"]').fill("owner")
    page.locator('[name="password"]').fill("test-password-42")
    page.locator('[name="password_confirm"]').fill("test-password-42")
    page.get_by_role("button", name="Создать пользователя").click()
    assert not requests
    page.locator('[name="scan_cidr"]').fill("192.168.50.0/24")
    page.get_by_role("button", name="Создать пользователя").click()
    expect(page.get_by_role("alert")).to_contain_text("Укажите IPv4-подсеть")
    assert requests[-1]["scan_cidr"] == "192.168.50.0/24"
    for width in (1366, 390, 320):
        page.set_viewport_size({"width": width, "height": 800})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors
    browser.close()
print("Setup UI acceptance passed")
