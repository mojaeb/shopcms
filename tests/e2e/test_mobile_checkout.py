"""Run with RUN_BROWSER_TESTS=1 and `python -m playwright install chromium`."""
import os
from urllib.parse import urlsplit

import pytest

from accounts.enums import RoleScope
from accounts.models import Role, StoreMembership
from orders.models import Order
from payments.models import PaymentTransaction
from products.models import Inventory
from tenants.models import Domain, Store

from payments.tests.test_payments import store, user, cart_with_items, checkout_destination

pytestmark = [pytest.mark.django_db(transaction=True),
              pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="Opt-in browser suite")]


@pytest.mark.parametrize("success", [True, False])
def test_mobile_login_address_checkout_and_tenant_isolation(live_server, store, user,
                                                          cart_with_items, checkout_destination,
                                                          success, tmp_path):
    from playwright.sync_api import sync_playwright, expect
    Domain.objects.create(store=store, domain="localhost")
    role = Role.objects.create(codename="customer", name="Customer", scope=RoleScope.STORE)
    StoreMembership.objects.create(store=store, user=user, role=role)
    # Exercise address creation through the storefront form, rather than a seeded address.
    checkout_destination[0].delete()
    other = Store.objects.create(name="Other store", slug="other-browser", status="active")
    Domain.objects.create(store=other, domain="127.0.0.1")
    port = urlsplit(live_server.url).port
    origin = f"http://localhost:{port}"
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        # Browser tests use local assets only; third-party fonts/CDNs cannot affect results.
        context.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).hostname in
                      ("localhost", "127.0.0.1") else route.abort())
        page = context.new_page()
        page.set_default_timeout(10000)
        page.goto(origin + "/login/?next=/addresses/")
        page.locator("#auth-phone").fill(user.phone)
        page.locator("#auth-send-btn").click()
        page.locator("#auth-code").fill("12345")
        page.locator('#auth-verify-form button[type="submit"]').click()
        page.wait_for_url("**/addresses/")
        page.wait_for_load_state("load")
        expect(page.locator("#address-list")).to_contain_text("آدرسی ثبت نشده")
        page.locator("#add-address-btn").click()
        fields = {"full_name": "Browser Buyer", "phone": user.phone, "province": "Tehran",
                  "city": "Tehran", "postal_code": "1234567890", "address_line": "Browser Street"}
        for name, value in fields.items():
            page.locator(f'#address-form [name="{name}"]').fill(value)
        page.locator('#address-form button[type="submit"]').click()
        expect(page.locator("#address-list")).to_contain_text("Browser Buyer")
        page.goto(origin + "/checkout/")
        expect(page.locator('#checkout-address input[type="radio"]:checked')).to_have_count(1)
        expect(page.locator('#shipping-options input[type="radio"]:checked')).to_have_count(1)
        expect(page.locator('#payment-gateways input[type="radio"]:checked')).to_have_count(1)
        expect(page.locator("#checkout-submit")).to_be_enabled()
        created = {}
        def capture_payment(route):
            response = route.fetch()
            data = response.json()
            created.update(data)
            created["http_status"] = response.status
            if not success and "payment_url" in data:
                data["payment_url"] = data["payment_url"].replace("Status=OK", "Status=NOK")
            route.fulfill(response=response, json=data)
        page.route("**/api/v1/payments/create", capture_payment)
        page.locator("#checkout-submit").click()
        page.wait_for_url("**/order/success/**")
        assert created["http_status"] == 200, created
        order_id = created["order_id"]
        response = context.request.get(f"http://127.0.0.1:{port}/api/v1/orders/{order_id}")
        assert response.status in (401, 404)
        page.screenshot(path=str(tmp_path / f"mobile-checkout-{success}.png"), full_page=True)
        browser.close()

    txn = PaymentTransaction.objects.get(store=store)
    order = Order.objects.get(payment=txn)
    assert txn.status == ("paid" if success else "failed")
    assert order.status == ("paid" if success else "canceled")
    inventory = Inventory.objects.get(product_id=order.items.get().product_id)
    assert (inventory.quantity, inventory.reserved) == ((9, 0) if success else (10, 0))
