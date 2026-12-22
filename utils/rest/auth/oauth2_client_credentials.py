"""OAuth2 client-credentials grant with a per-process token cache."""
import hashlib
import threading
import time
from typing import Callable, Dict, Mapping, Optional, Tuple

import requests

from utils.rest.auth.auth_provider import AuthError, AuthProvider, read_secret
from utils.rest.base_url_resolver import secret_env

REFRESH_MARGIN_SECONDS = 60
DEFAULT_EXPIRES_IN = 300

CLIENT_AUTH_BASIC = "basic"          # HTTP Basic base64(client_id:client_secret) at the token endpoint
CLIENT_AUTH_FORM = "form"            # client_id and client_secret as form fields
CLIENT_AUTH_TYPES = (CLIENT_AUTH_BASIC, CLIENT_AUTH_FORM)

# (token_url, client_id, scope, client_auth, secret source) -> (access_token, expires_at monotonic)
_token_cache: Dict[Tuple[str, ...], Tuple[str, float]] = {}
_cache_lock = threading.Lock()


class TokenRequestError(AuthError):
    """The token endpoint answered with an error. `response` has RestClient's response keys, so a test case can
    assert it (service variant with token_errors_as_response)."""

    def __init__(self, message: str, response: dict):
        super().__init__(message)
        self.response = response


def clear_token_cache() -> None:
    with _cache_lock:
        _token_cache.clear()


class OAuth2ClientCredentials(AuthProvider):
    """settings: client_id or client_id_env, client_secret or client_secret_env, scope (optional), client_auth
    (optional: basic, the default, or form), token_urls (system -> env -> URL).

    client_id / client_secret are the values themselves (client_secret only for a deliberately wrong secret in a
    test variant); client_id_env / client_secret_env name them instead (give exactly one of each). client_id_env and
    client_secret_env are secret names: an environment variable or a Secrets-tab entry with that name, read per
    environment (NAME@uat for uat, falling back to NAME). Named values are read when a token is needed, not when the
    provider is built.
    token_url_for(token_urls, system_key, env) gives the token endpoint (BaseUrlResolver.token_url).
    """

    def __init__(self, settings: Mapping, token_url_for: Callable[[Mapping, str, Optional[str]], str],
                 verify: bool = False,
                 timeout: float = 30, http_post: Optional[Callable] = None, clock: Callable[[], float] = time.monotonic):
        self._client_id = settings.get("client_id")
        self.client_id_env = settings.get("client_id_env")
        self.secret_env = settings.get("client_secret_env")
        self._client_secret = settings.get("client_secret")
        self.scope = settings.get("scope") or ""
        self.token_urls = settings.get("token_urls") or {}
        self.client_auth = (settings.get("client_auth") or CLIENT_AUTH_BASIC).strip().lower()
        if bool(self._client_id) == bool(self.client_id_env):
            raise AuthError("oauth2_client_credentials auth needs exactly one of 'client_id' and 'client_id_env'")
        if bool(self._client_secret) == bool(self.secret_env):
            raise AuthError("oauth2_client_credentials auth needs exactly one of 'client_secret' and "
                            "'client_secret_env'")
        if not self.token_urls:
            raise AuthError("oauth2_client_credentials auth needs 'token_urls'")
        if self.client_auth not in CLIENT_AUTH_TYPES:
            raise AuthError(f"oauth2_client_credentials: unsupported client_auth '{self.client_auth}' "
                            f"(supported: {', '.join(CLIENT_AUTH_TYPES)})")
        self._token_url_for = token_url_for
        self._verify = verify
        self._timeout = timeout
        self._post = http_post or requests.post
        self._clock = clock

    def apply(self, headers: dict, system_key: str, env: Optional[str] = None) -> None:
        headers["Authorization"] = f"Bearer {self._token(system_key, env)}"

    def on_unauthorized(self, system_key: str, env: Optional[str] = None) -> bool:
        with _cache_lock:
            _token_cache.pop(self._cache_key(system_key, env), None)
        return True

    def client_id(self, scope: Optional[str] = None) -> str:
        """The client ID for a secret environment (see secret_env). Read each time: it can differ per environment."""
        return self._client_id or read_secret(self.client_id_env, scope)

    def _cache_key(self, system_key: str, env: Optional[str]) -> Tuple[str, ...]:
        # The secret's source is part of the key, so a variant with another secret never reuses a valid token.
        token_url = self._token_url_for(self.token_urls, system_key, env)
        secret_source = self.secret_env or "value:" + hashlib.sha256(self._client_secret.encode()).hexdigest()[:12]
        return token_url, self.client_id(secret_env(system_key, env)), self.scope, self.client_auth, secret_source

    @staticmethod
    def secret_names(settings) -> list:
        settings = settings or {}
        return [n for n in (settings.get("client_id_env"), settings.get("client_secret_env")) if n]

    def _token(self, system_key: str, env: Optional[str]) -> str:
        key = self._cache_key(system_key, env)
        with _cache_lock:
            cached = _token_cache.get(key)
            if cached and cached[1] - REFRESH_MARGIN_SECONDS > self._clock():
                return cached[0]
            token, expires_in = self._fetch(key[0], key[1], secret_env(system_key, env))
            _token_cache[key] = (token, self._clock() + expires_in)
            return token

    def _fetch(self, token_url: str, client_id: str, scope: str) -> Tuple[str, float]:
        secret = self._client_secret or read_secret(self.secret_env, scope)
        data = {"grant_type": "client_credentials"}
        if self.scope:
            data["scope"] = self.scope
        auth = (client_id, secret)
        if self.client_auth == CLIENT_AUTH_FORM:
            data.update(client_id=client_id, client_secret=secret)
            auth = None
        started = time.perf_counter()
        try:
            response = self._post(token_url, data=data, auth=auth, timeout=self._timeout, verify=self._verify)
        except requests.exceptions.RequestException as e:
            raise AuthError(f"Token request to {token_url} failed: {e}") from None
        if response.status_code != 200:
            raise TokenRequestError(f"Token request to {token_url} returned HTTP {response.status_code}: "
                                    f"{(response.text or '')[:300]}",
                                    _token_response(response, token_url, started))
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


def _token_response(response, token_url: str, started: float) -> dict:
    """A token endpoint response in RestClient's response shape, with the request as it was sent."""
    request = getattr(response, 'request', None)
    body = getattr(request, 'body', None)
    if isinstance(body, bytes):
        body = body.decode('utf-8', errors='replace')
    return {
        'status_code': response.status_code,
        'content': response.text,
        'response_time': (time.perf_counter() - started) * 1000,
        'success': False,
        'response_headers': dict(getattr(response, 'headers', None) or {}),
        'request_headers': dict(getattr(request, 'headers', None) or {}),
        'request_body': body if isinstance(body, str) else None,
        'url': token_url,
        'method': 'POST',
    }
