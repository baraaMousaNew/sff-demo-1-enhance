"""Base SOAP transactions sent as MDM users created over REST.

Each mapper here is the existing SOAP mapper (PersonRegister, PriorRequest, ...) with one step added in front:
create a payer user and/or a provider user through MDM, then hand the base mapper each step's login, password,
SenderID and ReceiverID as ordinary live data. The SOAP chain itself is the unchanged base mapper.
"""
import os
from dataclasses import dataclass

import allure

from utils.asserter.json_asserter import JsonAsserterContext
from utils.env_vars import EnvVar
from utils.request_mapper.request_mapper import PersonRegister, PriorRequest, PriorAuthorization, ClaimSubmission, \
    RemittanceAdvice, extract_step_live_data
from utils.request_sender.send_mdm_request import SendMdmUserAdd
from utils.request_sender.send_request_context import SendRequestContext
from utils.template_generator.requests_name_enums import RequestPrefix, RequestsName
from utils.template_generator.template_generator import GetRequestTemplate

PAYER = "payer"
PROVIDER = "provider"
USERADD = {  # role -> (request name, Precondition prefix)
    PAYER: (RequestsName.mdm_useradd_payer.value, RequestPrefix.mdm_useradd_payer.value),
    PROVIDER: (RequestsName.mdm_useradd_provider.value, RequestPrefix.mdm_useradd_provider.value),
}


@dataclass(frozen=True)
class MdmUser:
    username: str
    password: str
    license: str


def create_mdm_user(system, role, live_data=None, record=None) -> MdmUser:
    """Send 'mdm useradd <role>' and return the created user. Fails the row if MDM rejects it."""
    request_name, prefix = USERADD[role]
    with allure.step(f"Get {request_name} request"):
        template, variables, live_data = GetRequestTemplate().get_template_request(request_name=request_name,
                                                                                  live_data=live_data)
    if record:
        record(prefix, template)
    response = SendRequestContext().send_request(system, SendMdmUserAdd(template, live_data))
    JsonAsserterContext(response, SendMdmUserAdd.profile()).assert_no_errors()
    # username/license are read from the body sent, so a Precondition override of them is used for the SOAP login.
    password = next(r["tag_values"][0] for r in variables if r.get("tag_variables") == ["password"])
    return MdmUser(template["username"], password, template["licenses"][0]["licenseNumber"])


def soap_login_entries(sender: MdmUser, receiver: MdmUser = None, prefix="") -> str:
    """Live data that makes a SOAP step log in and send as `sender` (and address `receiver`)."""
    entries = []
    if os.environ.get(EnvVar.USE_SPECIFIC_LOGIN) != "true":
        # With a specific login the sender swaps the login, so the template password that goes with it is kept.
        entries += [f"Body.UploadTransaction.login={sender.username}", f"Body.UploadTransaction.pwd={sender.password}"]
    entries.append(f"Header.SenderID={sender.license}")
    if receiver:
        entries.append(f"Header.ReceiverID={receiver.license}")
    return ";".join(prefix + entry for entry in entries)


def _join(*parts):
    return ";".join(p.strip(";") for p in parts if p and p.strip(";")) or None


class MdmUsersMixin:
    """Put before a base SOAP mapper. `steps` lists (step prefix, sender role, receiver role) in chain order; the
    last one is the request under test. Our entries go before the row's, so the Excel row still overrides them."""
    steps = ()

    def __init__(self, prerequisites):
        super().__init__(prerequisites)
        self.users = None

    def do_request(self, system, live_data=None):
        if self._should_use_single_request():
            # Only the request under test runs, with its isolated template and template credentials.
            return super().do_request(system=system, live_data=live_data)
        if self.users is None:
            self.users = {}
            for role in (PAYER, PROVIDER):
                if any(role in (sender, receiver) for _, sender, receiver in self.steps):
                    _, prefix = USERADD[role]
                    user_live_data, self.prerequisites = extract_step_live_data(self.prerequisites, prefix)
                    self.users[role] = create_mdm_user(system, role, user_live_data, record=self._record_template)
            *chain, (_, sender, receiver) = self.steps
            self.prerequisites = _join(*(self._entries(s, r, f"{prefix}.") for prefix, s, r in chain),
                                       self.prerequisites)
            self._under_test_entries = self._entries(sender, receiver)
        return super().do_request(system=system, live_data=_join(self._under_test_entries, live_data))

    def _entries(self, sender, receiver, prefix=""):
        return soap_login_entries(self.users[sender], self.users.get(receiver), prefix)


_PR = RequestPrefix.person_register.value
_PRQ = RequestPrefix.prior_request.value
_CS = RequestPrefix.claim_submission.value


class MdmPersonRegister(MdmUsersMixin, PersonRegister):
    steps = ((_PR, PAYER, None),)


class MdmPriorRequest(MdmUsersMixin, PriorRequest):
    steps = ((_PR, PAYER, None), (_PRQ, PROVIDER, PAYER))


class MdmPriorAuthorization(MdmUsersMixin, PriorAuthorization):
    steps = ((_PR, PAYER, None), (_PRQ, PROVIDER, PAYER), (RequestPrefix.prior_authorization.value, PAYER, PROVIDER))


class MdmClaimSubmission(MdmUsersMixin, ClaimSubmission):
    steps = ((_PR, PAYER, None), (_PRQ, PROVIDER, PAYER), (_CS, PROVIDER, PAYER))


class MdmRemittanceAdvice(MdmUsersMixin, RemittanceAdvice):
    steps = ((_PR, PAYER, None), (_PRQ, PROVIDER, PAYER), (_CS, PROVIDER, PAYER),
             (RequestPrefix.remittance_advice.value, PAYER, PROVIDER))
