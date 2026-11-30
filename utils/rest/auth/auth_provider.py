from abc import ABC, abstractmethod


class AuthError(Exception):
    pass


class AuthProvider(ABC):
    """Adds authentication to an outgoing REST request (Strategy)."""

    @abstractmethod
    def apply(self, headers: dict, system_key: str) -> None:
        """Mutate the outgoing headers for the given system ("new_system" / "old_system")."""

    def on_unauthorized(self, system_key: str) -> bool:
        """Called after a 401. Return True if credentials were refreshed and the request should be retried once."""
        return False
