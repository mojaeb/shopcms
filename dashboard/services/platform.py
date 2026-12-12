"""Platform operations shared by HTML views and JSON endpoints."""
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.forms.models import model_to_dict
from django.shortcuts import get_object_or_404

from accounts.models import User
from core.services.audit import AuditService
from dashboard import platform_forms as forms
from tenants.models import Plugin, Store, Theme
from tenants.services.cache import StoreCacheService


@dataclass(frozen=True)
class Resource:
    title: str
    form: type
    columns: tuple
    search: tuple
    deletable: bool = False

    @property
    def model(self):
        return self.form._meta.model


RESOURCES = {
    "stores": Resource("فروشگاه‌ها", forms.StoreForm, ("name", "slug", "status", "store_type"), ("name", "slug")),
    "users": Resource("کاربران", forms.UserForm, ("phone", "full_name", "is_active", "is_superuser"), ("phone", "first_name", "last_name", "email")),
    "memberships": Resource("مدیرها و عضویت‌ها", forms.MembershipForm, ("user", "store", "role", "status", "is_primary"), ("user__phone", "store__name"), True),
    "roles": Resource("نقش‌ها", forms.RoleForm, ("name", "codename", "scope", "is_system"), ("name", "codename"), True),
    "permissions": Resource("دسترسی‌ها", forms.PermissionForm, ("name", "codename", "group"), ("name", "codename", "group"), True),
    "domains": Resource("دامنه‌ها", forms.DomainForm, ("domain", "store", "is_primary", "is_active"), ("domain", "store__name"), True),
    "themes": Resource("تم‌ها", forms.ThemeForm, ("name", "slug", "is_active", "is_default"), ("name", "slug")),
    "plugins": Resource("افزونه‌ها", forms.PluginForm, ("name", "codename", "is_active"), ("name", "codename")),
    "store-plugins": Resource("افزونه‌های فروشگاه", forms.StorePluginForm, ("store", "plugin", "is_enabled"), ("store__name", "plugin__name")),
    "settings": Resource("تنظیمات پیشرفته", forms.SettingForm, ("store", "group", "key", "description"), ("store__name", "group", "key"), True),
}


class PlatformValidationError(Exception):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("اطلاعات واردشده معتبر نیست.")


def serialize(key, obj):
    spec = RESOURCES[key]
    data = model_to_dict(obj, fields=spec.form._meta.fields)
    data["id"] = obj.pk
    for name, value in list(data.items()):
        if isinstance(value, list):
            data[name] = [getattr(item, "pk", item) for item in value]
    return data


