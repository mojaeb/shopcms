"""Security and real workflows for the independent platform console."""
import json
from unittest.mock import patch

import pyotp
import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import Resolver404, resolve

from accounts.models import Permission, Role, User, UserSecuritySettings
from accounts.services.jwt import JWTService
from core.models import AuditLog, BackupJob
from dashboard.services.platform import PlatformService, RESOURCES
from tenants.context import get_current_store, set_current_store
from tenants.models import Domain, Plugin, Store, StoreSetting, Theme
from tenants.services.cache import StoreCacheService

pytestmark = pytest.mark.django_db


@pytest.fixture
def root():
    return User.objects.create_superuser(phone="09121119999", password="Complex!4827pass")


@pytest.fixture
def console(client, root):
    client.force_login(root)
    return client


@pytest.fixture
def store():
    return Store.objects.create(name="فروشگاه آزمایشی", slug="platform-test")


@pytest.mark.parametrize("url", ["/admin/", "/admin/stores/", "/admin/users/", "/admin/memberships/", "/admin/roles/", "/admin/permissions/", "/admin/domains/", "/admin/themes/", "/admin/plugins/", "/admin/backups/", "/admin/audit/", "/admin/docs/", "/admin/docs/json-templates/", "/admin/docs/overview/", "/admin/docs/payment/", "/admin/docs/shipping/", "/admin/docs/location/", "/admin/docs/notifications/"])
def test_console_pages(console, url):
    response = console.get(url, HTTP_HOST="platform.invalid")
    assert response.status_code == 200
    templates = [t.name for t in response.templates if t.name]
    assert "platform/base.html" in templates
    assert not any(t.startswith("admin/") or t.startswith("unfold/") for t in templates)


@pytest.mark.parametrize("resource", list(RESOURCES))
def test_create_forms_render(console, resource):
    assert console.get(f"/admin/{resource}/new/").status_code == 200


@pytest.mark.parametrize("tab", ["overview", "domains", "memberships", "store-plugins", "settings", "config"])
def test_store_tabs(console, store, tab):
    assert console.get(f"/admin/stores/{store.pk}/?tab={tab}").status_code == 200


def test_login_logout_and_safe_next(client, root):
    response = client.post("/admin/login/", {"username": root.phone, "password": "Complex!4827pass", "next": "https://evil.invalid/admin/"})
    assert response.status_code == 302 and response.url == "/admin/"
    assert client.get("/admin/logout/").status_code == 405
    assert client.post("/admin/logout/").status_code == 302
    assert client.get("/admin/").status_code == 302


@pytest.mark.parametrize("kind", ["customer", "staff", "inactive", "wrong-password"])
def test_rejected_login(client, kind):
    user = User.objects.create_user(phone="09121119998", password="Complex!4827pass", is_staff=kind == "staff", is_superuser=kind == "inactive", is_active=kind != "inactive")
    response = client.post("/admin/login/", {"username": user.phone, "password": "bad" if kind == "wrong-password" else "Complex!4827pass"})
    assert response.status_code == 200 and response.context["form"].errors
    assert "_auth_user_id" not in client.session


def test_totp_required_before_session(client, root):
    secret = pyotp.random_base32()
    UserSecuritySettings.objects.create(user=root, is_2fa_enabled=True, totp_secret=secret)
    data = {"username": root.phone, "password": "Complex!4827pass"}
    assert client.post("/admin/login/", data).status_code == 200
    assert "_auth_user_id" not in client.session
    data["code"] = pyotp.TOTP(secret).now()
    assert client.post("/admin/login/", data).status_code == 302
    assert "_auth_user_id" in client.session


def test_login_rate_limit(client, root, settings):
    settings.RATE_LIMIT_ENABLED = True
    for _ in range(5):
        assert client.post("/admin/login/", {"username": root.phone, "password": "wrong"}).status_code == 200
    assert client.post("/admin/login/", {"username": root.phone, "password": "wrong"}).status_code == 429


