from pathlib import Path
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.services.backup import BackupError, BackupService, RestoreService
from files.services.file import FileService
from files.storage.private import private_storage
from .test_backup import store, sample_product

pytestmark = pytest.mark.django_db


def test_offsite_copy_contains_private_files_and_restores_to_separate_storage(store, sample_product, settings, tmp_path):
    offsite = tmp_path / "remote"
    offsite.mkdir()
    settings.BACKUP_OFFSITE_ROOT = str(offsite)
    media = FileService().upload(store, SimpleUploadedFile("paid.txt", b"purchased content", "text/plain"), is_public=False)
    job = BackupService().create_store_backup(store)
    remote = offsite / Path(job.file_path).relative_to(settings.BACKUP_ROOT)
    assert remote.read_bytes() == Path(job.file_path).read_bytes()
    # Restore the remote archive into fresh public/private storage, not the source folders.
    settings.MEDIA_ROOT = tmp_path / "recovery" / "media"
    settings.PRIVATE_MEDIA_ROOT = tmp_path / "recovery" / "private"
    summary = RestoreService().restore_store_backup(store, remote, confirm_slug=store.slug)
    assert summary["media_files"] == 1
    with private_storage().open(media.storage_path) as recovered:
        assert recovered.read() == b"purchased content"


def test_required_offsite_destination_fails_closed(store, settings):
    settings.BACKUP_OFFSITE_REQUIRED = True
    with pytest.raises(BackupError, match="BACKUP_OFFSITE_ROOT"):
        BackupService().create_store_backup(store)


def test_store_archive_restores_in_separate_database(store, sample_product, settings, tmp_path):
    """A real recovery process must not reuse the source database or media roots."""
    import os
    import subprocess
    import sys
    from django.core import serializers
    from tenants.models import Theme, Plugin

    media = FileService().upload(store, SimpleUploadedFile("private.txt", b"recovery drill", "text/plain"), is_public=False)
    job = BackupService().create_store_backup(store)
    parents = tmp_path / "platform-parents.json"
    parents.write_text(serializers.serialize("json", [*Theme.objects.all(), *Plugin.objects.all(), store]), encoding="utf-8")
    destination = tmp_path / "isolated-recovery.sqlite3"
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.test",
           "DATABASE_URL": "sqlite:///" + destination.as_posix(), "SECRET_KEY": "isolated-recovery-test"}
    script = '''
import sys, django
django.setup()
from django.conf import settings
from django.core.management import call_command
from pathlib import Path
from core.services.backup import RestoreService
from tenants.models import Store
from products.models import Product
from files.storage.private import private_storage
settings.MEDIA_ROOT = Path(sys.argv[3]) / "public"
settings.PRIVATE_MEDIA_ROOT = Path(sys.argv[3]) / "private"
call_command("migrate", verbosity=0)
call_command("loaddata", sys.argv[1], verbosity=0)
store = Store.objects.get(slug="backup-shop")
RestoreService().restore_store_backup(store, sys.argv[2], confirm_slug=store.slug)
assert Product.objects.filter(store=store, slug="backup-product").exists()
with private_storage().open(sys.argv[4]) as f:
    assert f.read() == b"recovery drill"
print("Isolated database and private media recovery passed")
'''
    result = subprocess.run([sys.executable, "-c", script, str(parents), job.file_path,
                             str(tmp_path / "isolated-storage"), media.storage_path],
                            env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert destination.exists()
