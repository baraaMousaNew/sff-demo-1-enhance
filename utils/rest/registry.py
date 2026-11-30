"""REST transaction registry: loads resources/rest/*.json (one file per service) into typed, validated definitions.

The loader knows nothing about SOAP. The names it must not shadow (SOAP RequestsName values) and the non-REST step
names chains/flows may reference (the SOAP step catalog) are injected by the caller, see `rest_registry()`.
"""
import json
import os
import threading
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

DEFAULT_REGISTRY_DIR = os.path.join("resources", "rest")
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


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


@dataclass(frozen=True)
class RestTransactionDefinition:
    name: str                                       # as written in the registry (display name)
    service: RestService
    method: str
    path: str
    template: Optional[str]                         # absolute path of the JSON body template, or None
    prefix: str
    response_profile: ResponseProfile
    chain: Tuple[str, ...] = ()
    headers: Mapping = field(default_factory=dict)
    query: Mapping = field(default_factory=dict)
    captures: Mapping = field(default_factory=dict)  # variable name -> JSON path in the response


@dataclass(frozen=True)
class FlowDefinition:
    name: str
    steps: Tuple[str, ...]
    source_file: str


class RestRegistry:

    def __init__(self, services: Dict[str, RestService], transactions: Dict[str, RestTransactionDefinition],
                 flows: Dict[str, FlowDefinition], external_steps: Iterable[str] = ()):
        self._services = services
        self._transactions = transactions
        self._flows = flows
        self._external_steps = frozenset(normalize_name(n) for n in external_steps)

    # --- lookups -------------------------------------------------------------------------------------------------
    def has(self, name: str) -> bool:
        key = normalize_name(name)
        return key in self._transactions or key in self._flows

    def is_transaction(self, name: str) -> bool:
        return normalize_name(name) in self._transactions

    def is_flow(self, name: str) -> bool:
        return normalize_name(name) in self._flows

    def get_transaction(self, name: str) -> RestTransactionDefinition:
        try:
            return self._transactions[normalize_name(name)]
        except KeyError:
            raise RestRegistryError(f"Unknown REST transaction '{name}'") from None

    def get_flow(self, name: str) -> FlowDefinition:
        try:
            return self._flows[normalize_name(name)]
        except KeyError:
            raise RestRegistryError(f"Unknown REST flow '{name}'") from None

    def services(self) -> List[RestService]:
        return list(self._services.values())

    def transaction_names(self) -> List[str]:
        return [t.name for t in self._transactions.values()]

    def flow_names(self) -> List[str]:
        return [f.name for f in self._flows.values()]

    # --- step resolution -----------------------------------------------------------------------------------------
    def resolve_steps(self, name: str) -> List[str]:
        """Ordered step names for a transaction or flow; the last one is the request under test.

        Every REST step brings its own chain (recursively). Non-REST (external) steps are returned as given.
        """
        if self.is_flow(name):
            steps = []
            for step in self.get_flow(name).steps:
                steps.extend(self._expand(step, ()))
            return steps
        if self.is_transaction(name):
            return self._expand(name, ())
        raise RestRegistryError(f"'{name}' is neither a REST transaction nor a REST flow")

    def _expand(self, name: str, visiting: Tuple[str, ...]) -> List[str]:
        key = normalize_name(name)
        if key in self._transactions:
            if key in visiting:
                raise RestRegistryError(f"Chain cycle: {' -> '.join(visiting + (key,))}")
            definition = self._transactions[key]
            steps = []
            for prerequisite in definition.chain:
                steps.extend(self._expand(prerequisite, visiting + (key,)))
            steps.append(definition.name)
            return steps
        if key in self._external_steps:
            return [name]
        raise RestRegistryError(f"Unknown step '{name}'")


# ---------------------------------------------------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------------------------------------------------
def load_registry(directory: str = DEFAULT_REGISTRY_DIR, base_dir: Optional[str] = None,
                  reserved_names: Iterable[str] = (), external_steps: Iterable[str] = ()) -> RestRegistry:
    """Load and validate every *.json file in `directory`.

    base_dir: folder template paths are relative to (defaults to the current directory, like xml_templates/).
    reserved_names: names a REST transaction/flow may not use (SOAP request names).
    external_steps: non-REST step names that chains and flows may reference (SOAP step catalog).
    """
    base_dir = base_dir or os.getcwd()
    reserved = {normalize_name(n) for n in reserved_names}
    external = {normalize_name(n) for n in external_steps}
    services: Dict[str, RestService] = {}
    transactions: Dict[str, RestTransactionDefinition] = {}
    flows: Dict[str, FlowDefinition] = {}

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
        for name, spec in (raw.get("transactions") or {}).items():
            key = normalize_name(name)
            _check_new_name(key, name, path, reserved, transactions, flows)
            transactions[key] = _parse_transaction(name, spec, service, path, base_dir)
        for name, spec in (raw.get("flows") or {}).items():
            key = normalize_name(name)
            _check_new_name(key, name, path, reserved, transactions, flows)
            flows[key] = _parse_flow(name, spec, path)

    registry = RestRegistry(services, transactions, flows, external)
    _validate_references(registry, transactions, flows, external)
    return registry