class PlatformService:
    def list(self, key, params):
        spec = RESOURCES[key]
        qs = spec.model.objects.all().order_by("-pk")
        if params.get("q"):
            query = Q()
            for field in spec.search:
                query |= Q(**{f"{field}__icontains": params["q"]})
            qs = qs.filter(query)
        if params.get("store") and "store" in spec.form.base_fields:
            qs = qs.filter(store_id=params["store"])
        if key == "settings":
            from tenants.services.store_config import STRUCTURED_ADMIN_SETTING_KEYS
            query = Q()
            for group, setting_key in STRUCTURED_ADMIN_SETTING_KEYS:
                query |= Q(group=group, key=setting_key)
            qs = qs.exclude(query)
        for name in ("status", "is_active", "scope"):
            value = params.get(name)
            if value not in (None, "") and name in spec.form.base_fields:
                qs = qs.filter(**{name: value in ("true", "1", True) if name == "is_active" else value})
        return Paginator(qs, 20).get_page(params.get("page", 1))

    def form(self, key, data=None, instance=None, initial=None):
        return RESOURCES[key].form(data=data, instance=instance, initial=initial)

    @transaction.atomic
    def save(self, key, form, request=None):
        if not form.is_valid():
            raise PlatformValidationError(form.errors.get_json_data())
        # Serialize user administration, including concurrent demotions.
        if key == "users":
            list(User.objects.select_for_update().filter(is_superuser=True).order_by("pk"))
            if form.instance.pk:
                old = User.objects.get(pk=form.instance.pk)
                if old.is_active and old.is_superuser and not (form.cleaned_data["is_active"] and form.cleaned_data["is_superuser"]):
                    if not User.objects.filter(is_active=True, is_superuser=True).exclude(pk=old.pk).exists():
                        raise PlatformValidationError({"__all__": [{"message": "آخرین سوپرادمین فعال قابل غیرفعال‌سازی نیست."}]})
        try:
            is_new = not form.instance.pk
            obj = form.save(commit=False)
            if key == "users":
                password = form.cleaned_data.get("password")
                if password:
                    obj.set_password(password)
                elif not obj.pk:
                    obj.set_unusable_password()
            old_store_id = None
            old_domain = None
            if obj.pk and hasattr(obj, "store_id"):
                old = type(obj).objects.get(pk=obj.pk)
                old_store_id = old.store_id
                old_domain = getattr(old, "domain", None)
            obj.save()
            form.save_m2m()
            if key == "stores" and is_new:
                from plugins.services.plugin import PluginService
                PluginService().install_defaults(obj)
            self.invalidate(obj, old_store_id)
            if old_domain:
                StoreCacheService().invalidate_domain(old_domain)
        except (IntegrityError, ValidationError, ValueError) as exc:
            raise PlatformValidationError({"__all__": [{"message": "اطلاعات تکراری یا نامعتبر است."}]}) from exc
        self.audit(request, key, obj.pk, obj if isinstance(obj, Store) else getattr(obj, "store", None))
        return obj

    @transaction.atomic
    def save_config(self, store, data, request=None):
        form = forms.StructuredConfigForm(data, instance=store)
        if not form.is_valid():
            raise PlatformValidationError(form.errors.get_json_data())
        form.save_related_config()
        StoreCacheService().invalidate_store(store)
        self.audit(request, "store-config", store.pk, store)
        return form

    @transaction.atomic
    def delete(self, key, pk, request=None):
        spec = RESOURCES[key]
        obj = get_object_or_404(spec.model, pk=pk)
        if key == "stores":
            obj.status = "inactive"
            obj.save(update_fields=["status", "updated_at"])
        elif not spec.deletable or (key == "roles" and obj.is_system):
            raise PlatformValidationError({"__all__": [{"message": "این مورد قابل حذف نیست؛ وضعیت آن را تغییر دهید."}]})
        elif key == "settings" and (obj.group, obj.key) in forms.STRUCTURED_ADMIN_SETTING_KEYS:
            raise PlatformValidationError({"__all__": [{"message": "کلید ساختاریافته را از فرم تنظیمات ویرایش کنید."}]})
        else:
            from django.db.models.deletion import ProtectedError
            try:
                self.invalidate(obj)
                if key == "domains":
                    StoreCacheService().invalidate_domain(obj.domain)
                obj.delete()
            except ProtectedError as exc:
                raise PlatformValidationError({"__all__": [{"message": "این مورد در حال استفاده است."}]}) from exc
        self.invalidate(obj)
        self.audit(request, key, pk, getattr(obj, "store", None), operation="delete")

    def invalidate(self, obj, old_store_id=None):
        cache = StoreCacheService()
        if isinstance(obj, Store):
            cache.invalidate_store(obj)
        else:
            ids = {old_store_id, getattr(obj, "store_id", None)} - {None}
            if isinstance(obj, (Theme, Plugin)):
                # Defaults and catalog availability can affect any storefront.
                ids.update(Store.objects.values_list("id", flat=True))
            for store in Store.objects.filter(pk__in=ids):
                cache.invalidate_store(store)

    def audit(self, request, resource, pk, store=None, operation="save"):
        AuditService().log("platform_change", request=request, user=getattr(request, "user", None) if request and request.user.is_authenticated else getattr(request, "auth", None), store=store, resource_type=resource, resource_id=str(pk), metadata={"operation": operation})
