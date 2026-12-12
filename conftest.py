"""Shared pytest fixtures."""

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clear_django_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def security_test_settings(settings):
    settings.RATE_LIMIT_ENABLED = False
    settings.NINJA_DEFAULT_THROTTLE_RATES = {
        "anon": "10000/min",
        "auth": "10000/min",
        "otp_send": "10000/min",
        "auth_refresh": "10000/min",
    }


@pytest.fixture(autouse=True)
def isolated_artifact_storage(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.PRIVATE_MEDIA_ROOT = tmp_path / "private_media"
    settings.BACKUP_ROOT = tmp_path / "backups"
    settings.BACKUP_OFFSITE_ROOT = ""


@pytest.fixture(autouse=True)
def no_external_payment_http(monkeypatch):
    import urllib.request
    def blocked(*args, **kwargs):
        raise AssertionError("Tests must explicitly mock external HTTP")
    monkeypatch.setattr(urllib.request, "urlopen", blocked)
