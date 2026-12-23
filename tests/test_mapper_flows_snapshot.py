"""Snapshot of what every SOAP and MDM REST request mapper does today (no network, no real templates).

Each request name is run through do_requests / do_assertion_requests with template building, sending and the
prerequisite success check replaced by recorders. The recorded flow is compared with tests/snapshots/mapper_flows.json:

  - which mapper class a request name routes to
  - every template built: request name, the variables and live data it gets, the prerequisite mappings it gets
  - every request sent: sender class, template, live data
  - every prerequisite success check, and every Allure step title
  - what do_request returns (response, template, template_flow labels)
  - which Precondition prefixes each flow accepts, and which step each one reaches

All in both execution sequences (full_scenario and single API).

Tokens: T<n> is the n-th template built, V<n> its variables, L<n> the live data it left over; R<n> is the n-th
response. A refactor of the mappers must leave this file unchanged. When a change of behaviour is intended, rebuild it:

    UPDATE_MAPPER_SNAPSHOT=1 python -m pytest tests/test_mapper_flows_snapshot.py

and review the diff of tests/snapshots/mapper_flows.json before committing it.

The COC mappers and the SOAP-as-MDM-user mappers (MdmSoapRequest) need real response and template content, so
they are covered by test_coc_transactions.py and test_mdm_request_mapper.py and listed here for routing only.
"""
import contextlib
import json
import os
import types

import allure
import pytest

import utils.request_mapper.request_mapper as request_mapper
from utils.env_vars import EnvVar
from utils.request_mapper.request_mapper import (AbstractAssertionRequestMapper, CocRequest, DefaultAbstractRequest,
                                                 MdmSoapRequest)
from utils.request_mapper.request_mapper_context import do_assertion_requests, do_requests
from utils.request_sender.send_request_context import SendRequestContext
from utils.request_sender.system_enums import Systems
from utils.template_generator.requests_name_enums import RequestPrefix, RequestsName
from utils.template_generator.template_generator import GetRequestTemplate

SNAPSHOT = os.path.join(os.path.dirname(__file__), "snapshots", "mapper_flows.json")
UPDATE = os.environ.get("UPDATE_MAPPER_SNAPSHOT") == "1"

FULL, SINGLE = "full_scenario", "single_api"
ROW_LIVE_DATA = "Row.value=1"
# Precondition prefixes a flow could take; each is probed as <prefix>.probe=1, <prefix>[2].probe=1 and [3].
PREFIXES = [p.value for p in RequestPrefix if not p.name.startswith(("coc_", "request_coc"))]
PROBES = [p for prefix in PREFIXES for p in (prefix, f"{prefix}[2]", f"{prefix}[3]")] + ["Ghost"]

# Request names routed by a pattern rather than an exact name.
EXTRA_NAMES = ["claim submission (Claim.ID=CLAIM-1)", "PRIOR REQUEST"]
# Assertion mappers run once without a precondition and once after each of these upload flows.
ASSERTION_PRECONDITIONS = [None, "person register", "prior request", "claim submission",
                           "claim submission\nset transaction downloaded"]


# --- recorders ---------------------------------------------------------------------------------------------------

class FakeTemplate:
    """Stands in for a built template. Its tag is the request name, so get_transaction_from_request is faked too."""

    def __init__(self, token, request_name):
        self.token = token
        self.tag = request_name


class Recorder:
    def __init__(self):
        self.events = []
        self.templates = 0
        self.responses = 0

    def token(self, value):
        if isinstance(value, FakeTemplate):
            return value.token
        if isinstance(value, dict) and "_token" in value:
            return value["_token"]
        if isinstance(value, (list, tuple)):
            return [self.token(v) for v in value]
        if callable(value):
            return f"fn:{value.__name__}"
        return value

    def get_template_request(self, _, request_name, variables=None, live_data=None, prerequisites=None,
                             health_checker=None):
        self.templates += 1
        n = self.templates
        entry = f"template {request_name!r} variables={self.token(variables)} live_data={live_data!r}"
        if prerequisites is not None:
            mappings = [f"{self.token(p['source'])}.{self.token(p['from'])}->{p['to']}"
                        + (f" via {self.token(p['process'])}" if p.get('process') else "") for p in prerequisites]
            entry += f" prerequisites={mappings}"
        self.events.append(f"{entry} => T{n}")
        return FakeTemplate(f"T{n}", request_name), f"V{n}", f"L{n}"

    def send_request(self, _, system, sender):
        self.responses += 1
        token = f"R{self.responses}"
        self.events.append(f"send {type(sender).__name__} template={self.token(sender.template)} "
                           f"live_data={sender.variables!r} system={system.name} => {token}")
        return {"_token": token, "status_code": 200, "content": f"content-{token}", "request_xml": f"xml-{token}"}

    def asserter(self, kind):
        recorder = self

        class _Asserter:
            def __init__(self, response, *args, **kwargs):
                self.response = response

            def assert_no_errors(self):
                recorder.events.append(f"check {kind} {recorder.token(self.response)}")

        return _Asserter

    @contextlib.contextmanager
    def step(self, title):
        self.events.append(f"step {title!r}")
        yield


