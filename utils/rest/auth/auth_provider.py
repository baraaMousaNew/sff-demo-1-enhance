from abc import ABC, abstractmethod

from utils.secret_store import SecretNotSetError, SecretStoreError, get_secret


class AuthError(Exception):
    pass


def read_secret(name: str) -> str:
    """The secret's value (environment variable, then the Secrets tab's store) or AuthError naming it."""
    try:
        return get_secret(name)
    except (SecretNotSetError, SecretStoreError) as e:
        raise AuthError(str(e)) from None


class AuthProvider(ABC):
    """Adds authentication to an outgoing REST request (Strategy)."""

    @abstractmethod
    def apply(self, headers: dict, system_key: str) -> None:
        """Mutate the outgoing headers for the given system ("new_system" / "old_system")."""

    @staticmethod
    def secret_names(settings) -> list:
        """Names of the secrets this auth type reads (shown in the Secrets tab). None by default."""
        return []

    def on_unauthorized(self, system_key: str) -> bool:
        """Called after a 401. Return True if credentials were refreshed and the request should be retried once."""
        return False
