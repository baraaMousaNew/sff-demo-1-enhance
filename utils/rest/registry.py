"""REST service settings: loads resources/rest/*.json (one file per service): base URLs, auth, default headers and
response profiles. The transactions themselves are ordinary request mappers / GetRequestTemplate entries / Send*
classes, like the SOAP ones (see utils/request_sender/send_mdm_request.py)."""
import json
import os
import threading
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Dict, List, Mapping, Optional, Tuple

DEFAULT_REGISTRY_DIR = os.path.join("resources", "rest")


class RestRegistryError(Exception):
    pass


def normalize_name(name: str) -> str:
    return (name or "").strip().lower()


@dataclass(frozen=True)
class ResponseProfile:
    name: str
    outcomes: Optional[str] = None                 # JSON path of the per-item results array
    outcomes_are_failures: bool = False            # True when the array only lists failed items
    success_field: Optional[str] = None
    success_values: Tuple[str, ...] = ()
    code_field: Optional[str] = None
    message_field: Optional[str] = None
    context_fields: Tuple[str, ...] = ()
    root_success_field: Optional[str] = None
    root_success_values: Tuple[str, ...] = ()
    interpreter: Optional[str] = None              # optional custom ResponseInterpreter key


@dataclass(frozen=True)
class AuthConfig:
    type: str
    settings: Mapping = field(default_factory=dict)  # the raw "auth" object


@dataclass(frozen=True)
class RestService:
    name: str
    source_file: str
    base_urls: Mapping                              # system key -> env -> URL
    auth: AuthConfig
    default_headers: Mapping
    response_profiles: Mapping                      # name -> ResponseProfile
    verify_tls: bool = False
    timeout: float = 30
    variants: Mapping = field(default_factory=dict)  # name -> the raw "variants" entry (see variant())
    token_errors_as_response: bool = False          # a failed token request is the response under test
    variant_name: Optional[str] = None              # set on a service returned by variant()

    def variant(self, name: str) -> "RestService":
        """This service as a test case can pick it (Test Data Rest.Variant=<name>), e.g. with another token scope,
        no token or extra headers. Same URLs and response profiles. A variant entry has:
          "auth":    settings merged over this service's auth (a null value removes a setting); with another
                     "type" it replaces the auth instead,
          "headers": headers added to default_headers,
          "token_errors_as_response": true to assert the token endpoint's error response instead of failing."""
        key = normalize_name(name)
        spec = self.variants.get(key)
        if spec is None:
            known = ", ".join(self.variants) or "(none)"
            raise RestRegistryError(f"REST service '{self.name}' has no variant '{name}'. Known variants: {known}")
        auth_override = dict(spec.get("auth") or {})
        base = dict(self.auth.settings)
        if auth_override.get("type") and normalize_name(auth_override["type"]) != self.auth.type:
            merged = auth_override
        else:
            merged = {**base, **auth_override}
        merged = {k: v for k, v in merged.items() if v is not None}
        auth = AuthConfig(type=normalize_name(merged.get("type") or self.auth.type),
                          settings=MappingProxyType(merged))
        headers = {**dict(self.default_headers), **dict(spec.get("headers") or {})}
        return replace(self, auth=auth, default_headers=MappingProxyType(headers),
                       token_errors_as_response=bool(spec.get("token_errors_as_response", False)),
                       variant_name=key, variants=MappingProxyType({}))

    def all_variants(self) -> List["RestService"]:
        return [self.variant(name) for name in self.variants]


class RestRegistry:

    def __init__(self, services: Dict[str, RestService]):
        self._services = services

    def get_service(self, name: str) -> RestService:
        try:
            return self._services[normalize_name(name)]
        except KeyError:
            raise RestRegistryError(f"Unknown REST service '{name}' (no resources/rest/*.json defines it)") from None

    def services(self) -> List[RestService]:
        return list(self._services.values())


# ---------------------------------------------------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------------------------------------------------
def load_registry(directory: str = DEFAULT_REGISTRY_DIR) -> RestRegistry:
    """Load and validate every *.json file in `directory` (one REST service each)."""
    services: Dict[str, RestService] = {}
    files = sorted(f for f in os.listdir(directory) if f.lower().endswith(".json")) if os.path.isdir(directory) else []
    for file_name in files:
        path = os.path.join(directory, file_name)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except json.JSONDecodeError as e:
            raise RestRegistryError(f"{path}: invalid JSON ({e})") from None
        service = _parse_service(raw, path)
        if service.name in services:
            raise RestRegistryError(f"{path}: service '{service.name}' is already defined in "
                                    f"{services[service.name].source_file}")
        services[service.name] = service
    return RestRegistry(services)


