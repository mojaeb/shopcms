"""Regression tests for checkout integrity, lifecycle and PostgreSQL locking."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier

import pytest
from django.db import close_old_connections, connection
from django.test import RequestFactory
from django.utils import timezone

from addresses.models import CustomerAddress
from carts.models import Cart, CartItem
from carts.services.cart import CartService
from orders.models import Order
from payments.enums import PaymentStatus
from payments.models import PaymentTransaction
from payments.services.payment import PaymentError, PaymentService
from products.models import Inventory
from tenants.models import Store, StoreSetting

from .test_payments import store, user, auth_headers, cart_with_items, checkout_destination

pytestmark = pytest.mark.django_db


def request_for(user):
    request = RequestFactory().post("/api/v1/payments/create", HTTP_HOST="pay.local")
    request.user = user
    request.session = type("Session", (), {"session_key": "safety-test"})()
    return request


def checkout(store, user, destination, price=-900000):
    address, method = destination
    return PaymentService().create_payment(store, user, "zarinpal", address.pk, method.pk,
                                           price, request_for(user))


def test_client_shipping_price_is_ignored(store, user, cart_with_items, checkout_destination):
    txn = checkout(store, user, checkout_destination)
    assert txn.amount == 550000
    assert txn.order.status == "waiting_payment"
    inventory = Inventory.objects.get(product=cart_with_items.items.get().product)
    assert (inventory.quantity, inventory.reserved) == (10, 1)


def test_invalid_destination_and_inactive_shipping(client, store, user, auth_headers,
                                                 cart_with_items, checkout_destination):
    address, method = checkout_destination
    method.is_active = False
    method.save()
    with pytest.raises(PaymentError):
        checkout(store, user, checkout_destination)
    method.is_active = True
    method.save()
    other = Store.objects.create(name="Other", slug="other", status="active")
    address.store = other
    address.save()
    with pytest.raises(PaymentError):
        checkout(store, user, checkout_destination)
    assert not PaymentTransaction.objects.exists()


def test_cart_changes_do_not_change_paid_order(store, user, cart_with_items, checkout_destination):
    txn = checkout(store, user, checkout_destination)
    original = cart_with_items.items.get()
    CartService().update_item(cart_with_items, original.pk, 3)
    address = checkout_destination[0]
    address.address_line = "Changed after payment started"
    address.save()
    verified = PaymentService().verify_payment(txn, {"Status": "OK"})
    order = Order.objects.get(payment=txn)
    assert verified.status == PaymentStatus.PAID
    assert order.items.get().quantity == 1
    assert order.total == txn.amount
    assert "Changed after" not in str(order.address_snapshot)
    assert cart_with_items.items.get().quantity == 3
    inventory = Inventory.objects.get(product=original.product)
    assert (inventory.quantity, inventory.reserved) == (9, 0)


def test_failure_and_expiry_release_exactly_once(store, user, cart_with_items, checkout_destination):
    txn = checkout(store, user, checkout_destination)
    service = PaymentService()
    service.verify_payment(txn, {"Status": "NOK"})
    service.verify_payment(txn, {"Status": "NOK"})
    inventory = Inventory.objects.get(product=cart_with_items.items.get().product)
    assert (inventory.quantity, inventory.reserved) == (10, 0)
    txn = checkout(store, user, checkout_destination)
    PaymentTransaction.objects.filter(pk=txn.pk).update(created_at=timezone.now() - timedelta(hours=2))
    assert service.expire_pending_payments() == 1
    assert service.expire_pending_payments() == 0
    inventory.refresh_from_db()
    assert inventory.reserved == 0
    assert Order.objects.get(payment=txn).status == "canceled"


def test_duplicate_verify_and_refund_limits(store, user, cart_with_items, checkout_destination):
    txn = checkout(store, user, checkout_destination)
    service = PaymentService()
    service.verify_payment(txn, {"Status": "OK"})
    service.verify_payment(txn, {"Status": "OK"})
    assert Order.objects.filter(payment=txn).count() == 1
    inventory = Inventory.objects.get(product_id=txn.order.items.get().product_id)
    assert (inventory.quantity, inventory.reserved) == (9, 0)
    for amount in [Decimal("0"), Decimal("-1"), Decimal("550001"), Decimal("NaN")]:
        with pytest.raises(PaymentError):
            service.refund_payment(txn, amount)
    service.refund_payment(txn, Decimal("100000"))
    with pytest.raises(PaymentError):
        service.refund_payment(txn, Decimal("450001"))
    assert service.refund_payment(txn).refunded_amount == txn.amount
    assert service.verify_payment(txn, {"Status": "NOK"}).status == PaymentStatus.REFUNDED


def test_late_callback_keeps_paid_payment_recoverable(store, user, cart_with_items, checkout_destination):
    txn = checkout(store, user, checkout_destination)
    PaymentService().verify_payment(txn, {"Status": "NOK"})
    inventory = Inventory.objects.get(product=cart_with_items.items.get().product)
    inventory.quantity = 0
    inventory.save()
    paid = PaymentService().verify_payment(txn, {"Status": "OK"})
    assert paid.status == PaymentStatus.PAID
    assert paid.metadata["fulfillment_error"]
    inventory.quantity = 1
    inventory.save()
    assert PaymentService().recover_paid_orders() == 1
    paid.refresh_from_db()
    assert "fulfillment_error" not in paid.metadata
    assert Order.objects.get(payment=txn).status == "paid"


def test_live_environment_rejects_simulation(store, user, cart_with_items, checkout_destination, settings):
    settings.PAYMENTS_REQUIRE_LIVE = True
    with pytest.raises(PaymentError):
        checkout(store, user, checkout_destination)
    assert not PaymentTransaction.objects.exists()


def test_payment_details_require_owner(client, store, user, cart_with_items, checkout_destination):
    txn = checkout(store, user, checkout_destination)
    response = client.get(f"/api/v1/payments/{txn.tracking_code}", HTTP_HOST="pay.local")
    assert response.status_code == 401


@pytest.mark.django_db(transaction=True)
def test_concurrent_checkouts_cannot_reserve_last_item_twice(store, user, cart_with_items, checkout_destination):
    if connection.vendor != "postgresql":
        pytest.skip("Row locking must be tested with PostgreSQL")
    inventory = Inventory.objects.get(product=cart_with_items.items.get().product)
    inventory.quantity = 1
    inventory.save()
    from accounts.models import User
    second_user = User.objects.create_user(phone="09120000019", phone_verified=True)
    address, method = checkout_destination
    second_address = CustomerAddress.objects.create(
        store=store, user=second_user, full_name="Second buyer", phone=second_user.phone,
        province="Tehran", city="Tehran", postal_code="1234567890", address_line="Second street",
    )
    second_cart = Cart.objects.create(store=store, user=second_user)
    item = cart_with_items.items.get()
    CartItem.objects.create(cart=second_cart, product=item.product, quantity=1, unit_price=item.unit_price)
    barrier = Barrier(2)
    def buy(index):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            buyer = user if index == 0 else second_user
            destination = checkout_destination if index == 0 else (second_address, method)
            return checkout(store, buyer, destination).pk
        except PaymentError:
            return None
        finally:
            close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(buy, range(2)))
    assert sum(pk is not None for pk in results) == 1
    inventory.refresh_from_db()
    assert (inventory.quantity, inventory.reserved) == (1, 1)


@pytest.mark.django_db(transaction=True)
def test_concurrent_callbacks_consume_inventory_once(store, user, cart_with_items, checkout_destination):
    if connection.vendor != "postgresql":
        pytest.skip("Row locking must be tested with PostgreSQL")
    txn = checkout(store, user, checkout_destination)
    barrier = Barrier(2)
    def verify():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return PaymentService().verify_payment(txn, {"Status": "OK"}).status
        finally:
            close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: verify(), range(2))) == ["paid", "paid"]
    inventory = Inventory.objects.get(product_id=Order.objects.get(payment=txn).items.get().product_id)
    assert (inventory.quantity, inventory.reserved) == (9, 0)


def test_discount_reservation_is_released_on_failure(store, user, cart_with_items, checkout_destination):
    from carts.models import GiftCard, GiftCardUsage
    from carts.services.discount import DiscountService
    DiscountService().sync_plugin(store)
    gift = GiftCard.objects.create(store=store, code="SAFEGIFT", initial_balance=100000, balance=100000)
    CartService().apply_gift_card(cart_with_items, gift.code)
    txn = checkout(store, user, checkout_destination)
    assert txn.amount == 450000
    gift.refresh_from_db()
    assert gift.balance == 0
    PaymentService().verify_payment(txn, {"Status": "NOK"})
    gift.refresh_from_db()
    assert gift.balance == 100000
    assert not GiftCardUsage.objects.filter(order__payment=txn).exists()
    paid = PaymentService().verify_payment(txn, {"Status": "OK"})
    assert "fulfillment_error" not in paid.metadata
    gift.refresh_from_db()
    assert gift.balance == 0
    assert GiftCardUsage.objects.get(order__payment=txn).amount == 100000


def test_fulfillment_exception_preserves_paid_state_for_recovery(store, user, cart_with_items,
                                                                 checkout_destination, monkeypatch):
    from digital.services.digital import DigitalService
    txn = checkout(store, user, checkout_destination)
    def unavailable(*args):
        raise RuntimeError("Temporary fulfillment failure")
    with monkeypatch.context() as patch:
        patch.setattr(DigitalService, "issue_licenses_for_order", unavailable)
        result = PaymentService().verify_payment(txn, {"Status": "OK"})
    assert result.status == "paid"
    assert result.metadata["fulfillment_error"]
    inventory = Inventory.objects.get(product=cart_with_items.items.get().product)
    assert (inventory.quantity, inventory.reserved) == (10, 1)
    assert PaymentService().recover_paid_orders() == 1
    inventory.refresh_from_db()
    assert (inventory.quantity, inventory.reserved) == (9, 0)


def test_cancel_pending_order_releases_stock(store, user, cart_with_items, checkout_destination):
    from orders.services.order import OrderService
    txn = checkout(store, user, checkout_destination)
    OrderService().update_status(txn.order, "canceled")
    inventory = Inventory.objects.get(product=cart_with_items.items.get().product)
    assert inventory.reserved == 0
    txn.refresh_from_db()
    assert txn.status == "cancelled"


def test_duplicate_callback_does_not_reopen_canceled_fulfilled_order(store, user, cart_with_items,
                                                                    checkout_destination):
    from orders.services.order import OrderService
    txn = checkout(store, user, checkout_destination)
    paid = PaymentService().verify_payment(txn, {"Status": "OK"})
    order = Order.objects.get(payment=txn)
    OrderService().update_status(order, "canceled")
    PaymentService().verify_payment(paid, {"Status": "OK"})
    order.refresh_from_db()
    assert order.status == "canceled"
