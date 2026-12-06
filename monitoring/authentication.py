import hashlib

from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission

from monitoring.models import ApiKey


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


class ApiKeyAuthentication(BaseAuthentication):
    def authenticate(self, request):
        scheme, _, raw_key = request.headers.get("Authorization", "").partition(" ")
        if scheme != "Bearer" or not raw_key:
            return None
        try:
            api_key = ApiKey.objects.select_related("partner").get(key_hash=hash_api_key(raw_key))
        except ApiKey.DoesNotExist:
            raise AuthenticationFailed("Invalid API key.") from None
        return api_key.partner, api_key

    def authenticate_header(self, request):
        return "Bearer"


class HasApiKey(BasePermission):
    def has_permission(self, request, view):
        return request.auth is not None


class ApiKeyAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = ApiKeyAuthentication
    name = "ApiKey"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer"}
