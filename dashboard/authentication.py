"""Super Admin authentication - requires superuser."""

from ninja.errors import HttpError
from ninja.security import HttpBearer
from ninja.security import SessionAuth

from accounts.models import User
from accounts.services.jwt import JWTService


class SuperAdminAuth(HttpBearer):
    """Authenticate super admin via JWT + is_superuser check."""

    def authenticate(self, request, token):
        payload = JWTService().verify_access_token(token)
        if not payload:
            return None

        try:
            user = User.objects.get(pk=int(payload["sub"]), is_active=True, is_superuser=True)
        except (User.DoesNotExist, KeyError, ValueError, TypeError):
            return None

        request.jwt_payload = payload
        return user


class SuperAdminSessionAuth(SessionAuth):
    """Ninja's cookie auth enforces CSRF before accepting a session."""

    def authenticate(self, request, key):
        user = request.user
        if user.is_authenticated and user.is_active and user.is_superuser:
            return user
        return None


# Try bearer first so existing API clients do not acquire a CSRF requirement.
super_admin_auth = [SuperAdminAuth(), SuperAdminSessionAuth()]
