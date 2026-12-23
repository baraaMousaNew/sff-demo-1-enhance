"""Behaviour fixed after the mapper refactor (each was kept as it was until then, see git history):

- 'claim submission (<test data>)' now also applies the row's Test Data (after the brackets) and its Precondition.
- 'prior request multiple xmls' hands its sender what the template left of the Test Data, like every other mapper.
- 'remittance advice tpa' in single API sends the TPA isolated template with the TPA sender.
- An Assertion-tab Precondition's lines above its last line reach a non-Assertion transaction as its Precondition
  entries (they used to arrive as a Python list and crash).
"""
import contextlib
import types

import pytest

from utils.env_vars import EnvVar
from utils.request_mapper import request_mapper
from utils.request_mapper.request_mapper_context import do_assertion_requests, do_requests
from utils.request_sender.send_request import SendRemittanceAdviceTPA
from utils.request_sender.send_request_context import SendRequestContext
from utils.request_sender.system_enums import Systems
from utils.template_generator.template_generator import GetRequestTemplate


class Template:
    def __init__(self, name):
        self.tag = name


@pytest.fixture
def calls(monkeypatch):
    calls = {"templates": [], "sent": []}

    def get_template_request(self, request_name, variables=None, live_data=None, prerequisites=None, **kw):
        calls["templates"].append((request_name, live_data))
        return Template(request_name), [], f"left({request_name})"

    def send_request(self, system, sender):
        calls["sent"].append((type(sender).__name__, sender.variables))
        return {"content": "<ok/>", "request_xml": "<request/>"}

    monkeypatch.setattr(GetRequestTemplate, "get_template_request", get_template_request)
    monkeypatch.setattr(SendRequestContext, "send_request", send_request)
    monkeypatch.setattr(request_mapper, "XMLAsserterContext",
                        lambda *a, **kw: types.SimpleNamespace(assert_no_errors=lambda: None))
    monkeypatch.setattr(request_mapper, "allure", types.SimpleNamespace(step=lambda *_: contextlib.nullcontext()))
    monkeypatch.setattr(request_mapper, "get_transaction_from_request", lambda tag: tag)
    return calls


@pytest.fixture
def full_scenario(monkeypatch):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, "full_scenario")


@pytest.fixture
def single_api(monkeypatch):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, "single_api")


def test_claim_submission_with_brackets_takes_the_row_test_data_and_precondition(calls, full_scenario):
    mapper = do_requests("claim submission (Claim.ID=FROM-BRACKETS)", "PersonRegister.Person.FirstNameEn=Ali")
    mapper.do_request(Systems.NEW_SYSTEM, live_data="Claim.Gross=10")
    assert calls["templates"] == [("person register", "Person.FirstNameEn=Ali"),
                                  ("prior request", None),
                                  ("claim submission", "Claim.ID=FROM-BRACKETS;Claim.Gross=10")]


def test_claim_submission_with_brackets_rejects_unknown_precondition_entries(calls, full_scenario):
    with pytest.raises(Exception, match="Unconsumed precondition entries"):
        do_requests("claim submission (Claim.ID=X)", "RemittanceAdvice.a=1").do_request(Systems.NEW_SYSTEM)


def test_prior_request_multiple_xmls_sender_gets_the_template_leftover(calls, full_scenario):
    do_requests("prior request multiple xmls", None).do_request(Systems.NEW_SYSTEM, live_data="Header.SenderID=X")
    assert calls["sent"][-1] == ("SendPriorRequestMultipleXmls", "left(prior request)")


def test_remittance_advice_tpa_single_api_is_tpa(calls, single_api):
    mapper = do_requests("remittance advice tpa", None)
    mapper.do_request(Systems.NEW_SYSTEM)
    assert calls["templates"] == [("remittance advice tpa isolated", None)]
    assert calls["sent"] == [(SendRemittanceAdviceTPA.__name__, "left(remittance advice tpa isolated)")]


def test_assertion_precondition_lines_reach_the_upstream_transaction(calls, full_scenario):
    precondition = "PersonRegister.Person.FirstNameEn=Ali\nPriorRequest.Header.SenderID=X\nprior authorization"
    response, upstream_template, upload = do_assertion_requests("search transactions", precondition) \
        .do_request(Systems.NEW_SYSTEM)
    assert calls["templates"][:3] == [("person register", "Person.FirstNameEn=Ali"),
                                      ("prior request", "Header.SenderID=X"),
                                      ("prior authorization", None)]
    assert calls["templates"][-1] == ("search transactions", None)
    assert upstream_template.tag == "prior authorization"


def test_assertion_request_without_precondition_runs_nothing_first(calls, full_scenario):
    response, upstream_template, upload = do_assertion_requests("get new transactions", None) \
        .do_request(Systems.NEW_SYSTEM, live_data="Body.x=1")
    assert calls["templates"] == [("get new transactions", "Body.x=1")]
    assert (upstream_template, upload) == (None, None)
