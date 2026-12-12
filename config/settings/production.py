"""Production settings."""

from .base import *  # noqa: F401, F403

DEBUG = False

if env.bool("SHOPCMS_VPS_LITE", default=False):  # noqa: F405
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "shopcms-vps",
        }
    }
    CELERY_BROKER_URL = ""
    CELERY_RESULT_BACKEND = None
    CELERY_TASK_ALWAYS_EAGER = True

# Security settings
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])  # noqa: F405
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)  # noqa: F405
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)  # noqa: F405
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# Sentry (optional)
SENTRY_DSN = env("SENTRY_DSN", default="")  # noqa: F405
if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.django import DjangoIntegration

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[DjangoIntegration(), CeleryIntegration()],
        traces_sample_rate=0.1,
        send_default_pii=False,
    )

# Release gates: incomplete services must never simulate a successful purchase.
PAYMENTS_REQUIRE_LIVE = True
SHIPPING_REQUIRE_IMPLEMENTED = True
DISABLED_STORE_TYPES = ["booking", "appointment", "rental", "print_on_demand"]
DISABLED_PLUGINS = ["booking", "appointment", "rental", "print_on_demand"]
for store_type, flag in [("digital_download", "ENABLE_DIGITAL_SALES"), ("subscription", "ENABLE_SUBSCRIPTION_SALES")]:
    if not env.bool(flag, default=False):
        DISABLED_STORE_TYPES.append(store_type)
        DISABLED_PLUGINS.append(store_type)
BACKUP_OFFSITE_REQUIRED = True
