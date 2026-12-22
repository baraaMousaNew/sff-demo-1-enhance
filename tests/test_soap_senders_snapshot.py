"""Snapshot of what every SOAP sender in utils/request_sender/send_request.py does (no network).

Each sender is run through every system method it has (old, new, dual systems, dual old system), under several
environment settings, with the upload-envelope template, the HTTP client, zipping and file names faked. Recorded:
the envelope templates built and the live data they get, every Allure step and attachment (name, type, content),
every request sent (URL, SOAP action, body) and what the method returns or raises. The CSV and Azure reports find
the request, response and URL attachments by the IDs in their names, so those must not change.

Rebuild only for an intended change, and review the diff of tests/snapshots/soap_senders.json:

    UPDATE_SENDER_SNAPSHOT=1 python -m pytest tests/test_soap_senders_snapshot.py
"""
import contextlib
import inspect
import json
import os
import types
import xml.etree.ElementTree as ET

import allure
import pytest

import utils.request_sender.send_request as send_request
from utils.env_vars import EnvVar
from utils.request_sender.send_request import SendDualSystemRequest, SendRequest
from utils.template_generator.template_generator import GetRequestTemplate

SNAPSHOT = os.path.join(os.path.dirname(__file__), "snapshots", "soap_senders.json")
UPDATE = os.environ.get("UPDATE_SENDER_SNAPSHOT") == "1"
NS = "urn:test:ns1"

ENVIRONMENTS = {
    "pte, new default": {EnvVar.TARGET_ENVIRONMENT: "pte"},
    "production, new uat, specific login": {EnvVar.TARGET_ENVIRONMENT: "production",
                                            EnvVar.NEW_TARGET_ENVIRONMENT: "uat",
                                            EnvVar.USE_SPECIFIC_LOGIN: "true", EnvVar.PAYER_VALUE: "PAYER-LOGIN",
                                            EnvVar.PROVIDER_VALUE: "PROVIDER-LOGIN", EnvVar.TPA_VALUE: "TPA-LOGIN",
                                            EnvVar.PHARMACY_VALUE: "PHARMACY-LOGIN"},
    "new custom": {EnvVar.NEW_TARGET_ENVIRONMENT: "custom", EnvVar.NEW_TARGET_URL: "https://custom.example/ws"},
}
LIVE_DATA = {"no live data": None, "live data": "Body.UploadTransaction.extra=1"}
METHODS = ["send_request_old_system", "send_request_new_system", "send_request_dual_systems",
           "send_request_dual_old_system"]


def senders():
    """The concrete Send* classes (the shared bases are not senders themselves)."""
    return sorted(name for name, cls in inspect.getmembers(send_request, inspect.isclass)
                  if issubclass(cls, SendRequest) and cls.__module__ == send_request.__name__
                  and name.startswith("Send") and not inspect.isabstract(cls))


def template(tag="Transaction"):
    """A template with the ns1 namespace declaration the senders read the SOAP action namespace from."""
    root = ET.Element(tag, {"xmlns:ns1": NS})
    ET.SubElement(root, f"{{{NS}}}login").text = "template-login"
    ET.SubElement(root, "Body").text = "body"
    return root


class Recorder:
    def __init__(self, leftover):
        self.events = []
        self.leftover = leftover
        self.responses = 0

    def get_template_request(self, _, request_name, variables=None, live_data=None, prerequisites=None,
                             health_checker=None):
        self.events.append(f"envelope {request_name!r} live_data={live_data!r}")
        return template(f"Envelope-{request_name}"), None, self.leftover

    def send(self, _, url, xml_body, soap_action):
        self.responses += 1
        self.events.append(f"POST {url} action={soap_action} body={xml_body}")
        return {"status_code": 200, "content": f"<response n='{self.responses}'/>"}

    @contextlib.contextmanager
    def step(self, title):
        self.events.append(f"step {title}")
        yield
        self.events.append("end step")

    def attach(self, body, name=None, attachment_type=None, **kwargs):
        kind = getattr(attachment_type, "name", attachment_type)
        self.events.append(f"attach {name!r} {kind}: {body}")


