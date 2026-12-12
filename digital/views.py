"""Secure file download view."""

from files.storage.private import private_storage
from django.http import FileResponse, Http404

from accounts.models import User
from accounts.services.jwt import JWTService
from digital.services.digital import DigitalError, DigitalService


def download_file(request, token: str):
    service = DigitalService()
    user = _optional_user(request)

    try:
        license_obj = service.validate_download(token)
    except DigitalError as exc:
        raise Http404(str(exc))

    if user and license_obj.user_id != user.id:
        raise Http404("دسترسی مجاز نیست")

    if license_obj.store_id != getattr(getattr(request, "store", None), "pk", None):
        raise Http404("مجوز متعلق به فروشگاه دیگری است")
    media = license_obj.media_file
    storage = private_storage()
    if media.is_public or not storage.exists(media.storage_path):
        raise Http404("فایل یافت نشد")

    file_handle = storage.open(media.storage_path, "rb")
    try:
        service.record_download(license_obj)
    except DigitalError as exc:
        file_handle.close()
        raise Http404(str(exc)) from exc
    response = FileResponse(file_handle, as_attachment=True, filename=media.original_name)
    response["Content-Type"] = media.mime_type or "application/octet-stream"
    return response


def _optional_user(request):
    auth_header = request.META.get("HTTP_AUTHORIZATION", "")
    if auth_header.startswith("Bearer "):
        payload = JWTService().verify_access_token(auth_header[7:])
        if payload:
            return User.objects.filter(pk=int(payload["sub"]), is_active=True).first()
    if getattr(request, "user", None) and request.user.is_authenticated:
        return request.user
    return None
