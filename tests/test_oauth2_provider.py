import pytest

from utils.rest.auth.auth_provider import AuthError
from utils.rest.auth.oauth2_client_credentials import OAuth2ClientCredentials, TokenRequestError, clear_token_cache

SETTINGS = {"client_id": "cid", "client_secret_env": "TEST_REST_SECRET", "scope": "users.write",
            "token_urls": {"new_system": {"default": "https://auth/token"}}}


class FakeTokenResponse:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload or {}
        self.text = str(self._payload)

    def json(self):
        return self._payload


class FakePost:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    clear_token_cache()
    monkeypatch.setenv("TEST_REST_SECRET", "s3cret")
    yield
    clear_token_cache()


def provider(post, clock=None):
    return OAuth2ClientCredentials(SETTINGS, token_url_for=lambda urls, system, env=None: urls[system]["default"],
                                   http_post=post, clock=clock or Clock())


def test_fetches_with_basic_auth_and_caches():
    post = FakePost(FakeTokenResponse(payload={"access_token": "T1", "expires_in": 3600}))
    auth = provider(post)
    headers = {}
    auth.apply(headers, "new_system")
    auth.apply(headers, "new_system")
    assert headers["Authorization"] == "Bearer T1"
    assert len(post.calls) == 1
    url, kwargs = post.calls[0]
    assert url == "https://auth/token"
    assert kwargs["auth"] == ("cid", "s3cret")
    assert kwargs["data"] == {"grant_type": "client_credentials", "scope": "users.write"}


def test_refreshes_before_expiry():
    clock = Clock()
    post = FakePost(FakeTokenResponse(payload={"access_token": "T1", "expires_in": 120}),
                    FakeTokenResponse(payload={"access_token": "T2", "expires_in": 120}))
    auth = provider(post, clock)
    headers = {}
    auth.apply(headers, "new_system")
    clock.now += 61            # inside the 60 s refresh margin
    auth.apply(headers, "new_system")
    assert headers["Authorization"] == "Bearer T2"


def test_unauthorized_drops_cached_token():
    post = FakePost(FakeTokenResponse(payload={"access_token": "T1"}),
                    FakeTokenResponse(payload={"access_token": "T2"}))
    auth = provider(post)
    headers = {}
    auth.apply(headers, "new_system")
    assert auth.on_unauthorized("new_system") is True
    auth.apply(headers, "new_system")
    assert headers["Authorization"] == "Bearer T2"


def test_missing_secret_names_the_variable(monkeypatch):
    monkeypatch.delenv("TEST_REST_SECRET")
    with pytest.raises(AuthError, match="TEST_REST_SECRET"):
        provider(FakePost()).apply({}, "new_system")


def test_token_endpoint_error():
    with pytest.raises(AuthError, match="HTTP 401"):
        provider(FakePost(FakeTokenResponse(status=401))).apply({}, "new_system")


def test_incomplete_settings():
    with pytest.raises(AuthError):
        OAuth2ClientCredentials({"client_id": "x"}, token_url_for=lambda u, s, e=None: "")


def test_client_id_from_named_secret(monkeypatch):
    settings = {**SETTINGS, "client_id_env": "TEST_REST_CLIENT_ID"}
    del settings["client_id"]
    post = FakePost(FakeTokenResponse(payload={"access_token": "T1"}))
    auth = OAuth2ClientCredentials(settings, token_url_for=lambda urls, system, env=None: urls[system]["default"],
                                   http_post=post, clock=Clock())        # built before the ID exists: read lazily
    monkeypatch.delenv("TEST_REST_CLIENT_ID", raising=False)
    with pytest.raises(AuthError, match="Secret 'TEST_REST_CLIENT_ID' is not set"):
        auth.apply({}, "new_system")
    monkeypatch.setenv("TEST_REST_CLIENT_ID", "cid-from-secret")
    auth.apply({}, "new_system")
    assert post.calls[0][1]["auth"] == ("cid-from-secret", "s3cret")
    assert OAuth2ClientCredentials.secret_names(settings) == ["TEST_REST_CLIENT_ID", "TEST_REST_SECRET"]


def test_client_id_and_client_id_env_are_exclusive():
    for settings in ({**SETTINGS, "client_id_env": "X"}, {k: v for k, v in SETTINGS.items() if k != "client_id"}):
        with pytest.raises(AuthError, match="exactly one of 'client_id' and 'client_id_env'"):
            OAuth2ClientCredentials(settings, token_url_for=lambda u, s, e=None: "")


