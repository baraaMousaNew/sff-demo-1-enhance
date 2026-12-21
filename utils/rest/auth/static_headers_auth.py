from typing import Mapping, Optional

from utils.rest.auth.auth_provider import AuthProvider, read_secret
from utils.rest.base_url_resolver import secret_env


class StaticHeadersAuth(AuthProvider):
    """Fixed headers from config ("headers") and/or from named secrets ("headers_env": header -> secret name).

    Example: {"type": "static_headers", "headers": {"X-SFF-Channel": "portal"}, "headers_env": {"X-Api-Key": "MY_KEY"}}
    """

    def __init__(self, settings: Mapping):
        self.headers = dict(settings.get("headers") or {})
        self.headers_env = dict(settings.get("headers_env") or {})

    def apply(self, headers: dict, system_key: str, env: Optional[str] = None) -> None:
        headers.update(self.headers)
        scope = secret_env(system_key, env)
        for header, env_name in self.headers_env.items():
            headers[header] = read_secret(env_name, scope)

    @staticmethod
    def secret_names(settings) -> list:
        return list(dict((settings or {}).get("headers_env") or {}).values())
