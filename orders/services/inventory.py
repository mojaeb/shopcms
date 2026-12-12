"""Inventory reservations owned by immutable checkout orders."""

from django.db import transaction

from orders.models import StockReservation
from products.models import Inventory


class InventoryError(Exception):
    pass


@transaction.atomic
def reserve(order):
    quantities = {}
    for item in order.items.order_by("product_id", "variant_id"):
        inventory = Inventory.objects.filter(variant_id=item.variant_id).first() if item.variant_id else (
            Inventory.objects.filter(product_id=item.product_id, variant__isnull=True).first()
        )
        if inventory is None and order.store.store_type == "physical":
            raise InventoryError("موجودی کالا تنظیم نشده است")
        if inventory:
            quantities[inventory.pk] = quantities.get(inventory.pk, 0) + item.quantity
    for inventory_id, quantity in sorted(quantities.items()):
        inventory = Inventory.objects.select_for_update().get(pk=inventory_id)
        if not inventory.track_inventory:
            continue
        if inventory.available < quantity:
            raise InventoryError("موجودی کالا کافی نیست")
        inventory.reserved += quantity
        inventory.save(update_fields=["reserved", "updated_at"])
        StockReservation.objects.create(order=order, inventory=inventory, quantity=quantity)


@transaction.atomic
def finish(order, *, consume):
    for reservation in order.stock_reservations.select_for_update().order_by("inventory_id"):
        if reservation.state == "consumed" or (not consume and reservation.state == "released"):
            continue
        inventory = Inventory.objects.select_for_update().get(pk=reservation.inventory_id)
        if consume:
            # Late callbacks may arrive after the reservation has expired.
            available = inventory.available if reservation.state == "released" else inventory.quantity
            if available < reservation.quantity:
                raise InventoryError("پرداخت موفق است اما موجودی برای تکمیل سفارش کافی نیست")
            inventory.quantity -= reservation.quantity
        if reservation.state == "reserved":
            if inventory.reserved < reservation.quantity:
                raise InventoryError("رزرو موجودی ناسازگار است؛ بررسی اپراتور لازم است")
            inventory.reserved -= reservation.quantity
        inventory.save(update_fields=["quantity", "reserved", "updated_at"])
        reservation.state = "consumed" if consume else "released"
        reservation.save(update_fields=["state"])
