"""Independent, session-authenticated platform console."""
from functools import wraps
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.core.paginator import Paginator
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import User
from accounts.services.two_factor import TwoFactorService
from core.enums import AuditOutcome
from core.models import AuditLog, BackupJob
from core.services.audit import AuditService
from core.services.backup import BackupError, BackupService
from core.services.rate_limit import RateLimitExceeded, RateLimitService
from core.utils.request import get_client_ip
from dashboard.platform_forms import LoginForm, StructuredConfigForm
from dashboard.services.platform import PlatformService, PlatformValidationError, RESOURCES
from dashboard.services.super_admin import SuperAdminService
from tenants.models import Store

service = PlatformService()
NAV = [("", "داشبورد"), *((key, spec.title) for key, spec in RESOURCES.items() if key not in ("store-plugins", "settings")), ("backups", "پشتیبان‌گیری"), ("audit", "لاگ ممیزی"), ("docs", "مستندات")]


def superuser_required(view):
    @wraps(view)
    @never_cache
    def wrapped(request, *args, **kwargs):
        if not (request.user.is_authenticated and request.user.is_active and request.user.is_superuser):
            return redirect(reverse("platform:login") + "?" + urlencode({"next": request.get_full_path()}))
        return view(request, *args, **kwargs)
    return wrapped


def context(page_title, active="", **extra):
    return {"page_title": page_title, "active_nav": active, "platform_nav": NAV, **extra}


@never_cache
@require_http_methods(["GET", "POST"])
def login_view(request):
    next_url = request.POST.get("next", request.GET.get("next", "/admin/"))
    if not (next_url.startswith("/admin/") and url_has_allowed_host_and_scheme(next_url, {request.get_host()}, require_https=request.is_secure())):
        next_url = "/admin/"
    if request.user.is_authenticated and request.user.is_active and request.user.is_superuser:
        return redirect(next_url)
    form = LoginForm(request.POST or None)
    status = 200
    if request.method == "POST" and form.is_valid():
        ip = get_client_ip(request) or "unknown"
        identifier = sha256(f'{ip}:{form.cleaned_data["username"]}'.encode()).hexdigest()
        try:
            limiter = RateLimitService()
            limiter.hit("platform-login-ip", ip, limit=30, window_seconds=300)
            limiter.hit("platform-login-account", identifier, limit=5, window_seconds=300)
            user = authenticate(request, username=form.cleaned_data["username"], password=form.cleaned_data["password"])
            if not user or not user.is_active or not user.is_superuser:
                form.add_error(None, "شماره موبایل یا رمز عبور نادرست است یا دسترسی ندارید.")
            elif TwoFactorService().requires_2fa(user, None) and not TwoFactorService().verify_code(user, form.cleaned_data["code"]):
                form.add_error("code", "کد دومرحله‌ای معتبر یا کد بازیابی را وارد کنید.")
            else:
                login(request, user)
                limiter.reset("platform-login-account", identifier)
                AuditService().log("login", request=request, user=user, resource_type="platform")
                return redirect(next_url)
        except RateLimitExceeded:
            form.add_error(None, "تلاش‌های ورود بیش از حد مجاز است. پنج دقیقه دیگر تلاش کنید.")
            status = 429
        AuditService().log("login", request=request, outcome=AuditOutcome.FAILURE, resource_type="platform")
    response = render(request, "platform/login.html", {"form": form, "next": next_url}, status=status)
    if status == 429:
        response["Retry-After"] = "300"
    return response


@require_POST
@superuser_required
def logout_view(request):
    AuditService().log("logout", request=request, user=request.user, resource_type="platform")
    logout(request)
    return redirect("platform:login")


@superuser_required
@require_http_methods(["GET"])
def dashboard(request):
    stats = SuperAdminService().get_dashboard_stats()
    labels = {"total_stores": "کل فروشگاه‌ها", "active_stores": "فروشگاه فعال", "inactive_stores": "فروشگاه غیرفعال", "total_domains": "دامنه‌ها", "total_themes": "تم‌های فعال", "total_plugins": "افزونه‌های فعال"}
    return render(request, "platform/dashboard.html", context("داشبورد پلتفرم", cards=[(labels[k], v) for k, v in stats.items()], recent=Store.objects.order_by("-created_at")[:6]))


