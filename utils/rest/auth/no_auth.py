from typing import Optional

from utils.rest.auth.auth_provider import AuthProvider


class NoAuth(AuthProvider):

    def apply(self, headers: dict, system_key: str, env: Optional[str] = None) -> None:
        return None