def test_credentials_and_tokens_per_environment(monkeypatch):
    """Each environment reads its own NAME@env client ID and secret (else the plain name) and keeps its own token."""
    from utils.env_vars import EnvVar
    monkeypatch.delenv(EnvVar.NEW_TARGET_ENVIRONMENT, raising=False)
    monkeypatch.delenv(EnvVar.TARGET_ENVIRONMENT, raising=False)
    settings = {"client_id_env": "TEST_REST_CLIENT_ID", "client_secret_env": "TEST_REST_SECRET",
                "token_urls": {"new_system": {"default": "https://test/token", "uat": "https://uat/token"},
                               "old_system": {"pte": "https://pte/token", "production": "https://prod/token"}}}
    monkeypatch.setenv("TEST_REST_CLIENT_ID", "cid")
    monkeypatch.setenv("TEST_REST_CLIENT_ID@uat", "cid-uat")
    monkeypatch.setenv("TEST_REST_SECRET@uat", "s-uat")
    monkeypatch.setenv("TEST_REST_CLIENT_ID@pte", "cid-pte")
    monkeypatch.setenv("TEST_REST_SECRET@pte", "s-pte")
    post = FakePost(*(FakeTokenResponse(payload={"access_token": f"T{i}", "expires_in": 3600}) for i in range(4)))
    auth = OAuth2ClientCredentials(settings, token_url_for=lambda urls, system, env=None: urls[system][env or (
        "default" if system == "new_system" else "pte")], http_post=post, clock=Clock())

    def bearer(system, env=None):
        headers = {}
        auth.apply(headers, system, env)
        return headers["Authorization"]

    assert bearer("new_system") == "Bearer T0"                          # test: plain names
    assert bearer("new_system", "uat") == "Bearer T1"
    assert bearer("old_system") == "Bearer T2"                          # pte (no TARGET_ENVIRONMENT)
    assert bearer("old_system", "production") == "Bearer T3"            # explicit env (prod vs pte run)
    assert bearer("new_system", "uat") == "Bearer T1" and bearer("new_system") == "Bearer T0"     # cached apart
    assert [(url, kw["auth"]) for url, kw in post.calls] == [
        ("https://test/token", ("cid", "s3cret")), ("https://uat/token", ("cid-uat", "s-uat")),
        ("https://pte/token", ("cid-pte", "s-pte")), ("https://prod/token", ("cid", "s3cret"))]


def test_form_client_auth_sends_the_credentials_as_form_fields():
    post = FakePost(FakeTokenResponse(payload={"access_token": "T1", "expires_in": 3600}))
    auth = OAuth2ClientCredentials({**SETTINGS, "client_auth": "form"},
                                   token_url_for=lambda urls, system, env=None: urls[system]["default"],
                                   http_post=post, clock=Clock())
    auth.apply({}, "new_system")
    _, kwargs = post.calls[0]
    assert kwargs["auth"] is None
    assert kwargs["data"] == {"grant_type": "client_credentials", "scope": "users.write", "client_id": "cid",
                              "client_secret": "s3cret"}


def test_unsupported_client_auth():
    with pytest.raises(AuthError, match="unsupported client_auth 'digest'"):
        OAuth2ClientCredentials({**SETTINGS, "client_auth": "digest"}, token_url_for=lambda *a: "")


def test_secret_value_and_its_own_cache_entry():
    """A variant with another secret must ask for its own token, never reuse the valid one."""
    url_for = lambda urls, system, env=None: urls[system]["default"]
    post = FakePost(FakeTokenResponse(payload={"access_token": "GOOD", "expires_in": 3600}),
                    FakeTokenResponse(401, {"error": "invalid_client"}))
    OAuth2ClientCredentials(SETTINGS, token_url_for=url_for, http_post=post, clock=Clock()).apply({}, "new_system")
    wrong = {**{k: v for k, v in SETTINGS.items() if k != "client_secret_env"}, "client_secret": "wrong"}
    with pytest.raises(TokenRequestError) as error:
        OAuth2ClientCredentials(wrong, token_url_for=url_for, http_post=post, clock=Clock()).apply({}, "new_system")
    assert post.calls[1][1]["auth"] == ("cid", "wrong")
    assert error.value.response["status_code"] == 401
    assert error.value.response["content"] == str({"error": "invalid_client"})
    assert error.value.response["url"] == "https://auth/token"


def test_client_secret_and_client_secret_env_are_exclusive():
    with pytest.raises(AuthError, match="exactly one of 'client_secret' and 'client_secret_env'"):
        OAuth2ClientCredentials({**SETTINGS, "client_secret": "x"}, token_url_for=lambda *a: "")
