from abc import ABC, abstractmethod
from typing import Optional

from utils.secret_store import SecretNotSetError, SecretStoreError, get_secret


class AuthError(Exception):
    pass


def read_secret(name: str, env: Optional[str] = None) -> str:
    """The secret's value for env (NAME@env, then NAME; environment variable, then the Secrets tab's store) or
    AuthError naming it."""
    try:
        return get_secret(name, env=env)
    except (SecretNotSetError, SecretStoreError) as e:
        raise AuthError(str(e)) from None


class AuthProvider(ABC):
    """Adds authentication to an outgoing REST request (Strategy)."""

    @abstractmethod
    def apply(self, headers: dict, system_key: str, env: Optional[str] = None) -> None:
        """Mutate the outgoing headers for the given system ("new_system" / "old_system").

        env: the environment the request goes to; None means the run's current one for that system."""

    @staticmethod
    def secret_names(settings) -> list:
        """Names of the secrets this auth type reads (shown in the Secrets tab). None by default."""
        return []

    def on_unauthorized(self, system_key: str, env: Optional[str] = None) -> bool:
        """Called after a 401. Return True if credentials were refreshed and the request should be retried once."""
        return False
