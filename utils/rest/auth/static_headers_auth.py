import os
from typing import Mapping

from utils.rest.auth.auth_provider import AuthError, AuthProvider


class StaticHeadersAuth(AuthProvider):
    """Fixed headers from config ("headers") and/or from environment variables ("headers_env": header -> env name).

    Example: {"type": "static_headers", "headers": {"X-SFF-Channel": "portal"}, "headers_env": {"X-Api-Key": "MY_KEY"}}
    """

    def __init__(self, settings: Mapping):
        self.headers = dict(settings.get("headers") or {})
        self.headers_env = dict(settings.get("headers_env") or {})

    def apply(self, headers: dict, system_key: str) -> None:
        headers.update(self.headers)
        for header, env_name in self.headers_env.items():
            value = os.environ.get(env_name)
            if not value:
                raise AuthError(f"Environment variable '{env_name}' (for header '{header}') is not set")
            headers[header] = value
