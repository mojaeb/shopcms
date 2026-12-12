from io import StringIO

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command

from digital.services.digital import DigitalService
from files.services.file import FileService
from files.storage.private import private_storage
from tenants.models import Domain, Store

from .test_digital import store, user, product, media_file, asset, order_with_item

pytestmark = pytest.mark.django_db


def test_private_upload_has_no_public_file_or_url(store):
    media = FileService().upload(store, SimpleUploadedFile("paid.txt", b"secret", "text/plain"), is_public=False)
    assert media.url == ""
    assert not default_storage.exists(media.storage_path)
    assert private_storage().exists(media.storage_path)


def test_attached_asset_cannot_bypass_license(client, store, product, media_file,
                                           order_with_item, django_capture_on_commit_callbacks):
    public_path = media_file.storage_path
    with django_capture_on_commit_callbacks(execute=True):
        DigitalService().attach_asset(store, product.pk, media_file.pk)
    media_file.refresh_from_db()
    assert not media_file.is_public
    assert media_file.url == ""
    assert not default_storage.exists(public_path)
    assert client.get(f"/media/{public_path}", HTTP_HOST="digital.local").status_code == 404
    license = DigitalService().issue_licenses_for_order(order_with_item)[0]
    assert client.get(f"/download/{license.token}/", HTTP_HOST="digital.local").status_code == 200
    other = Store.objects.create(name="Other shop", slug="other", status="active")
    Domain.objects.create(store=other, domain="other.local")
    assert client.get(f"/download/{license.token}/", HTTP_HOST="other.local").status_code == 404


def test_migration_command_is_idempotent(store, media_file, django_capture_on_commit_callbacks):
    media_file.is_public = False
    media_file.save()
    with django_capture_on_commit_callbacks(execute=True):
        call_command("privatize_files", stdout=StringIO())
    media_file.refresh_from_db()
    first_path = media_file.storage_path
    call_command("privatize_files", stdout=StringIO())
    media_file.refresh_from_db()
    assert media_file.storage_path == first_path
    assert private_storage().exists(first_path)


def test_visibility_update_moves_file_and_cannot_expose_sold_asset(store, product, media_file,
                                                                   django_capture_on_commit_callbacks):
    from files.services.file import FileError
    old_path = media_file.storage_path
    with django_capture_on_commit_callbacks(execute=True):
        FileService().update_file(store, media_file.pk, {"is_public": False})
    assert not default_storage.exists(old_path)
    media_file.refresh_from_db()
    assert private_storage().exists(media_file.storage_path)
    DigitalService().attach_asset(store, product.pk, media_file.pk)
    with pytest.raises(FileError):
        FileService().update_file(store, media_file.pk, {"is_public": True})
