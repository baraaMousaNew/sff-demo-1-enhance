import pytest

from tests.rest_fixtures import make_registry, service_config
from utils.env_vars import EnvVar
from utils.flow.flow_mapper import FlowMapper
from utils.flow.step_executor import StepExecutor
from utils.request_sender.system_enums import Systems


class FakeSender:
    def __init__(self, executor, template, remaining):
        self.executor, self.template, self.remaining = executor, template, remaining


class FakeExecutor(StepExecutor):
    def __init__(self, name, prefix, log, fail=False, captures=None):
        self.name, self.prefix, self.log, self.fail = name, prefix, log, fail
        self._captures = captures or {}

    def build(self, live_data, variables):
        variables = [] if variables is None else variables
        self.log.append(("build", self.name, live_data, [v["tag_variables"][0] for v in variables]))
        return {"step": self.name, "live": live_data}, variables, None

    def send_request_object(self, template, remaining_live_data):
        return FakeSender(self, template, remaining_live_data)

    def assert_ok(self, response):
        self.log.append(("assert_ok", self.name))
        if self.fail:
            raise AssertionError(f"{self.name} failed")

    def captures(self, response):
        return [{"tag_location": None, "tag_name": k, "tag_functions": [], "tag_values": [v], "tag_variables": [k]}
                for k, v in self._captures.items()]

    def create_asserter(self, response, system_index=1):
        return ("asserter", self.name, response, system_index)


class FakeFactory:
    def __init__(self, log, failing=(), captures=None):
        self.log, self.failing, self.captures = log, set(failing), captures or {}
        self.created = []

    def create(self, name):
        prefixes = {"demo create": "DemoCreate", "demo update": "DemoUpdate", "person register": "PersonRegister"}
        executor = FakeExecutor(name, prefixes[name], self.log, fail=name in self.failing,
                                captures=self.captures.get(name))
        self.created.append(executor)
        return executor


class FakeContext:
    def __init__(self, log):
        self.log = log

    def send_request(self, system, sender):
        self.log.append(("send", sender.executor.name, system))
        return {"response_of": sender.executor.name}


@pytest.fixture
def full_scenario(monkeypatch):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, "full_scenario")


def mapper(tmp_path, name, prerequisites=None, failing=(), captures=None):
    config = service_config(flows={"demo person": {"steps": ["demo update", "person register"]}})
    registry = make_registry(tmp_path, config)
    log = []
    flow = FlowMapper(name, prerequisites, registry=registry, factory=FakeFactory(log, failing, captures),
                      sender_context=FakeContext(log))
    return flow, log


def test_runs_chain_then_request_under_test(tmp_path, full_scenario):
    flow, log = mapper(tmp_path, "demo person", "DemoCreate.username=u1",
                       captures={"demo create": {"created_id": "7"}})
    response, template, template_flow = flow.do_request(Systems.NEW_SYSTEM, live_data="Person.Y=2")
    assert response == {"response_of": "person register"}
    assert template == {"step": "person register", "live": "Person.Y=2"}
    assert [label for label, _ in template_flow] == ["DemoCreate", "DemoUpdate", "PersonRegister"]
    builds = [entry for entry in log if entry[0] == "build"]
    assert builds[0][2] == "username=u1"
    assert builds[2] == ("build", "person register", "Person.Y=2", ["created_id"])   # capture visible later
    assert ("assert_ok", "person register") not in log                               # under test isn't pre-asserted
    assert flow.create_asserter(response, 2) == ("asserter", "person register", response, 2)


def test_precondition_for_soap_prerequisite_step(tmp_path, full_scenario):
    config = service_config()
    config["transactions"]["demo create"]["chain"] = ["person register"]
    registry = make_registry(tmp_path, config)
    log = []
    flow = FlowMapper("demo create", "PersonRegister.Person.X=1", registry=registry, factory=FakeFactory(log),
                      sender_context=FakeContext(log))
    flow.do_request(Systems.NEW_SYSTEM)
    assert log[0] == ("build", "person register", "Person.X=1", [])


def test_failing_prerequisite_stops_flow(tmp_path, full_scenario):
    flow, log = mapper(tmp_path, "demo update", failing={"demo create"})
    with pytest.raises(AssertionError, match="demo create failed"):
        flow.do_request(Systems.NEW_SYSTEM)
    assert ("send", "demo update", Systems.NEW_SYSTEM) not in log


@pytest.mark.parametrize("preconditions", ["Unknown.x=1",
                                           "PersonRegister.Person.X=1"])   # request under test: use Test Data
def test_unconsumed_preconditions(tmp_path, full_scenario, preconditions):
    flow, _ = mapper(tmp_path, "demo person", preconditions)
    with pytest.raises(Exception, match="Unconsumed precondition entries"):
        flow.do_request(Systems.NEW_SYSTEM)


def test_single_request_mode_sends_only_request_under_test(tmp_path, monkeypatch):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, "single_api")
    flow, log = mapper(tmp_path, "demo person")
    _, _, template_flow = flow.do_request(Systems.NEW_SYSTEM)
    assert [e for e in log if e[0] == "send"] == [("send", "person register", Systems.NEW_SYSTEM)]
    assert [label for label, _ in template_flow] == ["PersonRegister"]


def test_repeated_steps_get_numbered_prefixes(tmp_path, full_scenario):
    config = service_config(flows={"twice": {"steps": ["demo create", "demo create", "person register"]}})
    registry = make_registry(tmp_path, config)
    log = []
    flow = FlowMapper("twice", "DemoCreate.a=1;DemoCreate[2].a=2", registry=registry, factory=FakeFactory(log),
                      sender_context=FakeContext(log))
    _, _, template_flow = flow.do_request(Systems.NEW_SYSTEM)
    assert [label for label, _ in template_flow] == ["DemoCreate", "DemoCreate[2]", "PersonRegister"]
    assert [e[2] for e in log if e[0] == "build"][:2] == ["a=1", "a=2"]


def test_second_call_resends_built_templates(tmp_path, full_scenario):
    flow, log = mapper(tmp_path, "demo update")
    first = flow.do_request(Systems.NEW_SYSTEM)
    builds_before = sum(1 for e in log if e[0] == "build")
    second = flow.do_request(Systems.OLD_SYSTEM)
    assert sum(1 for e in log if e[0] == "build") == builds_before
    assert [e for e in log if e[0] == "send"][-2:] == [("send", "demo create", Systems.OLD_SYSTEM),
                                                      ("send", "demo update", Systems.OLD_SYSTEM)]
    assert first[1] == second[1]
