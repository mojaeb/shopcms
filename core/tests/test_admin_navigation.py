"""The platform sidebar links only to the independent console."""
import pytest
from django.urls import resolve
from accounts.models import User
from dashboard.platform_views import NAV


def test_platform_navigation_is_independent():
    keys = [key for key, label in NAV]
    assert keys == ["", "stores", "users", "memberships", "roles", "permissions", "domains", "themes", "plugins", "backups", "audit", "docs"]
    for key in keys:
        path = "/admin/" + (key + "/" if key else "")
        assert resolve(path).namespace == "platform"


@pytest.mark.django_db
def test_sidebar_shows_platform_sections(client):
    user = User.objects.create_superuser(phone="09120008888", password="x")
    client.force_login(user)
    response = client.get("/admin/")
    assert response.status_code == 200
    for key, label in NAV:
        assert label.encode() in response.content
    assert b"/admin/accounts/user/" not in response.content
