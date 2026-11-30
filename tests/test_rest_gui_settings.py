"""Phase 4 logic that doesn't need a display: MDM env URLs, JSON formatting."""
import pytest

from utils.env_vars import EnvVar
from utils.rest.base_url_resolver import BaseUrlError, BaseUrlResolver
from utils.rest.registry import reset_rest_registry, rest_registry
from utils.xml_utils import format_xml


@pytest.fixture(autouse=True)
def fresh_registry():
    reset_rest_registry()
    yield
    reset_rest_registry()


@pytest.mark.parametrize("env", ["test", ""])
def test_mdm_urls_for_gui_test_env_and_cli(monkeypatch, env):
    monkeypatch.setenv(EnvVar.NEW_TARGET_ENVIRONMENT, env)
    service = next(s for s in rest_registry().services() if s.name == "mdm")
    resolver = BaseUrlResolver(service)
    assert resolver.base_url("new_system") == "https://afthibisvr001.internal.npsff.ae/api/mdm"
    assert resolver.token_url(service.auth.settings["token_urls"], "new_system").endswith("/oauth2/token")


def test_format_xml_handles_json():
    assert format_xml('{"a":[1,{"b":"é"}]}') == '{\n  "a": [\n    1,\n    {\n      "b": "é"\n    }\n  ]\n}'
    assert format_xml("<a><b>x</b></a>").splitlines()[-1] == "</a>"
    assert format_xml("{not json") is None


def _mdm_resolver():
    return BaseUrlResolver(next(s for s in rest_registry().services() if s.name == "mdm"))


def test_custom_env_moves_api_and_token_to_custom_host(monkeypatch):
    monkeypatch.setenv(EnvVar.NEW_TARGET_ENVIRONMENT, "custom")
    monkeypatch.setenv(EnvVar.NEW_TARGET_URL, "https://myhost:8443/v3/webservices.asmx")
    resolver = _mdm_resolver()
    assert resolver.base_url("new_system") == "https://myhost:8443/api/mdm"
    assert resolver.token_url(resolver.service.auth.settings["token_urls"], "new_system") ==         "https://myhost:8443/oauth2/token"


def test_custom_env_explicit_custom_token_entry_wins(monkeypatch):
    monkeypatch.setenv(EnvVar.NEW_TARGET_ENVIRONMENT, "custom")
    monkeypatch.setenv(EnvVar.NEW_TARGET_URL, "https://myhost/v3/webservices.asmx")
    token_urls = {"new_system": {"default": "https://test/oauth2/token", "custom": "https://shared-auth/token"}}
    assert _mdm_resolver().token_url(token_urls, "new_system") == "https://shared-auth/token"


def test_custom_env_token_without_custom_url_is_clear(monkeypatch):
    monkeypatch.setenv(EnvVar.NEW_TARGET_ENVIRONMENT, "custom")
    monkeypatch.delenv(EnvVar.NEW_TARGET_URL, raising=False)
    resolver = _mdm_resolver()
    with pytest.raises(BaseUrlError, match="custom URL"):
        resolver.token_url(resolver.service.auth.settings["token_urls"], "new_system")
