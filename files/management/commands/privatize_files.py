from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from files.models import MediaFile
from files.storage.private import make_private


class Command(BaseCommand):
    help = "Move private media and digital product assets out of public media (idempotent)."

    def handle(self, **options):
        from digital.models import ProductDigitalAsset
        assets = ProductDigitalAsset.objects.values_list("media_file_id", flat=True)
        count = 0
        for pk in MediaFile.objects.filter(Q(is_public=False) | Q(pk__in=assets)).values_list("pk", flat=True):
            try:
                with transaction.atomic():
                    make_private(MediaFile.objects.select_for_update().get(pk=pk))
                count += 1
            except (ValueError, OSError) as exc:
                raise CommandError(f"Media #{pk}: {exc}") from exc
        self.stdout.write(self.style.SUCCESS(f"Protected {count} files"))
