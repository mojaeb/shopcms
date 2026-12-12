"""Payment service layer."""

import logging
from decimal import Decimal

from django.conf import settings

from django.db import transaction as db_transaction
from django.db.models import Q
from django.utils import timezone

from carts.services.cart import CartService
from taxes.services.tax import TaxService
from payments.enums import GatewayType, PaymentStatus
from payments.models import PaymentTransaction
from payments.providers.registry import get_gateway

logger = logging.getLogger(__name__)


class PaymentError(Exception):
    pass


class PaymentService:
    """Orchestrate payment create, verify, refund, and webhooks."""

    def __init__(self):
        self.cart_service = CartService()
        self.tax_service = TaxService()

    def get_store_gateways(self, store) -> list[dict]:
        payment_settings = self._get_payment_settings(store)
        enabled = payment_settings.get("gateways", [])
        default = payment_settings.get("default_gateway", "")
        result = []
        for codename in enabled:
            gateway = get_gateway(codename)
            if not gateway:
                continue
            config = payment_settings.get(codename, {})
            if getattr(settings, "PAYMENTS_REQUIRE_LIVE", False):
                if config.get("sandbox", True) or config.get("simulate", False) or not gateway.is_live_ready(config):
                    continue
            result.append({
                "codename": codename,
                "label": gateway.label,
                "is_default": codename == default,
                "implemented": gateway.is_live_ready(config),
            })
        return result

    def get_gateway_config(self, store, gateway: str) -> dict:
        settings = self._get_payment_settings(store)
        return settings.get(gateway, {"sandbox": True})

    def create_payment(self, store, user, gateway: str, address_id: int,
                       shipping_method_id: int, shipping_price: Decimal | None, request) -> PaymentTransaction:
        """Snapshot/reserve the purchase. shipping_price is accepted only for compatibility."""
        with db_transaction.atomic():
            txn = self._prepare_payment(store, user, gateway, address_id,
                                        shipping_method_id, shipping_price, request)
        if txn.status == PaymentStatus.FAILED:
            raise PaymentError(txn.error_message)
        return txn

    def _prepare_payment(
        self,
        store,
        user,
        gateway: str,
        address_id: int,
        shipping_method_id: int,
        shipping_price: Decimal,
        request,
    ) -> PaymentTransaction:
        if gateway not in dict(GatewayType.choices):
            raise PaymentError("درگاه نامعتبر است")

        enabled = [g["codename"] for g in self.get_store_gateways(store)]
        if gateway not in enabled:
            raise PaymentError("درگاه فعال نیست")

        from addresses.models import CustomerAddress
        from carts.models import Cart, Coupon, GiftCard
        from carts.services.discount import DiscountError
        from orders.services.order import OrderError, OrderService
        from orders.services.inventory import InventoryError
        from shipping.services.shipping import ShippingService
        if store.store_type in getattr(settings, "DISABLED_STORE_TYPES", ()):
            raise PaymentError("این نوع فروشگاه هنوز برای فروش فعال نیست")
        cart = self.cart_service.get_or_create_cart(store, request)
        cart = Cart.objects.select_for_update().get(pk=cart.pk)
        if cart.user_id != user.pk:
            raise PaymentError("سبد خرید متعلق به کاربر نیست")
        for item in cart.items.select_related("product", "variant"):
            if item.product.store_id != store.pk or item.product.status != "active":
                raise PaymentError("کالا برای فروش فعال نیست")
            if item.variant_id and (not item.variant.is_active or item.variant.product_id != item.product_id):
                raise PaymentError("تنوع کالا معتبر نیست")
            price = item.variant.price if item.variant_id else item.product.base_price
            if price != item.unit_price:
                item.unit_price = price
                item.save(update_fields=["unit_price", "updated_at"])
        try:
            if cart.coupon_id:
                cart.coupon = Coupon.objects.select_for_update().get(pk=cart.coupon_id)
                self.cart_service.discount_service.validate_coupon(cart, cart.coupon.code, user)
            if cart.gift_card_id:
                cart.gift_card = GiftCard.objects.select_for_update().get(pk=cart.gift_card_id)
                self.cart_service.discount_service.validate_gift_card(cart, cart.gift_card.code, user)
        except DiscountError as exc:
            raise PaymentError(str(exc)) from exc
        shipping_price = Decimal("0")  # Never trust the compatibility field sent by the client.
        if store.store_type == "physical":
            address = CustomerAddress.objects.select_for_update().filter(pk=address_id, store=store, user=user).first()
            if not address:
                raise PaymentError("آدرس معتبر انتخاب کنید")
            quotes = ShippingService().get_quotes(store, address.province, address.city, cart=cart)
            quote = next((q for q in quotes if q.method_id == shipping_method_id), None)
            if quote is None:
                raise PaymentError("روش ارسال برای این آدرس فعال نیست")
            shipping_price = Decimal(str(quote.price))
        else:
            address_id = shipping_method_id = 0
        if not shipping_price.is_finite() or shipping_price < 0:
            raise PaymentError("هزینه ارسال نامعتبر است")
        totals = self.cart_service.calculate_totals(cart)
        if totals["item_count"] == 0:
            raise PaymentError("سبد خرید خالی است")

        tax_result = self.tax_service.calculate_for_cart(store, cart, shipping_price)
        tax_amount = Decimal(tax_result["tax"])
        amount = totals["total"] + shipping_price + tax_amount
        if amount <= 0:
            raise PaymentError("مبلغ پرداخت نامعتبر است")

        provider = get_gateway(gateway)
        if not provider:
            raise PaymentError("درگاه یافت نشد")

        config = self.get_gateway_config(store, gateway)
        self._require_live_gateway(provider, config)
        callback_url = self._build_callback_url(request, gateway)

        with db_transaction.atomic():
            txn = PaymentTransaction.objects.create(
                store=store,
                user=user,
                gateway=gateway,
                amount=amount,
                status=PaymentStatus.PENDING,
                callback_url=callback_url,
                metadata={
                    "address_id": address_id,
                    "shipping_method_id": shipping_method_id,
                    "shipping_price": str(shipping_price),
                    "subtotal": str(totals["subtotal"]),
                    "discount": str(totals["discount"]),
                    "tax": str(tax_amount),
                    "cart_id": cart.id,
                },
            )

            try:
                OrderService().create_from_payment(txn, pending=True)
                txn.refresh_from_db()
            except (ValueError, OrderError, InventoryError) as exc:
                raise PaymentError(str(exc)) from exc
            try:
                result = provider.create_payment(txn, config, callback_url)
            except (ValueError, NotImplementedError) as exc:
                txn.status = PaymentStatus.FAILED
                txn.error_message = str(exc)
                txn.save(update_fields=["status", "error_message", "updated_at"])
                OrderService().cancel_pending(txn)
            else:
                txn.authority = result.authority
                txn.payment_url = result.payment_url
                txn.status = PaymentStatus.REDIRECTED
                txn.save(update_fields=["authority", "payment_url", "status", "updated_at"])
                return txn

        return txn

    @db_transaction.atomic
    def verify_payment(self, transaction: PaymentTransaction, params: dict) -> PaymentTransaction:
        transaction = PaymentTransaction.objects.select_for_update().get(pk=transaction.pk)
        if transaction.status in (PaymentStatus.PAID, PaymentStatus.REFUNDED):
            if transaction.status == PaymentStatus.PAID:
                self._create_order_from_payment(transaction)
            return transaction

        provider = get_gateway(transaction.gateway)
        if not provider:
            raise PaymentError("درگاه یافت نشد")

        config = self.get_gateway_config(transaction.store, transaction.gateway)
        self._require_live_gateway(provider, config)
        result = provider.verify_payment(transaction, config, params)

        if result.success:
            transaction.status = PaymentStatus.PAID
            transaction.ref_id = result.ref_id
            transaction.verify_data = result.raw or params
            transaction.paid_at = timezone.now()
            transaction.error_message = ""
            transaction.save(update_fields=["status", "ref_id", "verify_data", "paid_at", "error_message", "updated_at"])
            self._create_order_from_payment(transaction)
            logger.info("Payment verified: %s", transaction.tracking_code)
        else:
            transaction.status = PaymentStatus.FAILED
            transaction.error_message = result.message or "تایید پرداخت ناموفق"
            transaction.verify_data = result.raw or params
            transaction.save(update_fields=["status", "error_message", "verify_data", "updated_at"])
            from orders.services.order import OrderService
            OrderService().cancel_pending(transaction)

        return transaction

    @db_transaction.atomic
    def refund_payment(self, transaction: PaymentTransaction, amount: Decimal | None = None) -> PaymentTransaction:
        transaction = PaymentTransaction.objects.select_for_update().get(pk=transaction.pk)
        if transaction.status != PaymentStatus.PAID:
            raise PaymentError("فقط پرداخت‌های موفق قابل بازگشت هستند")

        remaining = transaction.amount - transaction.refunded_amount
        refund_amount = remaining if amount is None else Decimal(str(amount))
        if (not refund_amount.is_finite() or refund_amount <= 0 or refund_amount > remaining
                or refund_amount != refund_amount.to_integral_value()):
            raise PaymentError("مبلغ بازگشت نامعتبر است")

        provider = get_gateway(transaction.gateway)
        config = self.get_gateway_config(transaction.store, transaction.gateway)
        self._require_live_gateway(provider, config)
        result = provider.refund_payment(transaction, config, refund_amount)
        if not result.success:
            raise PaymentError(result.message or "بازگشت وجه ناموفق")

        returned = Decimal(str(result.refunded_amount))
        if not returned.is_finite() or returned <= 0 or returned > refund_amount:
            raise PaymentError("پاسخ مبلغ بازگشت وجه معتبر نیست؛ پیگیری درگاه لازم است")
        transaction.refunded_amount += returned
        if transaction.refunded_amount >= transaction.amount:
            transaction.status = PaymentStatus.REFUNDED
        transaction.save(update_fields=["refunded_amount", "status", "updated_at"])
        if transaction.status == PaymentStatus.REFUNDED:
            from orders.services.order import OrderService
            from orders.models import Order, OrderHistory
            OrderService().cancel_pending(transaction)
            order = Order.objects.select_for_update().filter(payment=transaction).first()
            if order:
                order.status = "refunded"
                order.save(update_fields=["status", "updated_at"])
                OrderHistory.objects.create(order=order, status="refunded", note="بازگشت کامل وجه تایید شد")
                from digital.models import DownloadLicense
                DownloadLicense.objects.filter(order=order).update(status="revoked")
        return transaction

    def handle_webhook(self, store, gateway: str, payload: dict) -> PaymentTransaction | None:
        provider = get_gateway(gateway)
        if not provider:
            return None

        parsed = provider.parse_webhook(payload)
        authority = parsed.get("Authority") or parsed.get("authority") or parsed.get("id")
        if not authority:
            return None

        txn = PaymentTransaction.objects.filter(store=store, gateway=gateway, authority=authority).first()
        if not txn:
            return None

        return self.verify_payment(txn, parsed)

    def reconcile_pending_payments(self, *, minutes: int = 30, store=None, dry_run: bool = False) -> dict:
        """Inquiry redirected Zarinpal txns older than `minutes` and verify if paid."""
        from datetime import timedelta

        from django.db.models import Q

        cutoff = timezone.now() - timedelta(minutes=minutes)
        qs = PaymentTransaction.objects.filter(
            gateway=GatewayType.ZARINPAL,
            status__in=[PaymentStatus.REDIRECTED, PaymentStatus.CANCELLED, PaymentStatus.FAILED],
            created_at__gte=timezone.now() - timedelta(days=7),
            created_at__lte=cutoff,
        ).exclude(Q(authority="") | Q(authority__isnull=True)).select_related("store")
        if store is not None:
            qs = qs.filter(store=store)

        stats = {"checked": 0, "verified": 0, "skipped": 0, "failed": 0}
        for txn in qs:
            stats["checked"] += 1
            provider = get_gateway(txn.gateway)
            if not provider or not hasattr(provider, "inquiry_payment"):
                stats["skipped"] += 1
                continue

            config = self.get_gateway_config(txn.store, txn.gateway)
            inquiry = provider.inquiry_payment(txn, config)
            if not inquiry.success:
                stats["skipped"] += 1
                logger.info(
                    "Payment inquiry not paid: %s status=%s msg=%s",
                    txn.tracking_code,
                    inquiry.status,
                    inquiry.message,
                )
                continue

            if dry_run:
                stats["verified"] += 1
                continue

            try:
                updated = self.verify_payment(
                    txn,
                    {"Authority": txn.authority, "Status": "OK"},
                )
            except PaymentError as exc:
                stats["failed"] += 1
                logger.warning("Reconcile verify failed for %s: %s", txn.tracking_code, exc)
                continue

            if updated.status == PaymentStatus.PAID:
                stats["verified"] += 1
            else:
                stats["failed"] += 1
        return stats

    def serialize_transaction(self, txn: PaymentTransaction) -> dict:
        order = getattr(txn, "order", None)
        return {
            "id": txn.id,
            "tracking_code": txn.tracking_code,
            "gateway": txn.gateway,
            "amount": str(int(txn.amount)),
            "status": txn.status,
            "payment_url": txn.payment_url,
            "ref_id": txn.ref_id,
            "paid_at": txn.paid_at.isoformat() if txn.paid_at else None,
            "metadata": txn.metadata,
            "order_id": order.id if order else txn.metadata.get("order_id"),
            "order_number": order.order_number if order else txn.metadata.get("order_number"),
        }

    def _create_order_from_payment(self, transaction: PaymentTransaction) -> None:
        from orders.services.order import OrderError, OrderService
        from orders.services.inventory import InventoryError
        try:
            with db_transaction.atomic():
                from orders.models import Order
                if not Order.objects.filter(payment=transaction).exists():
                    raise OrderError("نسخه ثابت سفارش موجود نیست؛ بررسی اپراتور لازم است")
                OrderService().create_from_payment(transaction)
        except Exception as exc:
            transaction.refresh_from_db()
            transaction.metadata = {**transaction.metadata, "fulfillment_error": (str(exc) if isinstance(exc, (OrderError, InventoryError)) else "تکمیل سفارش نیازمند بررسی اپراتور است")}
            logger.exception("Paid payment needs fulfillment recovery: %s", transaction.tracking_code)
        else:
            transaction.refresh_from_db()
            transaction.metadata.pop("fulfillment_error", None)
        transaction.save(update_fields=["metadata", "updated_at"])

    @staticmethod
    def _require_live_gateway(provider, config):
        if not getattr(settings, "PAYMENTS_REQUIRE_LIVE", False):
            return
        if config.get("sandbox", True) or config.get("simulate", False) or not provider.is_live_ready(config):
            raise PaymentError("در محیط عملیاتی فقط درگاه واقعی و تکمیل‌شده مجاز است")

    def expire_pending_payments(self):
        from datetime import timedelta
        from orders.services.order import OrderService
        cutoff = timezone.now() - timedelta(minutes=getattr(settings, "PAYMENT_RESERVATION_MINUTES", 60))
        expired = 0
        for pk in PaymentTransaction.objects.filter(
            status__in=[PaymentStatus.PENDING, PaymentStatus.REDIRECTED], created_at__lte=cutoff,
        ).values_list("pk", flat=True):
            with db_transaction.atomic():
                txn = PaymentTransaction.objects.select_for_update().get(pk=pk)
                if txn.status not in (PaymentStatus.PENDING, PaymentStatus.REDIRECTED):
                    continue
                txn.status = PaymentStatus.CANCELLED
                txn.error_message = "مهلت پرداخت پایان یافت"
                txn.save(update_fields=["status", "error_message", "updated_at"])
                OrderService().cancel_pending(txn)
                expired += 1
        return expired

    def recover_paid_orders(self):
        recovered = 0
        for pk in PaymentTransaction.objects.filter(status=PaymentStatus.PAID).filter(
            Q(order__isnull=True) | Q(order__status__in=["waiting_payment", "canceled"]) |
            Q(metadata__has_key="fulfillment_error")
        ).values_list("pk", flat=True):
            with db_transaction.atomic():
                txn = PaymentTransaction.objects.select_for_update().get(pk=pk)
                if txn.metadata.get("fulfillment_completed") and not txn.metadata.get("fulfillment_error"):
                    continue
                self._create_order_from_payment(txn)
                recovered += not bool(txn.metadata.get("fulfillment_error"))
        return recovered

    def _get_payment_settings(self, store) -> dict:
        from dashboard.services.store_admin import StoreAdminService

        settings = StoreAdminService()._get_group_settings(store, "payment")
        defaults = {
            "gateways": [],
            "default_gateway": "",
            "callback_base_url": "",
            "zarinpal": {
                "merchant_id": "",
                "sandbox": True,
                "api_base": "",
                "start_pay_url": "",
                "graphql_url": "",
                "access_token": "",
            },
            "idpay": {"api_key": "", "sandbox": True},
            "mellat": {"terminal_id": "", "sandbox": True},
            "pasargad": {"merchant_code": "", "sandbox": True},
            "sina": {"terminal_id": "", "sandbox": True},
        }
        return {**defaults, **settings}

    def _build_callback_url(self, request, gateway: str) -> str:
        # Prefer payment.callback_base_url when set (public domain / reverse proxy).
        store = getattr(request, "store", None)
        if store is None:
            from tenants.context import get_current_store

            store = get_current_store()
        if store is not None:
            base = str(self._get_payment_settings(store).get("callback_base_url") or "").strip().rstrip("/")
            if base:
                return f"{base}/api/v1/payments/callback/{gateway}/"
        host = request.get_host()
        scheme = "https" if request.is_secure() else "http"
        return f"{scheme}://{host}/api/v1/payments/callback/{gateway}/"
