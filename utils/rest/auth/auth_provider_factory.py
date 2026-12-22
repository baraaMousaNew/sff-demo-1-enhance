"""auth.type -> AuthProvider. A new scheme is a new class plus one entry in _BUILDERS."""
from dataclasses import dataclass
from typing import Callable, Dict, List, Tuple, Type

from utils.rest.auth.auth_provider import AuthError, AuthProvider
from utils.rest.auth.no_auth import NoAuth
from utils.rest.auth.oauth2_client_credentials import OAuth2ClientCredentials
from utils.rest.auth.static_headers_auth import StaticHeadersAuth
from utils.rest.base_url_resolver import BaseUrlResolver, service_environments
from utils.rest.registry import RestService

_BUILDERS: Dict[str, Callable[[RestService, BaseUrlResolver], AuthProvider]] = {
    "none": lambda service, resolver: NoAuth(),
    "static_headers": lambda service, resolver: StaticHeadersAuth(service.auth.settings),
    "oauth2_client_credentials": lambda service, resolver: OAuth2ClientCredentials(
        service.auth.settings, token_url_for=resolver.token_url, verify=service.verify_tls, timeout=service.timeout),
}


# auth.type -> class, for questions that don't need a live provider (which secrets does it read?)
_CLASSES: Dict[str, Type[AuthProvider]] = {
    "none": NoAuth,
    "static_headers": StaticHeadersAuth,
    "oauth2_client_credentials": OAuth2ClientCredentials,
}


@dataclass(frozen=True)
class RequiredSecret:
    service: str
    name: str
    environments: Tuple[str, ...] = ()     # where the service can run: each can have its own NAME@<env>


def required_secrets(registry=None) -> List[RequiredSecret]:
    """Every secret the loaded REST services read, in registry order (no duplicates per service), with the
    environments it can be set for separately."""
    if registry is None:
        from utils.rest.registry import rest_registry
        registry = rest_registry()
    result = []
    for service in registry.services():
        environments = tuple(service_environments(service))
        names = []
        for configured in [service] + service.all_variants():     # a variant can read its own secrets
            cls = _CLASSES.get(configured.auth.type)
            names += cls.secret_names(configured.auth.settings) if cls else []
        for name in dict.fromkeys(names):
            result.append(RequiredSecret(service.name, name, environments))
    return result


def supported_auth_types():
    return tuple(_BUILDERS)


def create_auth_provider(service: RestService, resolver: BaseUrlResolver) -> AuthProvider:
    builder = _BUILDERS.get(service.auth.type)
    if builder is None:
        raise AuthError(f"REST service '{service.name}': unsupported auth type '{service.auth.type}' "
                        f"(supported: {', '.join(_BUILDERS)})")
    return builder(service, resolver)