@pytest.fixture
def recorder(monkeypatch):
    holder = {}

    def make(leftover=None):
        rec = Recorder(leftover)
        holder["rec"] = rec
        return rec

    monkeypatch.setattr(GetRequestTemplate, "get_template_request",
                        lambda self, *a, **kw: holder["rec"].get_template_request(self, *a, **kw))
    monkeypatch.setattr(send_request.APIClient, "send_request", lambda self, **kw: holder["rec"].send(self, **kw))
    monkeypatch.setattr(send_request, "allure", types.SimpleNamespace(
        step=lambda title: holder["rec"].step(title), attach=lambda *a, **kw: holder["rec"].attach(*a, **kw),
        attachment_type=allure.attachment_type))
    monkeypatch.setattr(send_request, "generate_filename", lambda extension="xml", **kw: f"file.{extension}")
    monkeypatch.setattr(send_request, "zip_file", lambda *a, **kw: b"zip-of-one", raising=False)
    monkeypatch.setattr(send_request, "zip_files", lambda *a, **kw: b"zip-of-" + str(len(a)).encode(), raising=False)
    return make


def record(make, monkeypatch, sender_name, method, env, live_data, leftover=None):
    for key in {k for e in ENVIRONMENTS.values() for k in e} | {EnvVar.NEW_TARGET_URL}:
        monkeypatch.delenv(key, raising=False)
    for key, value in ENVIRONMENTS[env].items():
        monkeypatch.setenv(key, value)
    rec = make(leftover)
    sender = getattr(send_request, sender_name)(template(), LIVE_DATA[live_data])
    try:
        result = getattr(sender, method)()
    except Exception as e:
        return {"events": rec.events, "error": f"{type(e).__name__}: {e}"}
    return {"events": rec.events, "returns": result}


def describe(make, monkeypatch, sender_name):
    cls = getattr(send_request, sender_name)
    methods = [m for m in METHODS if m in METHODS[:2] or issubclass(cls, SendDualSystemRequest)]
    out = {}
    for method in methods:
        for env in ENVIRONMENTS:
            for live in LIVE_DATA:
                out[f"{method} | {env} | {live}"] = record(make, monkeypatch, sender_name, method, env, live)
        out[f"{method} | leftover live data"] = record(make, monkeypatch, sender_name, method, "pte, new default",
                                                       "live data", leftover="Body.Unknown=1")
    return out


def load():
    if not os.path.exists(SNAPSHOT):
        return None
    with open(SNAPSHOT, encoding="utf-8") as f:
        return json.load(f)


def test_build_snapshot(recorder, monkeypatch):
    if not UPDATE:
        pytest.skip("set UPDATE_SENDER_SNAPSHOT=1 to rebuild tests/snapshots/soap_senders.json")
    snapshot = {name: describe(recorder, monkeypatch, name) for name in senders()}
    with open(SNAPSHOT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(snapshot, f, indent=1, ensure_ascii=False)
        f.write("\n")


def test_every_sender_is_in_the_snapshot():
    snapshot = load()
    assert snapshot is not None, "no snapshot: run with UPDATE_SENDER_SNAPSHOT=1"
    assert senders() == sorted(snapshot)


@pytest.mark.skipif(UPDATE, reason="rebuilding the snapshot")
@pytest.mark.parametrize("name", senders())
def test_sender_is_unchanged(name, recorder, monkeypatch):
    snapshot = load()
    assert snapshot is not None and name in snapshot, "rebuild the snapshot with UPDATE_SENDER_SNAPSHOT=1"
    actual = describe(recorder, monkeypatch, name)
    for key, expected in snapshot[name].items():
        assert actual.get(key) == expected, f"{name} / {key} changed"
    assert set(actual) == set(snapshot[name])
