"""Plain Django forms shared by the platform UI and API."""
import re

from django import forms
from django.contrib.auth.password_validation import validate_password

from accounts.managers import UserManager
from accounts.models import Permission, Role, StoreMembership, User
from tenants.enums import StoreType
from tenants.forms import StoreConfigForm
from tenants.models import Domain, Plugin, Store, StorePlugin, StoreSetting, Theme
from tenants.services.store_config import STRUCTURED_ADMIN_SETTING_KEYS


class LoginForm(forms.Form):
    username = forms.CharField(label="شماره موبایل", widget=forms.TextInput(attrs={"dir": "ltr", "autocomplete": "username", "inputmode": "tel"}))
    password = forms.CharField(label="رمز عبور", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    code = forms.CharField(label="کد احراز هویت دومرحله‌ای", required=False, widget=forms.TextInput(attrs={"dir": "ltr", "autocomplete": "one-time-code"}))

    def clean_username(self):
        return UserManager.normalize_phone(self.cleaned_data["username"])


class UserForm(forms.ModelForm):
    password = forms.CharField(label="رمز عبور جدید", required=False, widget=forms.PasswordInput, help_text="خالی بگذارید تا رمز فعلی حفظ شود.")

    class Meta:
        model = User
        fields = ("phone", "first_name", "last_name", "email", "is_active", "is_staff", "is_superuser", "phone_verified")

    def clean_phone(self):
        phone = UserManager.normalize_phone(self.cleaned_data["phone"])
        if not re.fullmatch(r"09\d{9}", phone):
            raise forms.ValidationError("شماره موبایل معتبر وارد کنید.")
        return phone

    def clean_password(self):
        password = self.cleaned_data.get("password")
        if password:
            validate_password(password, self.instance)
        return password


class StoreForm(forms.ModelForm):
    class Meta:
        model = Store
        fields = ("name", "slug", "store_type", "status", "theme", "default_theme", "currency", "timezone", "language", "tax_enabled", "tax_percent", "origin_latitude", "origin_longitude")


class RoleForm(forms.ModelForm):
    class Meta:
        model = Role
        fields = ("name", "codename", "scope", "permissions", "description")

    def clean(self):
        data = super().clean()
        if self.instance.pk and self.instance.is_system:
            for name in ("codename", "scope"):
                if data.get(name) != getattr(self.instance, name):
                    self.add_error(name, "شناسه و محدودهٔ نقش سیستمی قابل تغییر نیست.")
        return data


class PermissionForm(forms.ModelForm):
    class Meta:
        model = Permission
        fields = ("name", "codename", "group", "description")


class MembershipForm(forms.ModelForm):
    class Meta:
        model = StoreMembership
        fields = ("store", "user", "role", "status", "is_primary")

    def clean_role(self):
        role = self.cleaned_data["role"]
        if role.scope != "store":
            raise forms.ValidationError("نقش عضویت باید در محدودهٔ فروشگاه باشد.")
        return role


class DomainForm(forms.ModelForm):
    class Meta:
        model = Domain
        fields = ("store", "domain", "is_primary", "ssl_enabled", "redirect_to_primary", "is_active")

    def clean_domain(self):
        domain = self.cleaned_data["domain"].strip().lower()
        if "://" in domain or "/" in domain or not re.fullmatch(r"[a-z0-9.-]+(?::\d+)?", domain):
            raise forms.ValidationError("نام دامنه را بدون پروتکل یا مسیر وارد کنید.")
        return domain


class ThemeForm(forms.ModelForm):
    class Meta:
        model = Theme
        fields = ("name", "slug", "directory", "description", "is_active", "is_default")

    def clean_directory(self):
        from pathlib import Path
        from django.conf import settings
        value = self.cleaned_data["directory"]
        root = (Path(settings.BASE_DIR) / "themes").resolve()
        target = (root / value).resolve()
        if target == root or not target.is_relative_to(root) or not target.is_dir():
            raise forms.ValidationError("پوشهٔ یک تم نصب‌شده در themes را وارد کنید.")
        return value


class PluginForm(forms.ModelForm):
    compatible_store_types = forms.MultipleChoiceField(label="انواع فروشگاه سازگار", choices=StoreType.choices, required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Plugin
        fields = ("codename", "name", "description", "compatible_store_types", "is_active")


class StorePluginForm(forms.ModelForm):
    class Meta:
        model = StorePlugin
        fields = ("store", "plugin", "is_enabled", "settings")

    def clean(self):
        data = super().clean()
        if data.get("store") and data.get("plugin") and not data["plugin"].is_compatible_with(data["store"].store_type):
            self.add_error("plugin", "افزونه با نوع فروشگاه سازگار نیست.")
        if "settings" in data and not isinstance(data["settings"], dict):
            self.add_error("settings", "تنظیمات باید یک آبجکت JSON باشد.")
        return data


class SettingForm(forms.ModelForm):
    class Meta:
        model = StoreSetting
        fields = ("store", "group", "key", "value", "value_type", "description")

    def clean(self):
        data = super().clean()
        if (data.get("group"), data.get("key")) in STRUCTURED_ADMIN_SETTING_KEYS:
            self.add_error("key", "این کلید را از فرم تنظیمات ساختاریافته ویرایش کنید.")
        return data


class StructuredConfigForm(StoreConfigForm):
    """One validated settings editor, independent of admin widgets."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in list(self.fields):
            if name in StoreForm.base_fields or name.startswith("store_manager_"):
                del self.fields[name]

