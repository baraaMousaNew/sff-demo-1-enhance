"""The shipped MDM registry (resources/rest/mdm.json + json_templates/mdm/) built end to end, without network."""
import base64
import hashlib
import json
import re

import pytest

from functions.custom_functions import md5_base64, utc_now_iso, literal
from tests.rest_fixtures import response
from utils.env_vars import EnvVar
from utils.flow.flow_mapper import FlowMapper
from utils.request_mapper.request_mapper_context import do_requests
from utils.request_sender.system_enums import Systems
from utils.rest.registry import reset_rest_registry, rest_registry

ALL = ["mdm bulk users insert", "mdm useradd", "mdm useradd batch", "mdm licenseadd", "mdm licenseremove",
       "mdm licenserevoke", "mdm reset", "mdm userremove", "mdm userrevoke", "mdm useradd payer",
       "mdm useradd provider"]
SUCCESS = {"received": 1, "succeeded": 1, "failed": 0, "results": [{"status": "SUCCESS"}]}


@pytest.fixture(autouse=True)
def fresh_registry():
    reset_rest_registry()
    yield
    reset_rest_registry()


class RecordingContext:
    def __init__(self):
        self.sent = []

    def send_request(self, system, sender):
        self.sent.append(sender)
        return response(200, SUCCESS)


def run(name, monkeypatch, sequence="full_scenario", preconditions=None, live_data=None):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, sequence)
    context = RecordingContext()
    flow = FlowMapper(name, preconditions, sender_context=context)
    _, body, template_flow = flow.do_request(Systems.NEW_SYSTEM, live_data=live_data)
    return context.sent, body, template_flow


def test_custom_functions():
    assert md5_base64("secret") == base64.b64encode(hashlib.md5(b"secret").digest()).decode()
    assert len(md5_base64("x")) == 24 and md5_base64("x").endswith("==")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", utc_now_iso("90"))
    assert literal("T001_Malaffi") == "T001_Malaffi"


def test_registry_loads_all_transactions():
    assert sorted(rest_registry().transaction_names()) == sorted(ALL)
    for name in ALL:
        assert rest_registry().has(name)
        assert isinstance(do_requests(name, None), FlowMapper)


def test_useradd_body(monkeypatch):
    sent, body, template_flow = run("mdm useradd", monkeypatch)
    assert len(sent) == 1 and sent[0].prepared.path == "/users/credentials/useradd"
    assert "$vars" not in body and "password" not in body
    assert re.fullmatch(r"HCP\.AUTO-\d{8}", body["username"])
    assert re.fullmatch(r"AUTO-USERADD-\d{10}", body["requestId"])
    assert len(body["passwordHash"]) == 24 and body["passwordHash"].endswith("==")
    assert [l["licenseNumber"] for l in body["licenses"]] == ["T001_Malaffi", "T002_Malaffi"]
    assert "{{" not in json.dumps(body)


@pytest.mark.parametrize("name,path,licence", [
    ("mdm licenseadd", "/users/credentials/senders/licenseadd", "TF001_Malaffi"),
    ("mdm licenseremove", "/users/credentials/senders/licenseremove", "T001_Malaffi"),
    ("mdm licenserevoke", "/users/credentials/senders/licenserevoke", "T001_Malaffi"),
    ("mdm reset", "/users/credentials/reset", None),
    ("mdm userremove", "/users/credentials/revoke/userremove", None),
    ("mdm userrevoke", "/users/credentials/revoke/userrevoke", None),
])
def test_dependent_steps_target_the_created_user(monkeypatch, name, path, licence):
    sent, body, template_flow = run(name, monkeypatch)
    useradd = template_flow[0][1]
    assert [label for label, _ in template_flow][0] == "MdmUserAdd" and len(sent) == 2
    assert sent[1].prepared.path == path
    assert body["username"] == useradd["username"]
    assert body["requestId"] != useradd["requestId"]
    if licence:
        assert body["licenses"][0]["licenseNumber"] == licence
    if name == "mdm reset":
        assert body["passwordHash"] != useradd["passwordHash"]           # new password, no PASSWORD_REUSED
    assert "{{" not in json.dumps(body)


def test_precondition_and_test_data(monkeypatch):
    _, body, template_flow = run("mdm licenseremove", monkeypatch,
                                 preconditions="MdmUserAdd.<licenses[2]>=0",
                                 live_data="reason=x")
    assert len(template_flow[0][1]["licenses"]) == 1
    assert body["reason"] == "x"


def test_batch_repeat_regenerates_users(monkeypatch):
    _, body, _ = run("mdm useradd batch", monkeypatch, live_data="<users[1]>=3")
    usernames = [u["username"] for u in body["users"]]
    assert len(set(usernames)) == 3 and "$vars" not in body
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", body["sentAt"])


def test_bulk_insert(monkeypatch):
    sent, body, _ = run("mdm bulk users insert", monkeypatch, live_data="<users[1].passwordHash>=0")
    assert sent[0].prepared.path == "/users"
    assert "passwordHash" not in body["users"][0] and body["users"][0]["isLocked"] == "N"


def test_single_api_mode_sends_only_request_under_test(monkeypatch):
    sent, body, _ = run("mdm reset", monkeypatch, sequence="single_api", live_data="username=HCP.EXISTING.1")
    assert len(sent) == 1 and body["username"] == "HCP.EXISTING.1"
