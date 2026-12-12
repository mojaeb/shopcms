"""Opt-in browser coverage: RUN_BROWSER_TESTS=1 python -m pytest tests/e2e/test_nextshop_ui.py."""
import json
import mimetypes
import os
from urllib.parse import urlsplit

import pytest
from django.conf import settings

from accounts.enums import RoleScope
from accounts.models import Role, StoreMembership
from payments.tests.test_payments import store, user, cart_with_items, checkout_destination
from tenants.models import Domain, Theme

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.skipif(
    os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in browser suite")]


@pytest.fixture
def nextshop_browser(live_server, client, store, user, cart_with_items, checkout_destination):
    from playwright.sync_api import sync_playwright

    store.theme = Theme.objects.create(name="NextShop", slug="nextshop", directory="nextshop")
    store.save(update_fields=["theme"])
    Domain.objects.create(store=store, domain="localhost")
    role = Role.objects.create(codename="customer", name="Customer", scope=RoleScope.STORE)
    StoreMembership.objects.create(store=store, user=user, role=role)
    client.force_login(user)
    checkout_destination[0].delete()
    from blog.models import BlogPost
    from cms.models import Page, Slide, Slider
    BlogPost.objects.create(store=store, title="راهنمای خرید", slug="buying-guide",
                            content="<p>راهنمای انتخاب و خرید محصولات فروشگاه.</p>", is_published=True)
    Page.objects.create(store=store, title="درباره فروشگاه", slug="about", content="<p>اطلاعات فروشگاه</p>")
    slider = Slider.objects.create(store=store, name="Home", slug="home")
    for index in range(2):
        Slide.objects.create(slider=slider, title=f"Slide {index}", sort_order=index,
                             image="/static/themes/nextshop/img/logo.png")
    origin = "http://localhost:" + str(urlsplit(live_server.url).port)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context()
        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME,
                             "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                             "url": origin}])

        def assets(route):
            path = urlsplit(route.request.url).path
            if path.startswith("/static/"):
                target = (settings.BASE_DIR / path.lstrip("/")).resolve()
                static_root = (settings.BASE_DIR / "static").resolve()
                if target.is_relative_to(static_root) and target.is_file():
                    route.fulfill(body=target.read_bytes(), content_type=mimetypes.guess_type(str(target))[0] or "application/octet-stream")
                else:
                    route.fulfill(status=404, body="")
            elif urlsplit(route.request.url).hostname == "localhost":
                route.continue_()
            else:
                route.abort()

        context.route("**/*", assets)
        yield context.new_page(), origin
        browser.close()


@pytest.mark.parametrize("width", [360, 390, 768, 1280])
def test_inline_address_and_payment_recovery(nextshop_browser, checkout_destination, width, tmp_path):
    from playwright.sync_api import expect

    page, origin = nextshop_browser
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(origin + "/checkout/")
    expect(page.locator("#checkout-submit")).to_be_disabled()
    page.locator("#checkout-add-address-btn").click()
    dialog = page.get_by_role("dialog", name="افزودن آدرس تحویل")
    expect(dialog).to_be_visible()
    fields = {"full_name": "خریدار آزمایشی", "phone": "۰۹۱۲۶۶۶۷۷۸۸", "province": "تهران",
              "city": "تهران", "postal_code": "۱۲۳۴۵۶۷۸۹۰", "address_line": "خیابان آزمایش، کوچه اول"}
    for name, value in fields.items():
        page.locator(f'#checkout-address-form [name="{name}"]').fill(value)
    # A field error must preserve every other entered value.
    page.locator('[name="postal_code"]').fill("۱۲۳")
    dialog.get_by_role("button", name="ذخیره و انتخاب آدرس").click()
    expect(page.locator('[name="postal_code"]')).to_have_attribute("aria-invalid", "true")
    expect(page.locator('[name="full_name"]')).to_have_value(fields["full_name"])
    page.locator('[name="postal_code"]').fill(fields["postal_code"])
    page.screenshot(path=str(tmp_path / f"nextshop-address-{width}.png"), full_page=True)
    dialog.get_by_role("button", name="ذخیره و انتخاب آدرس").click()
    expect(dialog).not_to_be_visible()
    assert page.url == origin + "/checkout/"
    expect(page.locator('#checkout-address input:checked')).to_have_count(1)
    expect(page.locator('#shipping-options input:checked')).to_have_count(1)
    expect(page.locator("#checkout-submit")).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if width < 960:
        sizes = page.evaluate("""() => {
            const main = document.querySelector('.ns-checkout-main').getBoundingClientRect();
            const summary = document.querySelector('.ns-checkout-summary-card').getBoundingClientRect();
            return [main.width, summary.width];
        }""")
        assert abs(sizes[0] - sizes[1]) < 2
    expect(page.locator("#remove-coupon")).not_to_be_visible()
    page.screenshot(path=str(tmp_path / f"nextshop-checkout-{width}.png"), full_page=True)
    # Hold the response until a second click is attempted, then exercise recovery.
    requests = []
    def payment(route):
        requests.append(route.request)
        route.fulfill(status=400, content_type="application/json", body=json.dumps({"detail": "درگاه موقتاً در دسترس نیست"}))
    page.route("**/api/v1/payments/create", payment)
    page.evaluate("document.querySelector('#checkout-submit').click(); document.querySelector('#checkout-submit').click()")
    expect(page.locator("#checkout-message")).to_contain_text("درگاه موقتاً")
    expect(page.locator("#checkout-submit")).to_be_enabled()
    assert len(requests) == 1


@pytest.mark.parametrize("width", [360, 1280])
def test_storefront_pages_and_navigation(nextshop_browser, width, tmp_path):
    from playwright.sync_api import expect

    page, origin = nextshop_browser
    page.set_viewport_size({"width": width, "height": 844})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    paths = ["/", "/products/", "/search/?q=Pay", "/product/pay-item/", "/cart/", "/checkout/",
             "/dashboard/", "/profile/", "/profile/edit/", "/addresses/", "/orders/", "/wishlist/",
             "/comments/", "/invoices/", "/downloads/", "/subscriptions/", "/blog/",
             "/blog/buying-guide/", "/page/about/", "/order/success/", "/orders/999/"]
    for path in paths:
        response = page.goto(origin + path)
        assert response.status == 200, path
        expect(page.locator("main")).to_be_visible()
        page.wait_for_function("window.NextShopTheme !== undefined")
        page.wait_for_load_state("networkidle")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), path
        if width == 360:
            nav = page.locator(".ns-mobile-nav")
            if path in ("/product/pay-item/", "/cart/", "/checkout/"):
                expect(nav).not_to_be_visible()
            else:
                expect(nav).to_be_visible()
        if path in ("/", "/product/pay-item/", "/page/about/", "/blog/buying-guide/", "/downloads/"):
            name = path.strip("/").replace("/", "-") or "home"
            page.screenshot(path=str(tmp_path / f"nextshop-{name}-{width}.png"), full_page=True)
    if width == 360:
        page.locator(".ns-menu-toggle").click()
        expect(page.locator(".ns-drawer-close")).to_be_focused()
        page.keyboard.press("Shift+Tab")
        assert page.locator("#ns-mobile-drawer").evaluate("el => el.contains(document.activeElement)")
        page.keyboard.press("Escape")
        expect(page.locator(".ns-menu-toggle")).to_be_focused()
        page.goto(origin + "/products/")
        page.locator(".ns-filters-toggle").click()
        expect(page.locator("#ns-product-filters")).to_be_visible()
        page.locator(".ns-filters-done").click()
        expect(page.locator("#ns-product-filters")).not_to_be_visible()
    page.screenshot(path=str(tmp_path / f"nextshop-catalog-{width}.png"), full_page=True)
    assert not errors, errors


