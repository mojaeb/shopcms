"""Validated platform management endpoints (session or bearer authentication)."""
from django.shortcuts import get_object_or_404
from ninja import Router, Schema
from ninja.errors import HttpError

from core.models import AuditLog, BackupJob
from dashboard.authentication import super_admin_auth
from dashboard.platform_forms import StructuredConfigForm
from dashboard.services.platform import PlatformService, PlatformValidationError, RESOURCES, serialize
from tenants.models import Store

router = Router(auth=super_admin_auth)
service = PlatformService()


class FieldsPayload(Schema):
    fields: dict


def _resource(resource):
    if resource not in RESOURCES:
        raise HttpError(404, "بخش یافت نشد")
    return RESOURCES[resource]


def _save(request, resource, fields, obj=None):
    _resource(resource)
    data = serialize(resource, obj) if obj else {}
    data.update(fields)
    try:
        return serialize(resource, service.save(resource, service.form(resource, data=data, instance=obj), request))
    except PlatformValidationError as exc:
        return 422, {"errors": exc.errors}


@router.get("/management/{resource}")
def list_resource(request, resource: str, q: str = "", page: int = 1, store: int | None = None, status: str = "", is_active: str = "", scope: str = ""):
    _resource(resource)
    result = service.list(resource, {"q": q, "page": page, "store": store, "status": status, "is_active": is_active, "scope": scope})
    return {"items": [serialize(resource, item) for item in result], "count": result.paginator.count, "page": result.number, "pages": result.paginator.num_pages}


@router.get("/management/{resource}/{pk}")
def get_resource(request, resource: str, pk: int):
    return serialize(resource, get_object_or_404(_resource(resource).model, pk=pk))


@router.post("/management/{resource}", response={200: dict, 422: dict})
def create_resource(request, resource: str, payload: FieldsPayload):
    return _save(request, resource, payload.fields)


@router.put("/management/{resource}/{pk}", response={200: dict, 422: dict})
def update_resource(request, resource: str, pk: int, payload: FieldsPayload):
    obj = get_object_or_404(_resource(resource).model, pk=pk)
    return _save(request, resource, payload.fields, obj)


@router.delete("/management/{resource}/{pk}", response={200: dict, 422: dict})
def delete_resource(request, resource: str, pk: int):
    _resource(resource)
    try:
        service.delete(resource, pk, request)
    except PlatformValidationError as exc:
        return 422, {"errors": exc.errors}
    return {"detail": "عملیات انجام شد"}


def config_values(store):
    form = StructuredConfigForm(instance=store)
    return {name: field.value() for name, field in ((name, form[name]) for name in form.fields)}


@router.get("/stores/{store_id}/config")
def get_config(request, store_id: int):
    return {"fields": config_values(get_object_or_404(Store, pk=store_id))}


@router.put("/stores/{store_id}/config", response={200: dict, 422: dict})
def update_config(request, store_id: int, payload: FieldsPayload):
    store = get_object_or_404(Store, pk=store_id)
    data = config_values(store)
    data.update(payload.fields)
    try:
        service.save_config(store, data, request)
    except PlatformValidationError as exc:
        return 422, {"errors": exc.errors}
    return {"detail": "تنظیمات ذخیره شد"}


@router.get("/audit")
def audit_list(request, store: int | None = None, user: int | None = None, action: str = "", outcome: str = "", page: int = 1):
    from django.core.paginator import Paginator
    qs = AuditLog.objects.order_by("-created_at")
    for name, value in {"store_id": store, "user_id": user, "action": action, "outcome": outcome}.items():
        if value not in (None, ""):
            qs = qs.filter(**{name: value})
    result = Paginator(qs, 20).get_page(page)
    # Metadata is deliberately excluded: older logs may contain secrets.
    return {"items": list(result.object_list.values("id", "store_id", "user_id", "action", "outcome", "resource_type", "resource_id", "ip_address", "created_at")), "count": result.paginator.count, "page": result.number, "pages": result.paginator.num_pages}


@router.get("/backup-jobs")
def backup_jobs(request, store: int | None = None, status: str = "", page: int = 1):
    from django.core.paginator import Paginator
    qs = BackupJob.objects.order_by("-created_at")
    if store:
        qs = qs.filter(store_id=store)
    if status:
        qs = qs.filter(status=status)
    result = Paginator(qs, 20).get_page(page)
    return {"items": list(result.object_list.values("id", "store_id", "scope", "status", "file_size", "created_at", "completed_at")), "count": result.paginator.count, "page": result.number, "pages": result.paginator.num_pages}