def _check_new_name(key, name, path, reserved, transactions, flows):
    if not key:
        raise RestRegistryError(f"{path}: empty transaction/flow name")
    if key in reserved:
        raise RestRegistryError(f"{path}: '{name}' collides with an existing SOAP request name")
    if key in transactions or key in flows:
        raise RestRegistryError(f"{path}: '{name}' is defined more than once")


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
    return RestService(
        name=name,
        source_file=path,
        base_urls=MappingProxyType({k: MappingProxyType(dict(v)) for k, v in base_urls.items()}),
        auth=auth,
        default_headers=MappingProxyType(dict(raw.get("default_headers") or {})),
        response_profiles=MappingProxyType(profiles),
        verify_tls=bool(raw.get("verify_tls", False)),
        timeout=float(raw.get("timeout", 30)),
    )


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


def _parse_transaction(name: str, spec: Mapping, service: RestService, path: str,
                       base_dir: str) -> RestTransactionDefinition:
    where = f"{path}: transactions.{name}"
    if not isinstance(spec, dict):
        raise RestRegistryError(f"{where} must be an object")
    method = str(_require(spec, "method", where)).upper()
    if method not in HTTP_METHODS:
        raise RestRegistryError(f"{where}: unsupported method '{method}' (use one of {', '.join(HTTP_METHODS)})")
    profile_name = _require(spec, "response_profile", where)
    if profile_name not in service.response_profiles:
        raise RestRegistryError(f"{where}: unknown response_profile '{profile_name}'")
    template = spec.get("template")
    if template:
        template = os.path.normpath(template if os.path.isabs(template) else os.path.join(base_dir, template))
        if not os.path.isfile(template):
            raise RestRegistryError(f"{where}: template file not found: {template}")
    captures = spec.get("captures") or {}
    if not isinstance(captures, dict):
        raise RestRegistryError(f"{where}: 'captures' must be an object (variable -> JSON path)")
    return RestTransactionDefinition(
        name=name.strip(),
        service=service,
        method=method,
        path=str(_require(spec, "path", where)),
        template=template or None,
        prefix=str(_require(spec, "prefix", where)),
        response_profile=service.response_profiles[profile_name],
        chain=_as_tuple(spec.get("chain")),
        headers=MappingProxyType(dict(spec.get("headers") or {})),
        query=MappingProxyType(dict(spec.get("query") or {})),
        captures=MappingProxyType(dict(captures)),
    )


def _parse_flow(name: str, spec: Mapping, path: str) -> FlowDefinition:
    where = f"{path}: flows.{name}"
    steps = _as_tuple((spec or {}).get("steps")) if isinstance(spec, dict) else ()
    if not steps:
        raise RestRegistryError(f"{where}: 'steps' must be a non-empty list")
    return FlowDefinition(name=name.strip(), steps=steps, source_file=path)


def _validate_references(registry: RestRegistry, transactions, flows, external):
    known = set(transactions) | external
    for definition in transactions.values():
        for step in definition.chain:
            if normalize_name(step) not in known:
                raise RestRegistryError(f"{definition.service.source_file}: transactions.{definition.name}: "
                                        f"unknown chain step '{step}'")
    for flow in flows.values():
        for step in flow.steps:
            if normalize_name(step) not in known:
                raise RestRegistryError(f"{flow.source_file}: flows.{flow.name}: unknown step '{step}'")
    for key in list(transactions) + list(flows):
        registry.resolve_steps(key)   # raises on cycles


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
                from utils.flow.soap_step_catalog import soap_step_names
                from utils.template_generator.requests_name_enums import RequestsName
                _registry = load_registry(reserved_names=[r.value for r in RequestsName],
                                          external_steps=soap_step_names())
    return _registry


def reset_rest_registry() -> None:
    """Forget the cached registry (tests / GUI reload)."""
    global _registry
    with _registry_lock:
        _registry = None
