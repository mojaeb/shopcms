"""Private files never live below MEDIA_ROOT or receive a public URL."""

from django.conf import settings
from django.core.files.storage import FileSystemStorage, default_storage
from django.db import transaction


def private_storage():
    from pathlib import Path
    private_root = Path(settings.PRIVATE_MEDIA_ROOT).resolve()
    public_root = Path(settings.MEDIA_ROOT).resolve()
    if private_root == public_root or public_root in private_root.parents:
        raise ValueError("Private media must be outside public MEDIA_ROOT")
    return FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT, base_url=None)


@transaction.atomic
def make_private(media):
    if media.storage_driver != "local":
        raise ValueError("فایل فروشی باید در فضای خصوصی محلی ذخیره شود")
    storage = private_storage()
    if default_storage.exists(media.storage_path):
        # A fresh private name avoids overwriting another asset during migration.
        with default_storage.open(media.storage_path, "rb") as source:
            new_path = storage.save(media.storage_path, source)
        old_path = media.storage_path
        transaction.on_commit(lambda: default_storage.delete(old_path))
        media.storage_path = new_path
    elif not storage.exists(media.storage_path):
        raise ValueError("فایل برای انتقال به فضای خصوصی یافت نشد")
    media.is_public = False
    media.url = ""
    media.save(update_fields=["is_public", "url", "storage_path", "updated_at"])
    for thumb in media.thumbnails.all():
        path = thumb.storage_path
        transaction.on_commit(lambda path=path: default_storage.delete(path))
    media.thumbnails.all().delete()
    return media
