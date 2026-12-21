"""Resolve a service's base URL (and auth token URL) for a system + the environment chosen in the GUI."""
import os
from typing import Mapping, Optional
from urllib.parse import urlsplit, urlunsplit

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


# The 2.0 test server is "test" in the GUI and "default" when NEW_TARGET_ENVIRONMENT is unset (command line).
TEST_ENV = "test"
_NEW_SYSTEM_ENV_ORDER = (TEST_ENV, "dev", "uat", "stage", CUSTOM_ENV)
_OLD_SYSTEM_ENVS = (PTE_ENV, PRODUCTION_ENV)


def secret_env(system_key: str, env: Optional[str] = None) -> str:
    """The environment name a secret is scoped to (NAME@<env>) for a request to system_key.

    Same as the URL's environment, except that "default" is called "test": both mean the 2.0 test server, so the
    GUI and the command line read the same NAME@test secret.
    """
    env = (env or current_env(system_key)).strip().lower()
    return TEST_ENV if system_key == NEW_SYSTEM and env == DEFAULT_ENV else env


def service_environments(service: RestService) -> list:
    """Environments a service can run against, as secret_env names (for the Secrets tab), in GUI order."""
    result = []
    new_envs = service.base_urls.get(NEW_SYSTEM)
    if new_envs:
        keys = {secret_env(NEW_SYSTEM, key) for key in new_envs} | {CUSTOM_ENV}
        result += [env for env in _NEW_SYSTEM_ENV_ORDER if env in keys] + \
                  sorted(keys - set(_NEW_SYSTEM_ENV_ORDER))
    old_envs = service.base_urls.get(OLD_SYSTEM)
    if old_envs:
        result += [env for env in _OLD_SYSTEM_ENVS if env in old_envs or DEFAULT_ENV in old_envs]
    return list(dict.fromkeys(result))


def _with_custom_host(url: str) -> str:
    """Swap url's scheme + host[:port] for those of the 2.0 custom URL (shared with SOAP), keeping url's path.

    e.g. custom "https://myhost/v3/webservices.asmx": "https://test/oauth2/token" -> "https://myhost/oauth2/token".
    """
    custom = urlsplit((os.environ.get(EnvVar.NEW_TARGET_URL) or "").strip())
    if not (custom.scheme and custom.netloc):
        raise BaseUrlError("2.0 environment is set to 'custom' but no valid custom URL was provided")
    return urlunsplit((custom.scheme, custom.netloc, urlsplit(url).path, "", ""))


class BaseUrlResolver:

    def __init__(self, service: RestService):
        self.service = service

    def base_url(self, system_key: str, env: Optional[str] = None) -> str:
        env = env or current_env(system_key)
        if system_key == NEW_SYSTEM and env == CUSTOM_ENV:
            return self._custom_base_url()
        return self._lookup(self.service.base_urls, system_key, env, "base URL").rstrip("/")

    def _custom_base_url(self) -> str:
        """e.g. custom "https://myhost/v3/webservices.asmx" + default "https://test/api/mdm" -> "https://myhost/api/mdm"."""
        default = self._lookup(self.service.base_urls, NEW_SYSTEM, DEFAULT_ENV, "base URL")
        return _with_custom_host(default).rstrip("/")

    def token_url(self, token_urls: Mapping, system_key: str, env: Optional[str] = None) -> str:
        """Token endpoint for OAuth.

        With the 'custom' env: an explicit "custom" entry is used as-is when present; otherwise the "default" token
        URL is moved to the custom 2.0 URL's host, keeping its path (the same rule as the API base URL).
        """
        env = env or current_env(system_key)
        if env == CUSTOM_ENV and CUSTOM_ENV not in (token_urls.get(system_key) or {}):
            return _with_custom_host(self._lookup(token_urls, system_key, DEFAULT_ENV, "token URL"))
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