def _require(spec: Mapping, key: str, where: str):
    value = spec.get(key)
    if value in (None, ""):
        raise RestRegistryError(f"{where}: missing required field '{key}'")
    return value


def _parse_service(raw: Mapping, path: str) -> RestService:
    if not isinstance(raw, dict):
        raise RestRegistryError(f"{path}: the root must be an object")
    name = normalize_name(_require(raw, "service", path))
    base_urls = raw.get("base_urls") or {}
    if not isinstance(base_urls, dict) or not base_urls:
        raise RestRegistryError(f"{path}: 'base_urls' must be a non-empty object (system -> env -> URL)")
    for system_key, envs in base_urls.items():
        if not isinstance(envs, dict) or not envs:
            raise RestRegistryError(f"{path}: base_urls.{system_key} must be a non-empty object (env -> URL)")
    auth_raw = raw.get("auth") or {"type": "none"}
    auth = AuthConfig(type=normalize_name(_require(auth_raw, "type", f"{path}: auth")),
                      settings=MappingProxyType(dict(auth_raw)))
    profiles = {}
    for profile_name, spec in (raw.get("response_profiles") or {}).items():
        profiles[profile_name] = _parse_profile(profile_name, spec, path)
    variants = {}
    for variant_name, spec in (raw.get("variants") or {}).items():
        if not isinstance(spec, dict):
            raise RestRegistryError(f"{path}: variants.{variant_name} must be an object")
        unknown = set(spec) - {"auth", "headers", "token_errors_as_response", "description"}
        if unknown:
            raise RestRegistryError(f"{path}: variants.{variant_name} has unknown key(s) {', '.join(sorted(unknown))}"
                                    " (allowed: auth, headers, token_errors_as_response, description)")
        variants[normalize_name(variant_name)] = MappingProxyType(dict(spec))
    service = RestService(
        name=name,
        source_file=path,
        base_urls=MappingProxyType({k: MappingProxyType(dict(v)) for k, v in base_urls.items()}),
        auth=auth,
        default_headers=MappingProxyType(dict(raw.get("default_headers") or {})),
        response_profiles=MappingProxyType(profiles),
        verify_tls=bool(raw.get("verify_tls", False)),
        timeout=float(raw.get("timeout", 30)),
        variants=MappingProxyType(variants),
    )
    for variant in variants:
        service.variant(variant)                    # fail at load time on a variant without an auth type
    return service


def _as_tuple(value) -> Tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple)):
        return tuple(str(v) for v in value)
    return (str(value),)


def _parse_profile(name: str, spec: Mapping, path: str) -> ResponseProfile:
    where = f"{path}: response_profiles.{name}"
    if not isinstance(spec, dict):
        raise RestRegistryError(f"{where} must be an object")
    profile = ResponseProfile(
        name=name,
        outcomes=spec.get("outcomes"),
        outcomes_are_failures=bool(spec.get("outcomes_are_failures", False)),
        success_field=spec.get("success_field"),
        success_values=_as_tuple(spec.get("success_values")),
        code_field=spec.get("code_field"),
        message_field=spec.get("message_field"),
        context_fields=_as_tuple(spec.get("context_fields")),
        root_success_field=spec.get("root_success_field"),
        root_success_values=_as_tuple(spec.get("root_success_values")),
        interpreter=spec.get("interpreter"),
    )
    if profile.success_field and not profile.success_values:
        raise RestRegistryError(f"{where}: 'success_field' needs 'success_values'")
    if profile.root_success_field and not profile.root_success_values:
        raise RestRegistryError(f"{where}: 'root_success_field' needs 'root_success_values'")
    return profile


# ---------------------------------------------------------------------------------------------------------------------
# Process-wide registry used by the framework
# ---------------------------------------------------------------------------------------------------------------------
_registry: Optional[RestRegistry] = None
_registry_lock = threading.Lock()


def rest_registry() -> RestRegistry:
    """The framework registry, loaded once per process from resources/rest/."""
    global _registry
    if _registry is None:
        with _registry_lock:
            if _registry is None:
                _registry = load_registry()
    return _registry


def reset_rest_registry() -> None:
    """Forget the cached registry (tests / GUI reload)."""
    global _registry
    with _registry_lock:
        _registry = None
