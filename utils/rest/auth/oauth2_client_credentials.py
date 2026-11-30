"""OAuth2 client-credentials grant with a per-process token cache."""
import os
import threading
import time
from typing import Callable, Dict, Mapping, Optional, Tuple

import requests

from utils.rest.auth.auth_provider import AuthError, AuthProvider

REFRESH_MARGIN_SECONDS = 60
DEFAULT_EXPIRES_IN = 300

# (token_url, client_id, scope) -> (access_token, expires_at monotonic)
_token_cache: Dict[Tuple[str, str, str], Tuple[str, float]] = {}
_cache_lock = threading.Lock()


def clear_token_cache() -> None:
    with _cache_lock:
        _token_cache.clear()


class OAuth2ClientCredentials(AuthProvider):
    """settings: client_id, client_secret_env, scope (optional), token_urls (system -> env -> URL).

    The secret itself is only ever read from the environment variable named by client_secret_env.
    """

    def __init__(self, settings: Mapping, token_url_for: Callable[[Mapping, str], str], verify: bool = False,
                 timeout: float = 30, http_post: Optional[Callable] = None, clock: Callable[[], float] = time.monotonic):
        self.client_id = settings.get("client_id")
        self.secret_env = settings.get("client_secret_env")
        self.scope = settings.get("scope") or ""
        self.token_urls = settings.get("token_urls") or {}
        if not self.client_id or not self.secret_env or not self.token_urls:
            raise AuthError("oauth2_client_credentials auth needs 'client_id', 'client_secret_env' and 'token_urls'")
        self._token_url_for = token_url_for
        self._verify = verify
        self._timeout = timeout
        self._post = http_post or requests.post
        self._clock = clock

    def apply(self, headers: dict, system_key: str) -> None:
        headers["Authorization"] = f"Bearer {self._token(system_key)}"

    def on_unauthorized(self, system_key: str) -> bool:
        with _cache_lock:
            _token_cache.pop(self._cache_key(system_key), None)
        return True

    def _cache_key(self, system_key: str) -> Tuple[str, str, str]:
        return self._token_url_for(self.token_urls, system_key), self.client_id, self.scope

    def _token(self, system_key: str) -> str:
        key = self._cache_key(system_key)
        with _cache_lock:
            cached = _token_cache.get(key)
            if cached and cached[1] - REFRESH_MARGIN_SECONDS > self._clock():
                return cached[0]
            token, expires_in = self._fetch(key[0])
            _token_cache[key] = (token, self._clock() + expires_in)
            return token

    def _fetch(self, token_url: str) -> Tuple[str, float]:
        secret = os.environ.get(self.secret_env)
        if not secret:
            raise AuthError(f"OAuth client secret is not set. Provide it in the Batch tab or set the environment "
                            f"variable '{self.secret_env}'")
        data = {"grant_type": "client_credentials"}
        if self.scope:
            data["scope"] = self.scope
        try:
            response = self._post(token_url, data=data, auth=(self.client_id, secret),
                                  timeout=self._timeout, verify=self._verify)
        except requests.exceptions.RequestException as e:
            raise AuthError(f"Token request to {token_url} failed: {e}") from None
        if response.status_code != 200:
            raise AuthError(f"Token request to {token_url} returned HTTP {response.status_code}: "
                            f"{(response.text or '')[:300]}")
        try:
            payload = response.json()
        except ValueError:
            raise AuthError(f"Token response from {token_url} is not JSON") from None
        token = payload.get("access_token")
        if not token:
            raise AuthError(f"Token response from {token_url} has no access_token")
        try:
            expires_in = float(payload.get("expires_in") or DEFAULT_EXPIRES_IN)
        except (TypeError, ValueError):
            expires_in = DEFAULT_EXPIRES_IN
        return token, expires_in
