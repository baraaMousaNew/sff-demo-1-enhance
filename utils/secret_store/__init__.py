"""Named secrets, looked up at request time: environment variable first, then the Secrets tab's saved store.

(Not called `secrets`: pytest puts utils/ on sys.path, and that name would shadow the standard library module.)
"""
import os
from typing import Mapping, Optional

from utils.secret_store.store import SecretStore, SecretStoreError, default_secrets_path


class SecretNotSetError(Exception):
    pass


def get_secret(name: str, environ: Optional[Mapping[str, str]] = None, store: Optional[SecretStore] = None) -> str:
    environ = os.environ if environ is None else environ
    value = (environ.get(name) or "").strip()
    if value:
        return value
    value = (store or SecretStore()).get(name)
    if value:
        return value
    raise SecretNotSetError(f"Secret '{name}' is not set. Add it in the Secrets tab (Name: {name}) or set an "
                            f"environment variable with that name.")


__all__ = ["get_secret", "SecretNotSetError", "SecretStore", "SecretStoreError", "default_secrets_path"]