def _spec(resource):
    if resource not in RESOURCES:
        raise Http404("بخش یافت نشد")
    return RESOURCES[resource]


def _check_ids(params, *names):
    for name in names:
        if params.get(name) and (not str(params[name]).isascii() or not str(params[name]).isdigit()):
            raise Http404("شناسه نامعتبر است")


def _display(obj, name):
    value = getattr(obj, name)
    if isinstance(value, bool):
        return "بله" if value else "خیر"
    display = getattr(obj, f"get_{name}_display", None)
    return display() if display else str(value or "—")


def _headers(spec):
    return ["نام" if name == "full_name" else spec.model._meta.get_field(name).verbose_name for name in spec.columns]


@superuser_required
@require_http_methods(["GET"])
def resource_list(request, resource, store=None):
    spec = _spec(resource)
    params = request.GET.copy()
    _check_ids(params, "store")
    if store:
        params["store"] = str(store.pk)
    page = service.list(resource, params)
    rows = [{"obj": obj, "cells": [_display(obj, name) for name in spec.columns]} for obj in page]
    query = params.copy()
    query.pop("page", None)
    return render(request, "platform/list.html", context(spec.title, "stores" if store else resource, resource=resource, spec=spec, headers=_headers(spec), rows=rows, page=page, query=query.urlencode(), store=store, stores=Store.objects.all() if "store" in spec.form.base_fields else None, filter_fields=[(n, spec.form.base_fields[n]) for n in ("status", "is_active", "scope") if n in spec.form.base_fields]))


def _errors(form, exc):
    for name, errors in exc.errors.items():
        for error in errors:
            form.add_error(name if name in form.fields else None, error["message"])


def config_sections(form):
    groups = [
        ("ظاهر و نشان‌های اعتماد", ("theme_", "trust_")),
        ("اطلاعات تماس", ("contact_",)),
        ("سئو و تأیید گوگل", ("seo_",)),
        ("مالیات", ("tax_",)),
        ("پرداخت و درگاه‌ها", ("payment_", "zarinpal_", "idpay_", "mellat_", "pasargad_", "sina_")),
        ("ارسال و تعرفه‌ها", ("shipping_", "ship_",)),
        ("فضای ذخیره‌سازی", ("storage_",)),
        ("اعلان‌ها و پیامک", ("sms_", "notifications_")),
        ("هدر و فوتر", ("layout_",)),
    ]
    sections, seen = [], set()
    for title, prefixes in groups:
        fields = [form[name] for name in form.fields if name.startswith(prefixes)]
        seen.update(field.name for field in fields)
        if fields:
            sections.append((title, fields))
    remaining = [form[name] for name in form.fields if name not in seen]
    if remaining:
        sections.append(("سایر تنظیمات", remaining))
    return sections


@superuser_required
@require_http_methods(["GET", "POST"])
def resource_edit(request, resource, pk=None):
    spec = _spec(resource)
    obj = get_object_or_404(spec.model, pk=pk) if pk else None
    initial = {}
    if request.GET.get("store") and "store" in spec.form.base_fields:
        initial["store"] = get_object_or_404(Store, pk=request.GET["store"])
    form = service.form(resource, request.POST if request.method == "POST" else None, instance=obj, initial=initial)
    if request.method == "POST":
        try:
            obj = service.save(resource, form, request)
            if resource == "users" and obj.pk == request.user.pk and form.cleaned_data.get("password"):
                update_session_auth_hash(request, obj)
            messages.success(request, "تغییرات ذخیره شد.")
            if resource == "stores":
                return redirect("platform:store-detail", pk=obj.pk)
            target = reverse("platform:list", args=[resource])
            if getattr(obj, "store_id", None):
                target += "?" + urlencode({"store": obj.store_id})
            return redirect(target)
        except PlatformValidationError as exc:
            # is_valid() already populated normal field errors.
            if not form.errors:
                _errors(form, exc)
    related_store = obj if resource == "stores" else (getattr(obj, "store", None) if obj else initial.get("store"))
    return render(request, "platform/form.html", context(("ویرایش " if pk else "ایجاد ") + spec.title, "stores" if related_store else resource, form=form, resource=resource, obj=obj, store=related_store))