@pytest.fixture
def recorder(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(GetRequestTemplate, "get_template_request",
                        lambda self, *a, **kw: rec.get_template_request(self, *a, **kw))
    monkeypatch.setattr(SendRequestContext, "send_request", lambda self, *a, **kw: rec.send_request(self, *a, **kw))
    monkeypatch.setattr(request_mapper, "XMLAsserterContext", rec.asserter("xml"))
    monkeypatch.setattr(request_mapper, "JsonAsserterContext", rec.asserter("json"))
    monkeypatch.setattr(request_mapper, "allure", types.SimpleNamespace(
        step=rec.step, attach=lambda *a, **kw: None, attachment_type=allure.attachment_type))
    monkeypatch.setattr(request_mapper, "get_transaction_from_request", lambda tag: f"tx({tag})")
    return rec


# --- running a flow ----------------------------------------------------------------------------------------------

def _flow_names():
    names = [n.value for n in RequestsName] + EXTRA_NAMES
    return [n for n in names if _kind(n) in ("upload", "assertion")]


def _route(name):
    mapper = do_assertion_requests(name, None)
    if isinstance(mapper, DefaultAbstractRequest):
        mapper = do_requests(name, None)
    return mapper


def _kind(name):
    mapper = _route(name)
    if isinstance(mapper, DefaultAbstractRequest):
        return "unrouted"
    if isinstance(mapper, (MdmSoapRequest, CocRequest)):
        return "routing only"
    if isinstance(mapper, AbstractAssertionRequestMapper):
        return "assertion"
    return "upload"


def _record(recorder, monkeypatch, name, sequence, preconditions, live_data=ROW_LIVE_DATA):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, sequence)
    recorder.events, recorder.templates, recorder.responses = [], 0, 0
    mapper = do_assertion_requests(name, preconditions)
    if isinstance(mapper, DefaultAbstractRequest):
        mapper = do_requests(name, preconditions)
    try:
        response, template, third = mapper.do_request(system=Systems.NEW_SYSTEM, live_data=live_data)
    except Exception as e:      # recorded: which flows reject which input is part of the behaviour
        return {"events": recorder.events, "error": f"{type(e).__name__}: {e}"}
    if isinstance(mapper, AbstractAssertionRequestMapper):
        returned = {"response": recorder.token(response), "precondition_template": recorder.token(template),
                    "upload_response": recorder.token(third)}
    else:
        returned = {"response": recorder.token(response), "template": recorder.token(template),
                    "template_flow": [f"{label}={recorder.token(t)}" for label, t in third]}
    return {"events": recorder.events, "returns": returned}


def _describe(recorder, monkeypatch, name):
    mapper = _route(name)
    result = {"class": type(mapper).__name__}
    if isinstance(mapper, AbstractAssertionRequestMapper):
        for precondition in ASSERTION_PRECONDITIONS:
            for sequence in (FULL, SINGLE):
                key = f"{sequence} after {precondition!r}"
                result[key] = _record(recorder, monkeypatch, name, sequence, precondition)
        return result

    for sequence in (FULL, SINGLE):
        result[sequence] = _record(recorder, monkeypatch, name, sequence, None)
        accepted, rejected = [], []
        for probe in PROBES:
            outcome = _record(recorder, monkeypatch, name, sequence, f"{probe}.probe=1")
            (rejected if "error" in outcome else accepted).append(probe)
        result[f"{sequence} accepted precondition prefixes"] = accepted
        if accepted:
            routed = ";".join(f"{probe}.probe={probe}" for probe in accepted)
            result[f"{sequence} with every accepted prefix"] = _record(recorder, monkeypatch, name, sequence, routed)
    return result


def _routing_table():
    return {n: type(_route(n)).__name__ for n in [r.value for r in RequestsName] + EXTRA_NAMES}


# --- tests -------------------------------------------------------------------------------------------------------

def _load():
    if not os.path.exists(SNAPSHOT):
        return None
    with open(SNAPSHOT, encoding="utf-8") as f:
        return json.load(f)


def test_build_snapshot(recorder, monkeypatch):
    """Only with UPDATE_MAPPER_SNAPSHOT=1: writes the snapshot from the current code."""
    if not UPDATE:
        pytest.skip("set UPDATE_MAPPER_SNAPSHOT=1 to rebuild tests/snapshots/mapper_flows.json")
    snapshot = {"routing": _routing_table(),
                "flows": {name: _describe(recorder, monkeypatch, name) for name in _flow_names()}}
    os.makedirs(os.path.dirname(SNAPSHOT), exist_ok=True)
    with open(SNAPSHOT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(snapshot, f, indent=1, ensure_ascii=False)
        f.write("\n")


def test_routing_is_unchanged():
    snapshot = _load()
    assert snapshot is not None, "no snapshot: run with UPDATE_MAPPER_SNAPSHOT=1"
    assert _routing_table() == snapshot["routing"]


def test_every_flow_is_in_the_snapshot():
    snapshot = _load()
    assert snapshot is not None, "no snapshot: run with UPDATE_MAPPER_SNAPSHOT=1"
    assert sorted(_flow_names()) == sorted(snapshot["flows"])


@pytest.mark.skipif(UPDATE, reason="rebuilding the snapshot")
@pytest.mark.parametrize("name", _flow_names())
def test_flow_is_unchanged(name, recorder, monkeypatch):
    snapshot = _load()
    assert snapshot is not None, "no snapshot: run with UPDATE_MAPPER_SNAPSHOT=1"
    assert name in snapshot["flows"], f"'{name}' is not in the snapshot: rebuild it and review the diff"
    expected = snapshot["flows"][name]
    actual = _describe(recorder, monkeypatch, name)
    for key in expected:
        assert actual.get(key) == expected[key], f"{name} / {key} changed"
    assert set(actual) == set(expected)
