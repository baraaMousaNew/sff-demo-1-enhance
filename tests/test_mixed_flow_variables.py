"""REST <-> SOAP variable sharing through the real template pipelines (no network)."""
import xml.etree.ElementTree as ET

import pytest

from tests.rest_fixtures import make_registry, response, service_config
from utils.env_vars import EnvVar
from utils.flow.flow_mapper import FlowMapper
from utils.flow.rest_step_executor import RestStepExecutor
from utils.flow.soap_step_catalog import get_soap_step
from utils.flow.soap_step_executor import SoapStepExecutor
from utils.flow.step_executor_factory import StepExecutorFactory
from utils.request_sender.system_enums import Systems


def text(template, path):
    return template.find(path).text


def test_rest_generated_variable_used_in_soap_template_and_live_data(tmp_path):
    registry = make_registry(tmp_path)
    rest = RestStepExecutor(registry.get_transaction("demo create"))
    body, variables, _ = rest.build(None, None)

    soap = SoapStepExecutor(get_soap_step("person register"))
    template, variables, remaining = soap.build("Person.FirstNameEn={{VAR.username}}", variables)
    assert text(template, "Person/FirstNameEn") == body["username"]
    # the SOAP template's own variables still work, and REST records were left alone by the XML decorators
    assert text(template, "Person/Member/RelationToEmiratesIDNumber") == text(template, "Person/EmiratesIDNumber")
    assert body["username"] in [v for r in variables for v in r["tag_values"]]
    assert remaining in (None, "")


def test_captured_value_used_in_soap_step(tmp_path):
    registry = make_registry(tmp_path)
    rest = RestStepExecutor(registry.get_transaction("demo create"))
    _, variables, _ = rest.build(None, None)
    variables.extend(rest.captures(response(200, {"results": [{"id": 9876, "status": "SUCCESS"}]})))
    template, _, _ = SoapStepExecutor(get_soap_step("person register")).build(
        "Person.PassportNumber=P{{VAR.created_id}}", variables)
    assert text(template, "Person/PassportNumber") == "P9876"


def test_soap_variable_used_in_rest_step(tmp_path):
    templates = {"create.json": {"emiratesId": "{{VAR.emirates_id}}"}, "update.json": {}}
    registry = make_registry(tmp_path, templates=templates)
    template, variables, _ = SoapStepExecutor(get_soap_step("person register")).build(None, None)
    body, _, _ = RestStepExecutor(registry.get_transaction("demo create")).build(None, variables)
    assert body["emiratesId"] == text(template, "Person/EmiratesIDNumber")


def test_capture_errors(tmp_path):
    rest = RestStepExecutor(make_registry(tmp_path).get_transaction("demo create"))
    with pytest.raises(AssertionError, match="Capture 'created_id'"):
        rest.captures(response(200, {"results": []}))
    with pytest.raises(AssertionError, match="not JSON"):
        rest.captures(response(200, text="<xml/>"))


class RecordingContext:
    """Stands in for SendRequestContext: records what each sender would send and returns canned responses."""

    def __init__(self):
        self.sent = []

    def send_request(self, system, sender):
        self.sent.append(sender)
        if hasattr(sender, "prepared"):           # REST
            return response(200, {"results": [{"id": "ID-1", "status": "SUCCESS"}]})
        return {"status_code": 200, "content": "<soap/>"}


def test_full_flow_rest_then_soap(tmp_path, monkeypatch):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, "full_scenario")
    config = service_config(flows={"demo person": {"steps": ["demo update", "person register"]}})
    registry = make_registry(tmp_path, config)
    context = RecordingContext()
    flow = FlowMapper("demo person", "DemoCreate.licenses[1].facilityNameEn=Clinic A",
                      registry=registry, factory=StepExecutorFactory(registry), sender_context=context)
    _, template, template_flow = flow.do_request(Systems.NEW_SYSTEM,
                                                 live_data="Person.FirstNameEn={{VAR.username}}")
    create_body = template_flow[0][1]
    update_sender = context.sent[1]
    assert create_body["licenses"][0]["facilityNameEn"] == "Clinic A"
    assert update_sender.prepared.path == "/users/ID-1"                # captured id in the URL
    assert update_sender.prepared.body["note"] == "for ID-1"
    assert text(template, "Person/FirstNameEn") == create_body["username"]
    assert type(context.sent[2]).__name__ == "SendPersonRegister"
    assert isinstance(template, ET.Element)