def test_persisted_coupon_can_be_removed_after_a_failed_attempt(nextshop_browser):
    from playwright.sync_api import expect

    page, origin = nextshop_browser
    cart = page.request.get(origin + "/api/v1/cart/").json()
    cart.update(coupon={"code": "SAVE"}, discount=1000)
    page.route("**/api/v1/cart/", lambda route: route.fulfill(json=cart))
    attempts = []

    def remove_coupon(route):
        attempts.append(route.request)
        if len(attempts) == 1:
            route.fulfill(status=400, json={"detail": "دوباره تلاش کنید"})
        else:
            route.fulfill(json={**cart, "coupon": None, "discount": 0})

    page.route("**/api/v1/cart/coupon/remove", remove_coupon)
    page.goto(origin + "/checkout/")
    expect(page.locator("#remove-coupon")).to_be_visible()
    page.locator("#remove-coupon").click()
    # Wait for the failed request before checking that retry remains possible.
    page.wait_for_load_state("networkidle")
    expect(page.locator("#remove-coupon")).to_be_visible()
    page.locator("#remove-coupon").click()
    expect(page.locator("#remove-coupon")).not_to_be_visible()
    assert len(attempts) == 2


def test_carousels_load_only_when_needed_and_icons_keep_identity(nextshop_browser):
    from playwright.sync_api import expect

    page, origin = nextshop_browser
    chunks = []
    page.on("request", lambda request: chunks.append(request.url) if "/js/carousels-" in request.url else None)
    page.goto(origin + "/checkout/")
    page.wait_for_function("window.NextShopTheme !== undefined")
    page.wait_for_load_state("networkidle")
    assert not chunks
    assert page.evaluate("""() => {
        const icon = document.querySelector('.ns-menu-toggle svg');
        window.NextShopTheme.refreshIcons();
        window.lucide.createIcons();
        return icon === document.querySelector('.ns-menu-toggle svg');
    }""")
    page.goto(origin + "/")
    page.wait_for_function("document.querySelector('[data-ns-hero]')?.swiper !== undefined")
    assert len(chunks) == 1
    expect(page.locator("[data-ns-hero] img").first).to_have_attribute("fetchpriority", "high")
    expect(page.locator("[data-ns-hero] img").nth(1)).to_have_attribute("loading", "lazy")


def test_catalog_cancels_obsolete_search_and_limits_pagination(nextshop_browser):
    from playwright.sync_api import expect

    page, origin = nextshop_browser
    page.goto(origin + "/products/")
    page.wait_for_function("window.NextShopTheme !== undefined")
    requests = []
    page.route("**/api/v1/products/?*", lambda route: requests.append(route))
    field = page.locator("#filter-search")
    field.fill("old")
    with page.expect_request("**/api/v1/products/?*"):
        field.press("Enter")
    field.fill("latest")
    with page.expect_request("**/api/v1/products/?*"):
        field.press("Enter")
    # Both network requests were observed; fulfill the newer result first.
    page.wait_for_timeout(50)
    assert len(requests) == 2
    item = {"id": 1, "name": "Latest result", "slug": "latest", "base_price": "1000", "in_stock": True}
    requests[1].fulfill(json={"items": [item], "count": 200000})
    expect(page.locator("#product-results")).to_contain_text("Latest result")
    requests[0].fulfill(json={"items": [{**item, "name": "Obsolete result"}], "count": 20})
    expect(page.locator("#product-results")).not_to_contain_text("Obsolete result")
    assert page.locator("#product-pagination button").count() <= 9
