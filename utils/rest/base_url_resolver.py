"""Resolve a service's base URL (and auth token URL) for a system + the environment chosen in the GUI."""
import os
from typing import Mapping, Optional

from utils.env_vars import EnvVar
from utils.rest.registry import RestService

NEW_SYSTEM = "new_system"
OLD_SYSTEM = "old_system"
DEFAULT_ENV = "default"
CUSTOM_ENV = "custom"
PRODUCTION_ENV = "production"
PTE_ENV = "pte"


class BaseUrlError(Exception):
    pass


def current_env(system_key: str) -> str:
    """The environment the run targets for a system.

    new_system: NEW_TARGET_ENVIRONMENT (default/dev/uat/stage/custom); unset means "default".
    old_system: "production" when TARGET_ENVIRONMENT is production, otherwise "pte" (the SOAP senders' rule).
    """
    if system_key == OLD_SYSTEM:
        return PRODUCTION_ENV if os.environ.get(EnvVar.TARGET_ENVIRONMENT) == PRODUCTION_ENV else PTE_ENV
    env = (os.environ.get(EnvVar.NEW_TARGET_ENVIRONMENT) or "").strip().lower()
    return env or DEFAULT_ENV


class BaseUrlResolver:

    def __init__(self, service: RestService):
        self.service = service

    def base_url(self, system_key: str, env: Optional[str] = None) -> str:
        env = env or current_env(system_key)
        if system_key == NEW_SYSTEM and env == CUSTOM_ENV:
            url = (os.environ.get(EnvVar.REST_CUSTOM_BASE_URL) or "").strip()
            if not url:
                raise BaseUrlError("2.0 environment is set to 'custom' but no REST custom base URL was provided")
            return url.rstrip("/")
        return self._lookup(self.service.base_urls, system_key, env, "base URL").rstrip("/")

    def token_url(self, token_urls: Mapping, system_key: str, env: Optional[str] = None) -> str:
        """Token endpoint for OAuth. With the 'custom' env, a "custom" entry is used when present, else "default"."""
        env = env or current_env(system_key)
        if env == CUSTOM_ENV and CUSTOM_ENV not in (token_urls.get(system_key) or {}):
            env = DEFAULT_ENV
        return self._lookup(token_urls, system_key, env, "token URL")

    def has_system(self, system_key: str) -> bool:
        return system_key in self.service.base_urls

    def _lookup(self, table: Mapping, system_key: str, env: str, what: str) -> str:
        envs = table.get(system_key)
        if not envs:
            label = "legacy (old_system)" if system_key == OLD_SYSTEM else system_key
            raise BaseUrlError(f"REST service '{self.service.name}' has no {label} {what} "
                               f"(defined in {self.service.source_file})")
        url = envs.get(env)
        # The legacy system only distinguishes production/pte; a single "default" entry serves both.
        if not url and system_key == OLD_SYSTEM:
            url = envs.get(DEFAULT_ENV)
        if not url:
            raise BaseUrlError(f"REST service '{self.service.name}' has no {what} for {system_key} environment "
                               f"'{env}'. Add it under {system_key}.{env} in {self.service.source_file}")
        return url
