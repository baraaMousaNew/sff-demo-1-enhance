"""Phase 4 logic that doesn't need a display: Batch-tab REST settings, MDM env URLs, JSON formatting."""
import pytest

from gui.rest_settings import apply_rest_settings
from utils.env_vars import EnvVar
from utils.rest.base_url_resolver import BaseUrlResolver
from utils.rest.registry import reset_rest_registry, rest_registry
from utils.xml_utils import format_xml


@pytest.fixture(autouse=True)
def fresh_registry():
    reset_rest_registry()
    yield
    reset_rest_registry()


def test_apply_rest_settings():
    environ = {"REST_X": "from-outside", EnvVar.REST_CUSTOM_BASE_URL: "old"}
    apply_rest_settings("", environ)
    assert environ == {"REST_X": "from-outside"}                         # custom URL cleared, others untouched
    apply_rest_settings(" https://h/api ", environ)
    assert environ[EnvVar.REST_CUSTOM_BASE_URL] == "https://h/api"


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
