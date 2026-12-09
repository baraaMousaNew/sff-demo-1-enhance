"""Secrets tab back end: encrypted store, env-first lookup, required-secret discovery, row validation."""
import json
import sys

import pytest

from tests.rest_fixtures import make_registry, service_config
from utils.rest.auth.auth_provider import AuthError
from utils.rest.auth.auth_provider_factory import RequiredSecret, required_secrets
from utils.rest.auth.static_headers_auth import StaticHeadersAuth
from utils.rest.registry import reset_rest_registry
from utils.secret_store import SecretNotSetError, SecretStore, SecretStoreError, default_secrets_path, get_secret
from utils.secret_store.protectors import DpapiProtector, PlainProtector


@pytest.fixture(autouse=True)
def fresh_registry():
    reset_rest_registry()
    yield
    reset_rest_registry()


def test_default_path_follows_override(tmp_path):
    assert default_secrets_path() == tmp_path / "secrets.json"          # set by conftest


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_store_round_trip_is_encrypted(tmp_path):
    store = SecretStore(tmp_path / "s" / "secrets.json")
    store.save({"REST_A": "s3cret-é", " ": "x", "EMPTY": ""})
    raw = (tmp_path / "s" / "secrets.json").read_text(encoding="utf-8")
    assert "s3cret" not in raw and json.loads(raw)["protection"] == "dpapi"
    assert SecretStore(tmp_path / "s" / "secrets.json").load() == {"REST_A": "s3cret-é"}
    assert DpapiProtector().unprotect(DpapiProtector().protect("x")) == "x"


def test_plain_store_and_missing_file(tmp_path):
    store = SecretStore(tmp_path / "secrets.json", PlainProtector())
    assert store.load() == {} and store.get("X") is None
    store.save({"X": "1"})
    assert json.loads(store.path.read_text())["protection"] == "plain" and store.get("X") == "1"


def test_corrupt_file(tmp_path):
    (tmp_path / "secrets.json").write_text("{nope")
    with pytest.raises(SecretStoreError, match="secrets file"):
        SecretStore(tmp_path / "secrets.json").load()


def test_get_secret_env_first_then_store(tmp_path):
    store = SecretStore(tmp_path / "x.json", PlainProtector())
    store.save({"K": "saved"})
    assert get_secret("K", environ={"K": " env "}, store=store) == "env"
    assert get_secret("K", environ={}, store=store) == "saved"
    with pytest.raises(SecretNotSetError, match=r"Secret 'OTHER' is not set\. Add it in the Secrets tab"):
        get_secret("OTHER", environ={}, store=store)


def test_auth_reads_saved_secret(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    auth = StaticHeadersAuth({"headers_env": {"X-Api-Key": "API_KEY"}})
    with pytest.raises(AuthError, match="Secrets tab"):
        auth.apply({}, "new_system")
    SecretStore().save({"API_KEY": "k1"})
    headers = {}
    auth.apply(headers, "new_system")
    assert headers == {"X-Api-Key": "k1"}


def test_required_secrets_from_registry(tmp_path):
    oauth = {"type": "oauth2_client_credentials", "client_id": "id", "client_secret_env": "REST_DEMO_SECRET",
             "token_urls": {"new_system": {"default": "https://t"}}}
    headers = {"type": "static_headers", "headers_env": {"X-Key": "DEMO_KEY", "X-Other": "DEMO_KEY"}}
    assert required_secrets(make_registry(tmp_path / "a", service_config(auth=oauth))) == \
        [RequiredSecret("demo", "REST_DEMO_SECRET")]
    assert required_secrets(make_registry(tmp_path / "b", service_config(auth=headers))) == \
        [RequiredSecret("demo", "DEMO_KEY")]
    assert required_secrets(make_registry(tmp_path / "c")) == []
    framework_secrets = required_secrets()
    for secret in (RequiredSecret("coc", "REST_COC_CLIENT_ID"), RequiredSecret("coc", "REST_COC_CLIENT_SECRET"),
                   RequiredSecret("mdm", "REST_MDM_CLIENT_ID"), RequiredSecret("mdm", "REST_MDM_CLIENT_SECRET")):
        assert secret in framework_secrets


def test_status_and_row_validation():
    tab = pytest.importorskip("gui.secrets_tab", reason="GUI packages (customtkinter) not installed, e.g. in CI")
    assert tab.secret_status("A", {"A"}, environ={}) == tab.STATUS_SAVED
    assert tab.secret_status("A", {"A"}, environ={"A": "x"}) == tab.STATUS_ENV
    assert tab.secret_status("B", {"A"}, environ={}) == tab.STATUS_MISSING
    assert tab.validate_rows([(" A ", " v "), ("", "")]) == {"A": "v"}
    for rows, match in [([("", "v")], "no name"), ([("A B", "v")], "spaces"),
                        ([("A", "1"), ("A", "2")], "twice"), ([("A", " ")], "no value")]:
        with pytest.raises(ValueError, match=match):
            tab.validate_rows(rows)