def test_session_csrf_and_bearer_compatibility(root):
    client = Client(enforce_csrf_checks=True)
    client.force_login(root)
    url = "/api/v1/super-admin/management/users"
    payload = json.dumps({"fields": {"phone": "09123334444", "first_name": "مدیر"}})
    assert client.post(url, payload, content_type="application/json").status_code == 403
    client.get("/admin/login/")  # authenticated login redirects; get a rendered form instead
    client.get("/admin/users/new/")
    token = client.cookies["csrftoken"].value
    assert client.post(url, payload, content_type="application/json", HTTP_X_CSRFTOKEN=token).status_code == 200
    assert client.post("/admin/logout/").status_code == 403
    assert client.post("/admin/logout/", HTTP_X_CSRFTOKEN=token).status_code == 302
    bearer = JWTService().create_tokens(root.pk).access_token
    assert client.get("/api/v1/super-admin/stats", HTTP_AUTHORIZATION=f"Bearer {bearer}").status_code == 200
    assert client.post(url, json.dumps({"fields": {"phone": "09123334445"}}), content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {bearer}").status_code == 200


def test_login_csrf(root):
    client = Client(enforce_csrf_checks=True)
    assert client.post("/admin/login/", {"username": root.phone, "password": "Complex!4827pass"}).status_code == 403


def test_last_superuser_protected_and_password_never_logged(console, root):
    url = f"/api/v1/super-admin/management/users/{root.pk}"
    assert console.put(url, json.dumps({"fields": {"is_active": False}}), content_type="application/json").status_code == 422
    root.refresh_from_db()
    assert root.is_active
    password = "Another!Strong572pass"
    response = console.put(url, json.dumps({"fields": {"password": password, "first_name": "مدیر"}}), content_type="application/json")
    assert response.status_code == 200
    assert "password" not in response.json()
    assert not AuditLog.objects.filter(metadata__icontains=password).exists()


def test_store_create_edit_and_deactivate(console):
    api = "/api/v1/super-admin/management/stores"
    response = console.post(api, json.dumps({"fields": {"name": "جدید", "slug": "new-console", "store_type": "physical", "status": "active", "currency": "IRR", "timezone": "Asia/Tehran", "language": "fa", "tax_percent": "0"}}), content_type="application/json")
    assert response.status_code == 200, response.content
    pk = response.json()["id"]
    assert console.put(f"{api}/{pk}", json.dumps({"fields": {"name": "ویرایش"}}), content_type="application/json").status_code == 200
    assert console.delete(f"{api}/{pk}").status_code == 200
    assert Store.objects.get(pk=pk).status == "inactive"


def test_domain_cache_and_duplicate_validation(console, store):
    url = "/api/v1/super-admin/management/domains"
    data = {"fields": {"store": store.pk, "domain": "EXAMPLE.INVALID", "is_active": True, "is_primary": True}}
    response = console.post(url, json.dumps(data), content_type="application/json")
    assert response.status_code == 200, response.content
    pk = response.json()["id"]
    service = StoreCacheService()
    service.set_for_domain("example.invalid", service.build_cache_data(store))
    assert console.put(f"{url}/{pk}", json.dumps({"fields": {"domain": "changed.invalid"}}), content_type="application/json").status_code == 200
    assert service.get_by_domain("example.invalid") is None
    data["fields"]["domain"] = "changed.invalid"
    assert console.post(url, json.dumps(data), content_type="application/json").status_code == 422


def test_system_role_and_membership_scope(console, store, root):
    role = Role.objects.create(name="سیستمی", codename="system-role", scope="platform", is_system=True)
    assert console.delete(f"/api/v1/super-admin/management/roles/{role.pk}").status_code == 422
    response = console.post("/api/v1/super-admin/management/memberships", json.dumps({"fields": {"user": root.pk, "store": store.pk, "role": role.pk, "status": "active"}}), content_type="application/json")
    assert response.status_code == 422


def test_plugins_and_invalid_json(console, store):
    plugin = Plugin.objects.create(name="دیجیتال", codename="platform-digital", compatible_store_types=["digital"])
    response = console.post("/api/v1/super-admin/management/store-plugins", json.dumps({"fields": {"store": store.pk, "plugin": plugin.pk, "is_enabled": True, "settings": {}}}), content_type="application/json")
    assert response.status_code == 422
    response = console.post("/api/v1/super-admin/management/settings", json.dumps({"fields": {"store": store.pk, "group": "custom", "key": "x", "value_type": "json", "value": "{broken"}}), content_type="application/json")
    assert response.status_code == 422


def test_structured_config_preserves_fields_and_invalidates(console, store):
    url = f"/api/v1/super-admin/stores/{store.pk}/config"
    response = console.get(url)
    assert response.status_code == 200
    response = console.put(url, json.dumps({"fields": {"contact_phone": "02112345678"}}), content_type="application/json")
    assert response.status_code == 200, response.content
    assert StoreSetting.objects.get(store=store, group="contact", key="phone").value == "02112345678"
    assert console.put(url, json.dumps({"fields": {"ship_post_json": "{"}}), content_type="application/json").status_code == 422


def test_tenant_context_is_cleared(console, store):
    set_current_store(store)
    response = console.get("/admin/", HTTP_HOST="unmapped.invalid")
    assert response.status_code == 200
    assert response.wsgi_request.store is None
    assert get_current_store() is None


def test_no_django_admin_routes(console):
    assert resolve("/admin/").namespace == "platform"
    for url in ("/admin/accounts/user/", "/admin/tenants/store/", "/admin/password_change/", "/admin/jsi18n/"):
        assert console.get(url).status_code == 404


def test_backup_and_audit_filters(console, store, root, tmp_path):
    archive = tmp_path / "backup.zip"
    archive.write_bytes(b"test archive")
    job = BackupJob.objects.create(scope="platform", status="completed", file_path=str(archive))
    with patch("dashboard.platform_views.BackupService.create_platform_backup", return_value=job):
        assert console.post("/admin/backups/").status_code == 302
    response = console.get(f"/admin/backups/{job.pk}/download/")
    assert response.status_code == 200 and b"".join(response.streaming_content) == b"test archive"
    log = AuditLog.objects.create(store=store, user=root, action="login", outcome="failure", metadata={"password": "old-secret"})
    response = console.get(f"/api/v1/super-admin/audit?store={store.pk}&user={root.pk}&outcome=failure")
    assert [row["id"] for row in response.json()["items"]] == [log.pk]
    assert b"old-secret" not in response.content
    assert console.get("/api/v1/super-admin/audit?outcome=success").json()["count"] == 1


def test_complete_catalog_membership_and_role_workflow(console, store, root):
    prefix = "/api/v1/super-admin/management/"

    def create(resource, fields):
        response = console.post(prefix + resource, json.dumps({"fields": fields}), content_type="application/json")
        assert response.status_code == 200, response.content
        return response.json()["id"]

    permission = create("permissions", {"codename": "platform.example", "name": "نمونه", "group": "example"})
    role = create("roles", {"codename": "platform-test-manager", "name": "مدیر آزمایشی", "scope": "store", "permissions": [permission]})
    assert Role.objects.get(pk=role).permissions.filter(pk=permission).exists()
    member = create("memberships", {"store": store.pk, "user": root.pk, "role": role, "status": "active", "is_primary": True})
    theme = create("themes", {"name": "تم تست", "slug": "platform-theme", "directory": "nextshop", "is_active": True, "is_default": True})
    assert Theme.objects.get(pk=theme).is_default
    plugin = create("plugins", {"name": "افزونه تست", "codename": "platform-plugin", "compatible_store_types": [store.store_type], "is_active": True})
    enabled = create("store-plugins", {"store": store.pk, "plugin": plugin, "is_enabled": True, "settings": {"example": "value"}})
    assert console.get(prefix + f"store-plugins/{enabled}").json()["settings"] == {"example": "value"}
    setting = create("settings", {"store": store.pk, "group": "custom", "key": "example", "value": {"color": "green"}, "value_type": "json"})
    assert console.get(prefix + "memberships?store=" + str(store.pk)).json()["count"] == 1
    assert console.delete(prefix + f"settings/{setting}").status_code == 200
    assert console.delete(prefix + f"memberships/{member}").status_code == 200
    assert console.delete(prefix + f"roles/{role}").status_code == 200


def test_pagination_and_search(console):
    User.objects.bulk_create([User(phone=f"0935000{i:04d}", first_name="صفحه‌بندی") for i in range(23)])
    response = console.get("/api/v1/super-admin/management/users?q=صفحه‌بندی&page=2")
    assert response.status_code == 200
    assert response.json()["count"] == 23
    assert len(response.json()["items"]) == 3
    assert console.get("/admin/users/?q=صفحه‌بندی&page=2").status_code == 200
