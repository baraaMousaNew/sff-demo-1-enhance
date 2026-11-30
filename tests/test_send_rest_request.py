import json

import pytest

from tests.rest_fixtures import make_registry, response, service_config
from utils.env_vars import EnvVar
from utils.rest.auth.auth_provider import AuthProvider
from utils.rest.base_url_resolver import BaseUrlError
from utils.rest.send_rest_request import PreparedRestRequest, SendRestRequest


class FakeClient:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def send(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0) if self.responses else response(200, {"results": []})


class FakeAuth(AuthProvider):
    def __init__(self, refresh=False):
        self.refresh = refresh
        self.applied = 0

    def apply(self, headers, system_key):
        self.applied += 1
        headers["Authorization"] = f"Bearer {self.applied}"

    def on_unauthorized(self, system_key):
        return self.refresh


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in (EnvVar.NEW_TARGET_ENVIRONMENT, EnvVar.NEW_TARGET_URL, EnvVar.TARGET_ENVIRONMENT):
        monkeypatch.delenv(name, raising=False)


def sender(tmp_path, client, auth=None, remaining=None, config=None, name="demo update"):
    definition = make_registry(tmp_path, config).get_transaction(name)
    prepared = PreparedRestRequest(body={"a": 1}, path="/users/7", headers={"X-Extra": "1"}, query={"q": "x"})
    return SendRestRequest(definition, prepared, remaining, client=client, auth_provider=auth or FakeAuth())


def test_new_system_request(tmp_path):
    client = FakeClient()
    result = sender(tmp_path, client).send_request_new_system()
    call = client.calls[0]
    assert call["method"] == "PUT" and call["url"] == "https://new.example/api/users/7"
    assert call["headers"] == {"Content-Type": "application/json", "X-Extra": "1", "Authorization": "Bearer 1"}
    assert call["body"] == {"a": 1} and call["query"] == {"q": "x"}
    assert result["status_code"] == 200


def test_environment_selection(tmp_path, monkeypatch):
    client = FakeClient()
    monkeypatch.setenv(EnvVar.NEW_TARGET_ENVIRONMENT, "uat")
    sender(tmp_path, client).send_request_new_system()
    monkeypatch.setenv(EnvVar.NEW_TARGET_ENVIRONMENT, "custom")
    monkeypatch.setenv(EnvVar.NEW_TARGET_URL, "https://mine.example:8443/v3/webservices.asmx")
    sender(tmp_path / "b", client).send_request_new_system()
    assert [c["url"] for c in client.calls] == ["https://uat.example/api/users/7", "https://mine.example:8443/api/users/7"]


def test_custom_environment_without_url_is_clear(tmp_path, monkeypatch):
    monkeypatch.setenv(EnvVar.NEW_TARGET_ENVIRONMENT, "custom")
    with pytest.raises(BaseUrlError, match="custom URL"):
        sender(tmp_path, FakeClient()).send_request_new_system()


def test_unknown_environment_is_clear(tmp_path, monkeypatch):
    monkeypatch.setenv(EnvVar.NEW_TARGET_ENVIRONMENT, "stage")
    with pytest.raises(BaseUrlError, match="environment 'stage'"):
        sender(tmp_path, FakeClient()).send_request_new_system()


def test_service_without_old_system_fails_before_sending(tmp_path):
    client = FakeClient()
    with pytest.raises(BaseUrlError, match="legacy"):
        sender(tmp_path, client).send_request_old_system()
    with pytest.raises(BaseUrlError, match="legacy"):
        sender(tmp_path / "b", client).send_request_dual_systems()
    assert client.calls == []


def test_dual_systems_order(tmp_path):
    config = service_config(base_urls={"new_system": {"default": "https://new"}, "old_system": {"default": "https://old"}})
    client = FakeClient(response(200, {"r": "old"}), response(200, {"r": "new"}))
    old, new = sender(tmp_path, client, config=config).send_request_dual_systems()
    assert [c["url"] for c in client.calls] == ["https://old/users/7", "https://new/users/7"]
    assert json.loads(old["content"]) == {"r": "old"} and json.loads(new["content"]) == {"r": "new"}


def test_retry_once_on_401_when_auth_refreshes(tmp_path):
    client = FakeClient(response(401, text=""), response(200, {"ok": 1}))
    auth = FakeAuth(refresh=True)
    result = sender(tmp_path, client, auth).send_request_new_system()
    assert result["status_code"] == 200 and len(client.calls) == 2 and auth.applied == 2


def test_no_retry_without_refresh(tmp_path):
    client = FakeClient(response(401, text=""))
    assert sender(tmp_path, client, FakeAuth()).send_request_new_system()["status_code"] == 401
    assert len(client.calls) == 1


def test_unconsumed_live_data(tmp_path):
    with pytest.raises(Exception, match="Live data not fully consumed"):
        sender(tmp_path, FakeClient(), remaining="nope=1").send_request_new_system()
