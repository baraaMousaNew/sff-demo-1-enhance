"""Named secrets, looked up at request time: environment variable first, then the Secrets tab's saved store.

A secret can differ per environment: "NAME@<env>" (e.g. REST_COC_CLIENT_ID@uat) is used for that environment only and
wins over a plain "NAME", which serves every environment. See scoped_name / get_secret.

(Not called `secrets`: pytest puts utils/ on sys.path, and that name would shadow the standard library module.)
"""
import os
from typing import List, Mapping, Optional

from utils.secret_store.store import SecretStore, SecretStoreError, default_secrets_path

ENV_SEPARATOR = "@"


class SecretNotSetError(Exception):
    pass


def scoped_name(name: str, env: Optional[str]) -> str:
    """"REST_X" + "uat" -> "REST_X@uat"; no env -> the name unchanged."""
    env = (env or "").strip().lower()
    return f"{name}{ENV_SEPARATOR}{env}" if env else name


def candidate_names(name: str, env: Optional[str] = None) -> List[str]:
    """Names tried in order: the environment's own name, then the plain name that serves every environment."""
    scoped = scoped_name(name, env)
    return [scoped, name] if scoped != name else [name]


def get_secret(name: str, environ: Optional[Mapping[str, str]] = None, store: Optional[SecretStore] = None,
               env: Optional[str] = None) -> str:
    """The secret's value for `env` (or for any environment when env is not given).

    Order: NAME@env as environment variable, NAME@env saved, NAME as environment variable, NAME saved. The more
    specific name always wins, so a plain NAME (or its environment variable) never hides an environment's own value.
    """
    environ = os.environ if environ is None else environ
    saved = None
    for candidate in candidate_names(name, env):
        value = (environ.get(candidate) or "").strip()
        if value:
            return value
        if saved is None:
            saved = (store or SecretStore()).load()
        if saved.get(candidate):
            return saved[candidate]
    if len(candidate_names(name, env)) == 1:
        raise SecretNotSetError(f"Secret '{name}' is not set. Add it in the Secrets tab (Name: {name}) or set an "
                                f"environment variable with that name.")
    scoped = scoped_name(name, env)
    raise SecretNotSetError(f"Secret '{name}' is not set for environment '{env.strip().lower()}'. Add it in the "
                            f"Secrets tab as {scoped} (this environment only) or {name} (every environment), or set "
                            f"an environment variable with either name.")


__all__ = ["get_secret", "scoped_name", "candidate_names", "ENV_SEPARATOR", "SecretNotSetError", "SecretStore",
           "SecretStoreError", "default_secrets_path"]
