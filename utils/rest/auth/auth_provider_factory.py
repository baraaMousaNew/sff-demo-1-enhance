"""auth.type -> AuthProvider. A new scheme is a new class plus one entry in _BUILDERS."""
from typing import Callable, Dict

from utils.rest.auth.auth_provider import AuthError, AuthProvider
from utils.rest.auth.no_auth import NoAuth
from utils.rest.auth.oauth2_client_credentials import OAuth2ClientCredentials
from utils.rest.auth.static_headers_auth import StaticHeadersAuth
from utils.rest.base_url_resolver import BaseUrlResolver
from utils.rest.registry import RestService

_BUILDERS: Dict[str, Callable[[RestService, BaseUrlResolver], AuthProvider]] = {
    "none": lambda service, resolver: NoAuth(),
    "static_headers": lambda service, resolver: StaticHeadersAuth(service.auth.settings),
    "oauth2_client_credentials": lambda service, resolver: OAuth2ClientCredentials(
        service.auth.settings, token_url_for=resolver.token_url, verify=service.verify_tls, timeout=service.timeout),
}


def supported_auth_types():
    return tuple(_BUILDERS)


def create_auth_provider(service: RestService, resolver: BaseUrlResolver) -> AuthProvider:
    builder = _BUILDERS.get(service.auth.type)
    if builder is None:
        raise AuthError(f"REST service '{service.name}': unsupported auth type '{service.auth.type}' "
                        f"(supported: {', '.join(_BUILDERS)})")
    return builder(service, resolver)
