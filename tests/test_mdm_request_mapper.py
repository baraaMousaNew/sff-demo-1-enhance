"""MDM users created over REST and used as the login/sender of the base SOAP transactions (no network)."""
import pytest

import utils.request_mapper.request_mapper as request_mapper
from functions.custom_functions import md5_base64
from tests.rest_fixtures import response
from utils.env_vars import EnvVar
from utils.request_mapper.request_mapper import MdmSoapRequest
from utils.request_mapper.request_mapper_context import do_requests
from utils.request_sender.send_request_context import SendRequestContext
from utils.request_sender.system_enums import Systems
from utils.rest.registry import reset_rest_registry
from utils.rest.send_rest_request import SendRestRequest
from utils.template_generator.template_generator import GetRequestTemplate

CHAINS = {
    "mdm person register": ["SendPersonRegister"],
    "mdm prior request": ["SendPersonRegister", "SendPriorRequest"],
    "mdm prior authorization": ["SendPersonRegister", "SendPriorRequest", "SendPriorAuthorization"],
    "mdm claim submission": ["SendPersonRegister", "SendPriorRequest", "SendClaimSubmission"],
    "mdm remittance advice": ["SendPersonRegister", "SendPriorRequest", "SendClaimSubmission",
                              "SendRemittanceAdvice"],
}
PAYER_SENDERS = {"SendPersonRegister", "SendPriorAuthorization", "SendRemittanceAdvice"}
UPLOAD_TEMPLATE = {"SendPersonRegister": "person register upload transaction",
                   "SendPriorRequest": "prior request upload transaction",
                   "SendPriorAuthorization": "prior authorization upload transaction",
                   "SendClaimSubmission": "claim submission upload transaction",
                   "SendRemittanceAdvice": "remittance advice upload transaction"}


class _NoErrors:
    def __init__(self, *args, **kwargs):
        pass

    def assert_no_errors(self):
        pass


@pytest.fixture
def sent(monkeypatch):
    reset_rest_registry()
    monkeypatch.delenv(EnvVar.USE_SPECIFIC_LOGIN, raising=False)
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, "full_scenario")
    # Prerequisite SOAP steps get a canned "<soap/>" response; their own success check is not under test.
    monkeypatch.setattr(request_mapper, "XMLAsserterContext", _NoErrors)
    senders = []

    def send_request(self, system, sender):
        senders.append(sender)
        if is_rest(sender):
            return response(200, {"results": [{"status": "SUCCESS"}]})
        return {"status_code": 200, "content": "<soap/>"}

    monkeypatch.setattr(SendRequestContext, "send_request", send_request)
    yield senders
    reset_rest_registry()


def run(name, live_data=None, preconditions=None):
    return do_requests(name, preconditions).do_request(system=Systems.NEW_SYSTEM, live_data=live_data)


def is_rest(sender):
    return isinstance(sender, SendRestRequest)


def envelope(sender):
    """(login, pwd) of the UploadTransaction envelope the sender builds from its remaining live data."""
    template, _, left = GetRequestTemplate().get_template_request(
        request_name=UPLOAD_TEMPLATE[type(sender).__name__],
        live_data=f"Body.UploadTransaction.fileContent=x;{sender.variables}")
    assert left in (None, "")
    values = {el.tag.split("}")[-1]: el.text for el in template.iter()}
    return values["login"], values["pwd"]


def license_of(user_body):
    return user_body["licenses"][0]["licenseNumber"]


@pytest.mark.parametrize("name", CHAINS)
def test_soap_steps_log_in_as_the_created_users(name, sent):
    _, _, template_flow = run(name)
    assert isinstance(do_requests(name, None), MdmSoapRequest)
    rest = [s.template for s in sent if is_rest(s)]
    soap = [s for s in sent if not is_rest(s)]
    assert [type(s).__name__ for s in soap] == CHAINS[name]

    payer = rest[0]
    provider = rest[1] if len(rest) > 1 else None
    assert license_of(payer) == "T001_Malaffi"
    if name == "mdm person register":
        assert len(rest) == 1
    else:
        assert license_of(provider) == "TF001_Malaffi"
        assert provider["username"] != payer["username"]
    assert [label for label, _ in template_flow][:len(rest)] == ["MdmUserAddPayer", "MdmUserAddProvider"][:len(rest)]

    for sender in soap:
        is_payer = type(sender).__name__ in PAYER_SENDERS
        user = payer if is_payer else provider
        login, pwd = envelope(sender)
        assert login == user["username"]
        assert md5_base64(pwd) == user["passwordHash"]           # the plain password whose hash MDM stored
        assert sender.template.find("Header/SenderID").text == license_of(user)
        if type(sender).__name__ != "SendPersonRegister":
            counterpart = provider if is_payer else payer
            assert sender.template.find("Header/ReceiverID").text == license_of(counterpart)


def test_specific_login_keeps_template_credentials(sent, monkeypatch):
    monkeypatch.setenv(EnvVar.USE_SPECIFIC_LOGIN, "true")
    run("mdm prior request")
    soap = [s for s in sent if not is_rest(s)]
    assert soap
    for sender in soap:
        assert "UploadTransaction.login" not in (sender.variables or "")
        assert envelope(sender)[1] == "Haad@2016"                # the password that goes with the specific login


def test_row_overrides_the_mdm_values(sent):
    _, template, _ = run("mdm person register", live_data="Header.SenderID=OTHER;Body.UploadTransaction.login=someone")
    assert template.find("Header/SenderID").text == "OTHER"
    assert envelope(sent[-1])[0] == "someone"


def test_overridden_mdm_username_becomes_the_soap_login(sent):
    run("mdm prior request", live_data="Header.ReceiverID=R1",
        preconditions="MdmUserAddProvider.username=HCP.FIXED;PersonRegister.Header.SenderID=S1")
    assert sent[1].template["username"] == "HCP.FIXED"
    assert envelope(sent[3])[0] == "HCP.FIXED"
    assert sent[3].template.find("Header/ReceiverID").text == "R1"         # Test Data overrides the under-test step
    assert sent[2].template.find("Header/SenderID").text == "S1"           # Precondition overrides a prerequisite


def test_unknown_precondition_prefix_still_fails(sent):
    with pytest.raises(Exception, match="Unconsumed precondition"):
        run("mdm prior request", preconditions="Ghost.x=1")


def test_single_request_creates_no_users(sent, monkeypatch):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, "single_api")
    _, template, template_flow = run("mdm prior request")
    assert len(sent) == 1 and type(sent[0]).__name__ == "SendPriorRequest"
    assert [label for label, _ in template_flow] == ["PriorRequest"]
    assert envelope(sent[0]) == ("MalaffiProvidertest", "Haad@2016")


def test_single_request_accepts_useradd_entries_without_sending_them(sent, monkeypatch):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, "single_api")
    run("mdm prior request", preconditions="MdmUserAddProvider.username=HCP.FIXED;PersonRegister.Header.SenderID=S1")
    assert [type(s).__name__ for s in sent] == ["SendPriorRequest"]
    with pytest.raises(Exception, match="Unconsumed precondition"):
        run("mdm person register", preconditions="MdmUserAddProvider.username=HCP.FIXED")   # no provider here
