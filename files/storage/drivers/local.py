"""Local filesystem storage driver."""

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from files.storage.base import StorageDriverBase
from files.storage.registry import register


@register
class LocalStorageDriver(StorageDriverBase):
    codename = "local"
    label = "Local"

    def __init__(self, private=False):
        from files.storage.private import private_storage
        self.private = private
        self.storage = private_storage() if private else default_storage

    def save(self, path: str, content: ContentFile) -> str:
        if self.storage.exists(path):
            self.storage.delete(path)
        return self.storage.save(path, content)

    def delete(self, path: str) -> None:
        if self.storage.exists(path):
            self.storage.delete(path)

    def url(self, path: str) -> str:
        return "" if self.private else self.storage.url(path)

    def exists(self, path: str) -> bool:
        return self.storage.exists(path)

    def validate_config(self, config: dict) -> None:
        if not getattr(settings, "MEDIA_ROOT", None):
            raise ValueError("MEDIA_ROOT is not configured")