@superuser_required
@require_http_methods(["GET", "POST"])
def resource_delete(request, resource, pk):
    spec = _spec(resource)
    obj = get_object_or_404(spec.model, pk=pk)
    error = ""
    if request.method == "POST":
        try:
            service.delete(resource, pk, request)
            messages.success(request, "عملیات انجام شد.")
            return redirect("platform:list", resource=resource)
        except PlatformValidationError as exc:
            error = " ".join(e["message"] for errors in exc.errors.values() for e in errors)
    return render(request, "platform/delete.html", context("غیرفعال‌سازی فروشگاه" if resource == "stores" else "حذف", resource, obj=obj, error=error))


@superuser_required
@require_http_methods(["GET", "POST"])
def store_detail(request, pk):
    store = get_object_or_404(Store, pk=pk)
    tab = request.GET.get("tab", "overview")
    if tab in ("domains", "memberships", "store-plugins", "settings"):
        if request.method != "GET":
            from django.http import HttpResponseNotAllowed
            return HttpResponseNotAllowed(["GET"])
        return resource_list(request, tab, store=store)
    if tab == "config":
        form = StructuredConfigForm(request.POST if request.method == "POST" else None, instance=store)
        if request.method == "POST":
            try:
                service.save_config(store, request.POST, request)
                messages.success(request, "تنظیمات ذخیره شد.")
                return redirect(reverse("platform:store-detail", args=[pk]) + "?tab=config")
            except PlatformValidationError:
                form.is_valid()
        return render(request, "platform/form.html", context("تنظیمات فروشگاه", "stores", form=form, store=store, config=True, sections=config_sections(form)))
    if tab != "overview":
        raise Http404
    return render(request, "platform/store.html", context(store.name, "stores", store=store))


@superuser_required
@require_http_methods(["GET", "POST"])
def backups(request):
    if request.method == "POST":
        try:
            job = BackupService().create_platform_backup()
            service.audit(request, "platform-backup", job.pk)
            messages.success(request, "پشتیبان پلتفرم ساخته شد.")
        except BackupError:
            messages.error(request, "ساخت پشتیبان ناموفق بود. وضعیت سرویس پشتیبان‌گیری را بررسی کنید.")
        return redirect("platform:backups")
    _check_ids(request.GET, "store_id")
    jobs = BackupJob.objects.select_related("store").order_by("-created_at")
    for name in ("store_id", "status", "scope"):
        value = request.GET.get(name)
        if value:
            jobs = jobs.filter(**{name: value})
    return render(request, "platform/backups.html", context("پشتیبان‌گیری", "backups", page=Paginator(jobs, 20).get_page(request.GET.get("page")), stores=Store.objects.all()))


@superuser_required
@require_http_methods(["GET"])
def backup_download(request, pk):
    job = get_object_or_404(BackupJob, pk=pk, status="completed")
    path = Path(job.file_path)
    if not job.file_path or not path.is_file():
        raise Http404("فایل پشتیبان موجود نیست")
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


@superuser_required
@require_http_methods(["GET"])
def audit(request):
    _check_ids(request.GET, "store_id", "user_id")
    qs = AuditLog.objects.select_related("user", "store").order_by("-created_at")
    for name in ("store_id", "user_id", "action", "outcome"):
        value = request.GET.get(name)
        if value:
            qs = qs.filter(**{name: value})
    return render(request, "platform/audit.html", context("لاگ ممیزی", "audit", page=Paginator(qs, 20).get_page(request.GET.get("page")), stores=Store.objects.all(), actions=AuditLog.objects.values_list("action", flat=True).distinct().order_by("action")))


@superuser_required
@require_http_methods(["GET"])
def docs(request, slug=None):
    from core.docs_data import DOC_PAGES
    from tenants.services.advanced_settings import copyable_snippet_categories, list_copyable_snippets
    meta = next((item for item in DOC_PAGES if item["slug"] == slug), None)
    if slug and not meta:
        raise Http404
    snippets = list_copyable_snippets() if slug == "json-templates" else []
    template = "json_templates" if slug == "json-templates" else slug or "index"
    return render(request, f"platform/docs/{template}.html", context(meta["title"] if meta else "مستندات", "docs", title=meta["title"] if meta else "مستندات", doc=meta, doc_pages=DOC_PAGES, active_doc_slug=slug, docs_index_url=reverse("platform:docs"), setting_snippets=snippets, setting_snippet_categories=copyable_snippet_categories(snippets)))
