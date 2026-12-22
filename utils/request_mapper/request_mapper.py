from utils.request_sender.send_request import SendPriorRequestMultipleXmls, SendPersonRegisterTPA, \
    SendPriorAuthorizationTPA, SendRemittanceAdviceTPA, SendClaimCountConciliation, SendGetPersonInsuranceHistory, \
    SendPersonRegisterProvider, SendPayForQuality, SendRequestCoc
import json
import os
import re
from abc import abstractmethod, ABC
from dataclasses import dataclass, replace
from datetime import datetime

import allure
import pytest

from functions.custom_functions import get_login_from_id, get_password_from_id, generate_numbers_id
from utils.asserter.asserter import XMLAsserterContext
from utils.asserter.json_asserter import JsonAsserterContext
from utils.request_sender.send_request import SendPersonRegister, SendPriorRequest, SendPriorAuthorization, \
    SendClaimSubmission, SendClaimSubmissionZipped, SendRemittanceAdvice, SendSearchTransactions, SendGetNewTransaction, \
    SendDownloadTransaction, SendSetTransactionDownloaded, SendPriorRequestZipped, \
    SendGetNewPriorAuthorizationTransactions, SendCostSubmission, SendCostSubmissionZipped, SendClaimChecker, \
    SendClaimCheckerZipped
from utils.request_sender.send_mdm_request import SendMdmBulkUsersInsert, SendMdmUserAdd, SendMdmLicenseAdd, \
    SendMdmLicenseRemove, SendMdmLicenseRevoke, SendMdmReset, SendMdmUserRemove, SendMdmUserRevoke
from utils.request_sender.send_coc_request import SendCocDetailsEnquiry, SendCocReconciliationStatus, SendCocActions, \
    SendCocPenaltyAdjustment
from utils.rest.registry import rest_registry
from utils.rest.rest_client import RawBody
from utils.rest.send_rest_request import SendRestRequest
from utils.request_sender.send_request_context import SendRequestContext
from utils.request_sender.system_enums import Systems
from utils.template_generator.request_transaction_mapper import get_transaction_from_request
from utils.template_generator.requests_name_enums import RequestsName, RequestPrefix
from utils.template_generator.template_generator import GetRequestTemplate
from utils.env_vars import EnvVar
import xml.etree.ElementTree as ET


def extract_step_live_data(prerequisites, step_prefix):
    """Pull the 'StepPrefix.path=value' entries for one chain step out of the Precondition string.

    Returns (step_live_data, remaining_prerequisites). remaining_prerequisites has this step's entries
    removed and is meant to be threaded into the next step's extract_step_live_data call, so that whatever
    is left after the last step in a chain didn't match any known step prefix — the caller should raise on
    a non-empty remainder at that point.

    For the bare (1st-occurrence) prefix, 'StepPrefix[1].path=value' is also accepted as an alias.
    """
    if not prerequisites:
        return None, prerequisites
    prefixes = [f"{step_prefix}."]
    if "[" not in step_prefix:
        prefixes.append(f"{step_prefix}[1].")
    matches = []
    remaining = []
    for pair in prerequisites.split(';'):
        stripped = pair.strip()
        if not stripped:
            continue
        for prefix in prefixes:
            if stripped.lower().startswith(prefix.lower()):
                matches.append(stripped[len(prefix):])
                break
        else:
            remaining.append(stripped)
    step_live_data = ';'.join(matches) if matches else None
    remaining_prerequisites = ';'.join(remaining) if remaining else None
    return step_live_data, remaining_prerequisites


def _upload_response(prerequisite_response, upstream):
    """Upload mappers return template_flow (a list) as the 3rd element; assertion mappers return the
    upload's response dict. Only a dict means an upstream assertion step already resolved it."""
    return upstream if isinstance(upstream, dict) else prerequisite_response


class AbstractRequestMapper(ABC):

    def __init__(self, prerequisites):
        self.person_register_template = None
        self.second_person_register_template = None
        self.prior_request_template = None
        self.prior_authorization_template = None
        self.claim_submission_template = None
        self.claim_submission_resubmission_template = None
        self.claim_checker_template = None
        self.claim_checker_resubmission_template = None
        self.claim_checker_no_remittance_template = None
        self.claim_checker_self_pay_template = None
        self.claim_submission_second_resubmission_template = None
        self.claim_checker_second_resubmission_template = None
        self.remittance_advice_template = None
        self.remittance_advice_tkbk_template = None
        self.remittance_advice_tkbk_2_template = None
        self.second_remittance_advice_template = None
        self.search_transaction_template = None
        self.get_new_prior_authorization_template = None
        self.get_new_transaction_template = None
        self.prior_request_resubmission_template = None
        self.prerequisites = prerequisites
        self.template_flow = []
        self.cost_Submission_template = None
        self.cost_resubmission_template = None
        self.claim_count_reconciliation_template = None
        self.get_person_insurance_history_template = None
        self.pay_for_quality_template = None

    def _should_use_single_request(self):
        """Check if execution sequence is not 'full_scenario'"""
        execution_sequence = os.environ.get(EnvVar.SOAP_EXECUTION_SEQUENCE)
        return execution_sequence != "full_scenario"

    def _record_template(self, base_label, template):
        occurrence = 1 + sum(1 for label, _ in self.template_flow
                              if label == base_label or label.startswith(f"{base_label}["))
        label = base_label if occurrence == 1 else f"{base_label}[{occurrence}]"
        self.template_flow.append((label, template))

    @abstractmethod
    def do_request(self, live_data, system: Systems):
        pass

    def create_asserter(self, response, system_index=1):
        """Asserter for this mapper's response. SOAP mappers use the XML asserter; FlowMapper overrides this."""
        return XMLAsserterContext(response, system_index=system_index)

    def _split_step_live_data(self, prefixes):
        """The Precondition entries of each chain step, in step order. A prefix that repeats takes its occurrence
        number, as _record_template labels it (CocResubmitted, CocResubmitted[2]). Raises on entries no step takes."""
        remaining = self.prerequisites
        step_live_data = []
        for position, prefix in enumerate(prefixes):
            occurrence = prefixes[:position].count(prefix) + 1
            label = prefix if occurrence == 1 else f"{prefix}[{occurrence}]"
            step_data, remaining = extract_step_live_data(remaining, label)
            step_live_data.append(step_data)
        if remaining:
            raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
        return step_live_data

    def _send_step(self, system: Systems, request_name, prefix, sender, live_data=None, variables=None, check=True):
        """Build one chain step from its template, send it and check it succeeded (unless check is False). Returns
        (response, template, variables); the variables carry on to the next step. A REST step's JSON response is
        recorded too, as '<prefix>Response', so Objective lines can read it: {{PRE_TEMPLATE.<prefix>Response.path}}."""
        with allure.step(f"Get {request_name} request"):
            template, variables, live_data = GetRequestTemplate().get_template_request(
                request_name=request_name, variables=variables, live_data=live_data)
            self._record_template(prefix, template)
        response = SendRequestContext().send_request(system, sender(template, live_data))
        self._record_rest_response(sender, prefix, response)
        if check:
            asserter_for(sender, response).assert_no_errors()
        return response, template, variables

    def _record_rest_response(self, sender, prefix, response):
        if not (isinstance(sender, type) and issubclass(sender, SendRestRequest)):
            return
        last = response[-1] if isinstance(response, list) else response
        try:
            body = json.loads((last or {}).get('content') or "")
        except (TypeError, ValueError):
            return
        if isinstance(body, (dict, list)):
            self._record_template(f"{prefix}Response", body)


def asserter_for(sender, response, system_index=1):
    """The asserter of a sender's responses: JSON (with the sender's response profile) for REST, XML for SOAP."""
    if isinstance(sender, type) and issubclass(sender, SendRestRequest):
        return JsonAsserterContext(response, sender.profile(), system_index=system_index)
    return XMLAsserterContext(response, system_index=system_index)


class AbstractAssertionRequestMapper(AbstractRequestMapper):
    """Assertion-tab-only transactions — utils/allure_wrapper.py rejects any request mapper of this type."""


class PersonRegister(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None:
            with allure.step("Get person register request"):
                self.person_register_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
        return SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, live_data)), self.person_register_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.person_register_template is None:
            with allure.step("Get person register request"):
                self.person_register_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
        return SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, live_data)), self.person_register_template, list(self.template_flow)

class PersonRegisterResubmission(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                    self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get person register request"):
                self.person_register_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.person_register_resubmission.value, variables=variables, live_data=live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
        return SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template,
                                                                                live_data)), self.person_register_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.person_register_template is None:
            with allure.step("Get person register request"):
                self.person_register_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
        return SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, live_data)), self.person_register_template, list(self.template_flow)


class PersonRegisterTPA(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None:
            with allure.step("Get person register request"):
                self.person_register_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register_tpa.value, live_data=live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
        return SendRequestContext().send_request(system, SendPersonRegisterTPA(self.person_register_template, live_data)), self.person_register_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.person_register_template is None:
            with allure.step("Get person register request"):
                self.person_register_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register_tpa.value, live_data=live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
        return SendRequestContext().send_request(system, SendPersonRegisterTPA(self.person_register_template, live_data)), self.person_register_template, list(self.template_flow)

class PriorRequest(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
        return SendRequestContext().send_request(system,SendPriorRequest(self.prior_request_template, live_data)), self.prior_request_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_request_template is None:
            with allure.step("Get prior request"):
                self.prior_request_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
        return SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template,
                                                                          live_data)), self.prior_request_template, list(self.template_flow)

class PriorRequestToTPA(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_to_tpa.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegisterTPA(self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
        return SendRequestContext().send_request(system,SendPriorRequest(self.prior_request_template, live_data)), self.prior_request_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_request_template is None:
            with allure.step("Get prior request"):
                self.prior_request_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request_to_tpa_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
        return SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template,
                                                                          live_data)), self.prior_request_template, list(self.template_flow)


class PriorRequestMultipleXmls(AbstractRequestMapper):
    
    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, empty_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request.value, variables=variables, live_data=live_data)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            return SendRequestContext().send_request(system, SendPriorRequestMultipleXmls(self.prior_request_template,
                                                                                        live_data)), self.prior_request_template, list(self.template_flow)
    
    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_request_template is None:
            with allure.step("Get prior request"):
                self.prior_request_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
        return SendRequestContext().send_request(system, SendPriorRequestMultipleXmls(self.prior_request_template,
                                                                          live_data)), self.prior_request_template, list(self.template_flow)

class PriorRequestGreaterThan6MB(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None and
            self.prior_request_resubmission_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            prior_authorization_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_authorization.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template,
                                                                                        prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization"):
                self.prior_authorization_template, variables, prior_authorization_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_authorization.value, live_data=prior_authorization_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
            prior_authorization_response = SendRequestContext().send_request(system,
                                                                       SendPriorAuthorization(self.prior_authorization_template,
                                                                                        prior_authorization_live_data))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
            with allure.step("Get prior request resubmission"):
                self.prior_request_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request_greater_than_6MB.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template,
                                                                                        None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            prior_authorization_response = SendRequestContext().send_request(system,SendPriorAuthorization(self.prior_authorization_template, None))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
        return SendRequestContext().send_request(system,SendPriorRequest(self.prior_request_resubmission_template, live_data)), self.prior_request_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_request_resubmission_template is None:
            with allure.step("Get prior request resubmission"):
                self.prior_request_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request_greater_than_6MB_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_resubmission_template)
        return SendRequestContext().send_request(system,SendPriorRequest(self.prior_request_resubmission_template, live_data)), self.prior_request_resubmission_template, list(self.template_flow)

class PriorRequestResubmission(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None and
            self.prior_request_resubmission_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            prior_authorization_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_authorization.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template,
                                                                                        prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization"):
                self.prior_authorization_template, variables, prior_authorization_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_authorization.value, live_data=prior_authorization_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
            prior_authorization_response = SendRequestContext().send_request(system,
                                                                       SendPriorAuthorization(self.prior_authorization_template,
                                                                                        prior_authorization_live_data))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
            with allure.step("Get prior request resubmission"):
                self.prior_request_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request_resubmission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template,
                                                                                        None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            prior_authorization_response = SendRequestContext().send_request(system,SendPriorAuthorization(self.prior_authorization_template, None))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
        return SendRequestContext().send_request(system,SendPriorRequest(self.prior_request_resubmission_template, live_data)), self.prior_request_resubmission_template, list(self.template_flow)


    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_request_resubmission_template is None:
            with allure.step("Get prior request resubmission"):
                self.prior_request_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request_resubmission_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_resubmission_template)
        return SendRequestContext().send_request(system,SendPriorRequest(self.prior_request_resubmission_template, live_data)), self.prior_request_resubmission_template, list(self.template_flow)

class PriorRequestZipped(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendPriorRequestZipped(self.prior_request_template,
                                                                          live_data)), self.prior_request_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_request_template is None:
            with allure.step("Get prior request"):
                self.prior_request_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
        return SendRequestContext().send_request(system, SendPriorRequestZipped(self.prior_request_template,
                                                                                live_data)), self.prior_request_template, list(self.template_flow)

class PriorAuthorizationPrescription(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template,person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request - prescription"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_prescription.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization_prescription.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, live_data)), self.prior_authorization_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_authorization_template is None:
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization_prescription_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template,
                                                                                live_data)), self.prior_authorization_template, list(self.template_flow)


class PriorAuthorizationCancellation(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template,person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request - cancellation"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_cancellation.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization_cancellation.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, live_data)), self.prior_authorization_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_authorization_template is None:
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_authorization_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template,
                                                                                live_data)), self.prior_authorization_template, list(self.template_flow)

class PriorAuthorizationExtension(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template,person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request - extension"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_extension.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization_extension.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, live_data)), self.prior_authorization_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data):
        if self.prior_authorization_template is None:
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_authorization_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template,
                                                                                live_data)), self.prior_authorization_template, list(self.template_flow)

class PriorAuthorizationEligibility(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template,person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request - eligibility"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_eligibility.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization_eligibility.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, live_data)), self.prior_authorization_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_authorization_template is None:
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_authorization_eligibility_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template,
                                                                                live_data)), self.prior_authorization_template, list(self.template_flow)

class PriorAuthorizationLarge(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template,person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request - large"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization_large.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, live_data)), self.prior_authorization_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_authorization_template is None:
            with allure.step("Get prior authorization request - large"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_authorization_large.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template,
                                                                                live_data)), self.prior_authorization_template, list(self.template_flow)

class PriorAuthorization(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template,person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, live_data)), self.prior_authorization_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_authorization_template is None:
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_authorization_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        return SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template,
                                                                                live_data)), self.prior_authorization_template, list(self.template_flow)

class PriorAuthorizationTPA(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template,person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_to_tpa.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization_tpa.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegisterTPA(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendPriorAuthorizationTPA(self.prior_authorization_template, live_data)), self.prior_authorization_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.prior_authorization_template is None:
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_authorization_tpa_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
        return SendRequestContext().send_request(system, SendPriorAuthorizationTPA(self.prior_authorization_template,
                                                                                live_data)), self.prior_authorization_template, list(self.template_flow)

class ClaimSubmission(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, live_data)), self.claim_submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_submission_template is None:
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template,
                                                                             live_data)), self.claim_submission_template, list(self.template_flow)

class ClaimChecker(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None and self.claim_checker_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            prior_authorization_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_authorization.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, prior_authorization_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization.value, live_data=prior_authorization_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
            prior_authorization_response = SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, prior_authorization_live_data))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
            with allure.step("Get claim checker request"):
                self.claim_checker_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_checker.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            prior_authorization_response = SendRequestContext().send_request(system,
                                                                       SendPriorAuthorization(self.prior_authorization_template, None))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_template, live_data)), self.claim_checker_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_checker_template is None:
            with allure.step("Get claim checker request"):
                self.claim_checker_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_template)
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_template,
                                                                             live_data)), self.claim_checker_template, list(self.template_flow)

class PersonCorrectedClaimChecker(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.second_person_register_template is None
                and self.prior_request_template is None and self.prior_authorization_template is None
                and self.claim_checker_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            second_person_register_live_data, remaining = extract_step_live_data(remaining, f"{RequestPrefix.person_register.value}[2]")
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            prior_authorization_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_authorization.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get second person register request"):
                self.second_person_register_template, variables, second_person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register_resubmission.value, live_data=second_person_register_live_data, variables=variables)
                self._record_template(RequestPrefix.person_register.value, self.second_person_register_template)
            second_person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.second_person_register_template, second_person_register_live_data))
            XMLAsserterContext(second_person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, prior_authorization_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization.value, live_data=prior_authorization_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
            prior_authorization_response = SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, prior_authorization_live_data))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
            with allure.step("Get claim checker request"):
                self.claim_checker_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_checker.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            second_person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.second_person_register_template, None))
            XMLAsserterContext(second_person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            prior_authorization_response = SendRequestContext().send_request(system,
                                                                       SendPriorAuthorization(self.prior_authorization_template, None))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_template, live_data)), self.claim_checker_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")

class ClaimCheckerNoPriorAuthorization(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_checker_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim checker request"):
                self.claim_checker_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_checker_no_prior_authorization.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_template, live_data)), self.claim_checker_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_checker_template is None:
            with allure.step("Get claim checker request"):
                self.claim_checker_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_no_prior_authorization_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_template)
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_template,
                                                                             live_data)), self.claim_checker_template, list(self.template_flow)

class ClaimCheckerResubmission(AbstractRequestMapper):
    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None and self.claim_checker_resubmission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            remittance_advice_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.remittance_advice.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, remittance_advice_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice.value, live_data=remittance_advice_live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
            remittance_response = SendRequestContext().send_request(system,
                                                                       SendRemittanceAdvice(self.remittance_advice_template,
                                                                                        remittance_advice_live_data))
            XMLAsserterContext(remittance_response).assert_no_errors()
            with allure.step("Get claim checker resubmission request"):
                self.claim_checker_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_resubmission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            remittance_response = SendRequestContext().send_request(system,
                                                                       SendRemittanceAdvice(self.remittance_advice_template,
                                                                                        None))
            XMLAsserterContext(remittance_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_resubmission_template, live_data)), self.claim_checker_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_checker_resubmission_template is None:
            with allure.step("Get claim checker resubmission request"):
                self.claim_checker_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_resubmission_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_resubmission_template)
        return SendRequestContext().send_request(system,
                                                 SendClaimChecker(self.claim_checker_resubmission_template,
                                                                     live_data)), self.claim_checker_resubmission_template, list(self.template_flow)

class ClaimSubmissionMultipleActivities(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_multiple_activities.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_multiple_activities.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, live_data)), self.claim_submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_submission_template is None:
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_multiple_activities_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template,
                                                                             live_data)), self.claim_submission_template, list(self.template_flow)

class ClaimSubmissionSelfPay(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register_self_pay.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegisterProvider(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_self_pay.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, live_data)), self.claim_submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_submission_template is None:
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template,
                                                                             live_data)), self.claim_submission_template, list(self.template_flow)

class PreconditionClaimSubmission(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=self.prerequisites)
        live_data = self.prerequisites
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None:
            with allure.step("Get person register request"):
                self.person_register_template, variables, empty_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, empty_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, live_data)), self.claim_submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_submission_template is None:
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template,
                                                                             live_data)), self.claim_submission_template, list(self.template_flow)

class SecondClaimNoRemittance(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template,
                                                                                        prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get claim resubmission request"):
                self.claim_submission_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_resubmission_no_remittance.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)

        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template,
                                                                                        None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_resubmission_template,
                                                                             live_data)), self.claim_submission_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")


class ClaimCheckerNoRemittance(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None and self.claim_checker_no_remittance_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get claim checker no remittance request"):
                self.claim_checker_no_remittance_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_no_remittance.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_checker_no_remittance.value, self.claim_checker_no_remittance_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_no_remittance_template, live_data)), self.claim_checker_no_remittance_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_checker_no_remittance_template is None:
            with allure.step("Get claim checker no remittance request"):
                self.claim_checker_no_remittance_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_no_remittance_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_checker_no_remittance.value, self.claim_checker_no_remittance_template)
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_no_remittance_template,
                                                                             live_data)), self.claim_checker_no_remittance_template, list(self.template_flow)


class ClaimCheckerConsultationNoRemittance(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None and self.claim_checker_no_remittance_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_consultation.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get claim checker no remittance request"):
                self.claim_checker_no_remittance_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_no_remittance.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_checker_no_remittance.value, self.claim_checker_no_remittance_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_no_remittance_template, live_data)), self.claim_checker_no_remittance_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_checker_no_remittance_template is None:
            with allure.step("Get claim checker no remittance request"):
                self.claim_checker_no_remittance_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_no_remittance_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_checker_no_remittance.value, self.claim_checker_no_remittance_template)
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_no_remittance_template,
                                                                             live_data)), self.claim_checker_no_remittance_template, list(self.template_flow)


class ClaimCheckerSelfPay(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.claim_checker_self_pay_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register_self_pay.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegisterProvider(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get claim checker self pay request"):
                self.claim_checker_self_pay_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_self_pay.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_checker_self_pay.value, self.claim_checker_self_pay_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegisterProvider(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_self_pay_template, live_data)), self.claim_checker_self_pay_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_checker_self_pay_template is None:
            with allure.step("Get claim checker self pay request"):
                self.claim_checker_self_pay_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_self_pay_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_checker_self_pay.value, self.claim_checker_self_pay_template)
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_self_pay_template,
                                                                             live_data)), self.claim_checker_self_pay_template, list(self.template_flow)


class ClaimSubmissionToTPA(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_to_tpa.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_to_tpa.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegisterTPA(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, live_data)), self.claim_submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_submission_template is None:
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_to_tpa_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template,
                                                                             live_data)), self.claim_submission_template, list(self.template_flow)

class ClaimSubmissionMultipleClaims(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            prior_authorization_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_authorization.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization"):
                self.prior_authorization_template, variables, prior_authorization_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization.value, live_data=prior_authorization_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
            prior_auth_response = SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, prior_authorization_live_data))
            XMLAsserterContext(prior_auth_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_multiple_claims.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, live_data)), self.claim_submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_submission_template is None:
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_multiple_claims_isolated.value, live_data=live_data,
                    variables=None)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template,
                                                                             live_data)), self.claim_submission_template, list(self.template_flow)


class ClaimSubmissionMultipleClaimsZipped(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            prior_authorization_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_authorization.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization"):
                self.prior_authorization_template, variables, prior_authorization_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization.value, live_data=prior_authorization_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
            prior_auth_response = SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, prior_authorization_live_data))
            XMLAsserterContext(prior_auth_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_multiple_claims.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmissionZipped(self.claim_submission_template, live_data)), self.claim_submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_submission_template is None:
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_multiple_claims_isolated.value, live_data=live_data,
                    variables=None)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        return SendRequestContext().send_request(system, SendClaimSubmissionZipped(self.claim_submission_template,
                                                                                  live_data)), self.claim_submission_template, list(self.template_flow)

class ClaimCheckerMultipleClaimsZipped(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.prior_authorization_template is None and self.claim_checker_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            prior_authorization_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_authorization.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get prior authorization request"):
                self.prior_authorization_template, variables, prior_authorization_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_authorization.value, live_data=prior_authorization_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_authorization.value, self.prior_authorization_template)
            prior_authorization_response = SendRequestContext().send_request(system, SendPriorAuthorization(self.prior_authorization_template, prior_authorization_live_data))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
            with allure.step("Get claim checker request"):
                self.claim_checker_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_checker_multiple_claims.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            prior_authorization_response = SendRequestContext().send_request(system,
                                                                       SendPriorAuthorization(self.prior_authorization_template, None))
            XMLAsserterContext(prior_authorization_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimCheckerZipped(self.claim_checker_template, live_data)), self.claim_checker_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_checker_template is None:
            with allure.step("Get claim checker request"):
                self.claim_checker_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_multiple_claims_isolated.value, live_data=live_data,
                    variables=None)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_template)
        return SendRequestContext().send_request(system, SendClaimCheckerZipped(self.claim_checker_template,
                                                                              live_data)), self.claim_checker_template, list(self.template_flow)

class ClaimResubmissionToTakeBack(AbstractRequestMapper):
    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None and self.claim_submission_resubmission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            remittance_advice_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.remittance_advice.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, remittance_advice_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_tkbk.value, live_data=remittance_advice_live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
            remittance_response = SendRequestContext().send_request(system,
                                                                       SendRemittanceAdvice(self.remittance_advice_template,
                                                                                        remittance_advice_live_data))
            XMLAsserterContext(remittance_response).assert_no_errors()
            with allure.step("Get claim resubmission request"):
                self.claim_submission_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_resubmission_correction.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_resubmission_template, live_data)), self.claim_submission_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")



class ClaimResubmission(AbstractRequestMapper):
    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None and self.claim_submission_resubmission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            remittance_advice_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.remittance_advice.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, remittance_advice_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice.value, live_data=remittance_advice_live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
            remittance_response = SendRequestContext().send_request(system,
                                                                       SendRemittanceAdvice(self.remittance_advice_template,
                                                                                        remittance_advice_live_data))
            XMLAsserterContext(remittance_response).assert_no_errors()
            with allure.step("Get claim resubmission request"):
                self.claim_submission_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_resubmission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_resubmission_template, live_data)), self.claim_submission_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.claim_submission_resubmission_template is None:
            with allure.step("Get claim resubmission request"):
                self.claim_submission_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_resubmission_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)
        return SendRequestContext().send_request(system,
                                                 SendClaimSubmission(self.claim_submission_resubmission_template,
                                                                     live_data)), self.claim_submission_resubmission_template, list(self.template_flow)


class ClaimResubmissionConsultation(AbstractRequestMapper):
    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None and self.claim_submission_resubmission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            remittance_advice_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.remittance_advice.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_consultation.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, remittance_advice_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice.value, live_data=remittance_advice_live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
            remittance_response = SendRequestContext().send_request(system,
                                                                       SendRemittanceAdvice(self.remittance_advice_template,
                                                                                        remittance_advice_live_data))
            XMLAsserterContext(remittance_response).assert_no_errors()
            with allure.step("Get claim resubmission request"):
                self.claim_submission_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_resubmission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_resubmission_template, live_data)), self.claim_submission_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")


class ClaimResubmissionConsultationNoRemittance(AbstractRequestMapper):
    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None and self.claim_submission_resubmission_template is None:
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_consultation.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get claim resubmission request"):
                self.claim_submission_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_resubmission_no_remittance.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_resubmission_template, live_data)), self.claim_submission_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")

class ClaimSecondResubmission(AbstractRequestMapper):
    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None
                and self.claim_submission_template is None and self.claim_submission_resubmission_template is None
                and self.claim_submission_second_resubmission_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            claim_submission_resubmission_live_data, remaining = extract_step_live_data(remaining, f"{RequestPrefix.claim_submission.value}[2]")
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get first claim resubmission request"):
                self.claim_submission_resubmission_template, variables, claim_submission_resubmission_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_resubmission.value, live_data=claim_submission_resubmission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                          SendClaimSubmission(
                                                                              self.claim_submission_resubmission_template,
                                                                              claim_submission_resubmission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get second claim resubmission request"):
                self.claim_submission_second_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_second_resubmission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_second_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                          SendClaimSubmission(
                                                                              self.claim_submission_resubmission_template,
                                                                              None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_second_resubmission_template, live_data)), self.claim_submission_second_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")

class ClaimCheckerSecondResubmission(AbstractRequestMapper):
    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None
                and self.claim_submission_template is None and self.claim_submission_resubmission_template is None
                and self.claim_checker_second_resubmission_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            claim_submission_resubmission_live_data, remaining = extract_step_live_data(remaining, f"{RequestPrefix.claim_submission.value}[2]")
            remittance_advice_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.remittance_advice.value)
            second_remittance_advice_live_data, remaining = extract_step_live_data(remaining, f"{RequestPrefix.remittance_advice.value}[2]")
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, remittance_advice_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice.value, live_data=remittance_advice_live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
            remittance_response = SendRequestContext().send_request(system,
                                                                       SendRemittanceAdvice(self.remittance_advice_template,
                                                                                        remittance_advice_live_data))
            XMLAsserterContext(remittance_response).assert_no_errors()
            with allure.step("Get first claim resubmission request"):
                self.claim_submission_resubmission_template, variables, claim_submission_resubmission_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_submission_resubmission.value, live_data=claim_submission_resubmission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)
            claim_submission_response = SendRequestContext().send_request(system,
                                                                          SendClaimSubmission(
                                                                              self.claim_submission_resubmission_template,
                                                                              claim_submission_resubmission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get second remittance advice request"):
                self.second_remittance_advice_template, variables, second_remittance_advice_live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.second_remittance_advice.value, live_data=second_remittance_advice_live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.second_remittance_advice_template)
            second_remittance_response = SendRequestContext().send_request(system,
                                                                       SendRemittanceAdvice(self.second_remittance_advice_template,
                                                                                        second_remittance_advice_live_data))
            XMLAsserterContext(second_remittance_response).assert_no_errors()
            with allure.step("Get second claim checker resubmission request"):
                self.claim_checker_second_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.claim_checker_second_resubmission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.claim_checker.value, self.claim_checker_second_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                       SendClaimSubmission(self.claim_submission_template,
                                                                                        None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            remittance_response = SendRequestContext().send_request(system,
                                                                       SendRemittanceAdvice(self.remittance_advice_template,
                                                                                        None))
            XMLAsserterContext(remittance_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system,
                                                                          SendClaimSubmission(
                                                                              self.claim_submission_resubmission_template,
                                                                              None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            second_remittance_response = SendRequestContext().send_request(system,
                                                                       SendRemittanceAdvice(self.second_remittance_advice_template,
                                                                                        None))
            XMLAsserterContext(second_remittance_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendClaimChecker(self.claim_checker_second_resubmission_template, live_data)), self.claim_checker_second_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")

class RemittanceAdvice(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(
                self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.remittance_advice_template, live_data)), self.remittance_advice_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.remittance_advice_template is None:
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.remittance_advice_template,
                                                                              live_data)), self.remittance_advice_template, list(self.template_flow)


class RemittanceAdviceMultipleActivities(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_multiple_activities.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_multiple_activities.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_multiple_activities.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(
                self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.remittance_advice_template, live_data)), self.remittance_advice_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.remittance_advice_template is None:
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_multiple_activities_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.remittance_advice_template,
                                                                              live_data)), self.remittance_advice_template, list(self.template_flow)


class RemittanceAdviceTPA(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request_to_tpa.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_to_tpa.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_tpa.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegisterTPA(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(
                self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendRemittanceAdviceTPA(self.remittance_advice_template, live_data)), self.remittance_advice_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.remittance_advice_template is None:
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.remittance_advice_template,
                                                                              live_data)), self.remittance_advice_template, list(self.template_flow)

class CostSubmission(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get cost submission request"):
                self.cost_Submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.cost_submission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.cost_submission.value, self.cost_Submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(
                self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendCostSubmission(self.cost_Submission_template, live_data)), self.cost_Submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.cost_Submission_template is None:
            with allure.step("Get cost submission request"):
                self.cost_Submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.cost_submission_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.cost_submission.value, self.cost_Submission_template)
        return SendRequestContext().send_request(system, SendCostSubmission(self.cost_Submission_template,
                                                                            live_data)), self.cost_Submission_template, list(self.template_flow)

class CostSubmissionMultipleClaims(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_multiple_claims.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get cost submission multiple claims request"):
                self.cost_Submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.cost_submission_multiple_claims.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.cost_submission.value, self.cost_Submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendCostSubmission(self.cost_Submission_template, live_data)), self.cost_Submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.cost_Submission_template is None:
            with allure.step("Get cost submission multiple claims request"):
                self.cost_Submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.cost_submission_multiple_claims_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.cost_submission.value, self.cost_Submission_template)
        return SendRequestContext().send_request(system, SendCostSubmission(self.cost_Submission_template,
                                                                            live_data)), self.cost_Submission_template, list(self.template_flow)


class CostSubmissionZipped(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get cost submission request"):
                self.cost_Submission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.cost_submission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.cost_submission.value, self.cost_Submission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendCostSubmissionZipped(self.cost_Submission_template, live_data)), self.cost_Submission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.cost_Submission_template is None:
            with allure.step("Get cost submission request"):
                self.cost_Submission_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.cost_submission_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.cost_submission.value, self.cost_Submission_template)
        return SendRequestContext().send_request(system, SendCostSubmissionZipped(self.cost_Submission_template,
                                                                                  live_data)), self.cost_Submission_template, list(self.template_flow)


class CostResubmission(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            cost_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.cost_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get cost submission request"):
                self.cost_Submission_template, variables, cost_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.cost_submission.value, live_data=cost_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.cost_submission.value, self.cost_Submission_template)
            cost_submission_response = SendRequestContext().send_request(system, SendCostSubmission(
                self.cost_Submission_template, cost_submission_live_data))
            XMLAsserterContext(cost_submission_response).assert_no_errors()
            with allure.step("Get cost resubmission request"):
                self.cost_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.cost_resubmission.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.cost_submission.value, self.cost_resubmission_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(
                self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            cost_submission_response = SendRequestContext().send_request(system, SendCostSubmission(
                self.cost_Submission_template, None))
            XMLAsserterContext(cost_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendCostSubmission(self.cost_resubmission_template, live_data)), self.cost_resubmission_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.cost_resubmission_template is None:
            with allure.step("Get cost resubmission request"):
                self.cost_resubmission_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.cost_resubmission_isolated.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.cost_submission.value, self.cost_resubmission_template)
        return SendRequestContext().send_request(system, SendCostSubmission(self.cost_resubmission_template,
                                                                            live_data)), self.cost_resubmission_template, list(self.template_flow)

class RemittanceAdviceMultipleClaims(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_multiple_claims.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_multiple_claims.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(
                self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.remittance_advice_template, live_data)), self.remittance_advice_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        if self.remittance_advice_template is None:
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.remittance_advice_multiple_claims_isolated.value, live_data=live_data,
                    variables=None)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.remittance_advice_template,
                                                                              live_data)), self.remittance_advice_template, list(self.template_flow)


class SecondRemittanceAdvice(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)

        person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
        prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
        claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
        remittance_advice_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.remittance_advice.value)
        claim_submission_resubmission_live_data, remaining = extract_step_live_data(remaining, f"{RequestPrefix.claim_submission.value}[2]")
        if remaining:
            raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
        with allure.step("Get person register request"):
            self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
            self._record_template(RequestPrefix.person_register.value, self.person_register_template)
        person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
        XMLAsserterContext(person_register_response).assert_no_errors()
        with allure.step("Get prior request"):
            self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
            self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
        prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
        XMLAsserterContext(prior_request_response).assert_no_errors()
        with allure.step("Get claim submission request"):
            self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
            self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
        XMLAsserterContext(claim_submission_response).assert_no_errors()
        with allure.step("Get remittance advice request"):
            self.remittance_advice_template, variables, remittance_advice_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_tkbk.value, live_data=remittance_advice_live_data, variables=variables)
            self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        remittance_advice_response = SendRequestContext().send_request(system, SendRemittanceAdvice(
            self.remittance_advice_template, remittance_advice_live_data))
        XMLAsserterContext(remittance_advice_response).assert_no_errors()
        with allure.step("Get claim resubmission request"):
            self.claim_submission_resubmission_template, variables, claim_submission_resubmission_live_data = GetRequestTemplate().get_template_request(
                request_name=RequestsName.claim_resubmission_correction.value, live_data=claim_submission_resubmission_live_data, variables=variables)
            self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)
        claim_resubmission_response = SendRequestContext().send_request(system, SendClaimSubmission(
            self.claim_submission_resubmission_template, claim_submission_resubmission_live_data))
        XMLAsserterContext(claim_resubmission_response).assert_no_errors()
        with allure.step("Get remittance advice request"):
            self.second_remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.second_remittance_advice.value, live_data=live_data, variables=variables)
            self._record_template(RequestPrefix.remittance_advice.value, self.second_remittance_advice_template)
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.second_remittance_advice_template, live_data)), self.second_remittance_advice_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")


class ThirdRemittanceAdvice(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)

        person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
        prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
        claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
        remittance_advice_tkbk_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.remittance_advice_tkbk.value)
        claim_submission_resubmission_live_data, remaining = extract_step_live_data(remaining, f"{RequestPrefix.claim_submission.value}[2]")
        remittance_advice_tkbk_2_live_data, remaining = extract_step_live_data(remaining, f"{RequestPrefix.remittance_advice_tkbk.value}[2]")
        claim_submission_second_resubmission_live_data, remaining = extract_step_live_data(remaining, f"{RequestPrefix.claim_submission.value}[3]")
        if remaining:
            raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
        with allure.step("Get person register request"):
            self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
            self._record_template(RequestPrefix.person_register.value, self.person_register_template)
        person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
        XMLAsserterContext(person_register_response).assert_no_errors()
        with allure.step("Get prior request"):
            self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
            self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
        prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
        XMLAsserterContext(prior_request_response).assert_no_errors()
        with allure.step("Get claim submission request"):
            self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
            self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
        claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
        XMLAsserterContext(claim_submission_response).assert_no_errors()
        with allure.step("Get remittance advice request"):
            self.remittance_advice_tkbk_template, variables, remittance_advice_tkbk_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_tkbk.value, live_data=remittance_advice_tkbk_live_data, variables=variables)
            self._record_template(RequestPrefix.remittance_advice_tkbk.value, self.remittance_advice_tkbk_template)
        remittance_advice_response = SendRequestContext().send_request(system, SendRemittanceAdvice(
            self.remittance_advice_tkbk_template, remittance_advice_tkbk_live_data))
        XMLAsserterContext(remittance_advice_response).assert_no_errors()
        with allure.step("Get claim resubmission request"):
            self.claim_submission_resubmission_template, variables, claim_submission_resubmission_live_data = GetRequestTemplate().get_template_request(
                request_name=RequestsName.claim_resubmission_correction.value, live_data=claim_submission_resubmission_live_data, variables=variables)
            self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_resubmission_template)
        claim_resubmission_response = SendRequestContext().send_request(system, SendClaimSubmission(
            self.claim_submission_resubmission_template, claim_submission_resubmission_live_data))
        XMLAsserterContext(claim_resubmission_response).assert_no_errors()
        with allure.step("Get remittance advice request"):
            self.remittance_advice_tkbk_2_template, variables, remittance_advice_tkbk_2_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_second_tkbk.value, live_data=remittance_advice_tkbk_2_live_data, variables=variables)
            self._record_template(RequestPrefix.remittance_advice_tkbk.value, self.remittance_advice_tkbk_2_template)
        remittance_advice_response = SendRequestContext().send_request(system, SendRemittanceAdvice(
            self.remittance_advice_tkbk_2_template, remittance_advice_tkbk_2_live_data))
        XMLAsserterContext(remittance_advice_response).assert_no_errors()
        with allure.step("Get claim resubmission request"):
            self.claim_submission_second_resubmission_template, variables, claim_submission_second_resubmission_live_data = GetRequestTemplate().get_template_request(
                request_name=RequestsName.claim_resubmission_correction.value, live_data=claim_submission_second_resubmission_live_data, variables=variables)
            self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_second_resubmission_template)
        claim_second_resubmission_response = SendRequestContext().send_request(system, SendClaimSubmission(
            self.claim_submission_second_resubmission_template, claim_submission_second_resubmission_live_data))
        XMLAsserterContext(claim_second_resubmission_response).assert_no_errors()
        with allure.step("Get remittance advice request"):
            self.second_remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.second_remittance_advice.value, live_data=live_data, variables=variables)
            self._record_template(RequestPrefix.remittance_advice.value, self.second_remittance_advice_template)
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.second_remittance_advice_template, live_data)), self.second_remittance_advice_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")


class SecondRemittanceAdviceAfterTKBK(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            remittance_advice_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.remittance_advice.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, remittance_advice_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice_tkbk.value, live_data=remittance_advice_live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
            remittance_advice_response = SendRequestContext().send_request(system, SendRemittanceAdvice(
                self.remittance_advice_template, remittance_advice_live_data))
            XMLAsserterContext(remittance_advice_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.second_remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.second_remittance_advice.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.second_remittance_advice_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(
                self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            remittance_advice_response = SendRequestContext().send_request(system, SendRemittanceAdvice(
                self.remittance_advice_template, None))
            XMLAsserterContext(remittance_advice_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.second_remittance_advice_template, live_data)), self.second_remittance_advice_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")


class SecondRemittanceNoClaimResubmission(AbstractRequestMapper):
    """Person Register -> Prior Request -> Claim Submission -> Second Remittance Advice -> Second Remittance Advice
    (request under test). Both remittance calls use the second_remittance_advice template; no claim resubmission."""

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            remittance_advice_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.remittance_advice.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, remittance_advice_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice.value, live_data=remittance_advice_live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
            remittance_advice_response = SendRequestContext().send_request(system, SendRemittanceAdvice(
                self.remittance_advice_template, remittance_advice_live_data))
            XMLAsserterContext(remittance_advice_response).assert_no_errors()
            with allure.step("Get second remittance advice request"):
                self.second_remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.second_remittance_advice.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.second_remittance_advice_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(
                self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            remittance_advice_response = SendRequestContext().send_request(system, SendRemittanceAdvice(
                self.remittance_advice_template, None))
            XMLAsserterContext(remittance_advice_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.second_remittance_advice_template, live_data)), self.second_remittance_advice_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")


class RemittanceAdviceHAADClaim(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return self._do_single_request(system=system, live_data=live_data)
        if (self.person_register_template is None and self.prior_request_template is None and self.claim_submission_template is None
            and self.remittance_advice_template is None):
            person_register_live_data, remaining = extract_step_live_data(self.prerequisites, RequestPrefix.person_register.value)
            prior_request_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.prior_request.value)
            claim_submission_live_data, remaining = extract_step_live_data(remaining, RequestPrefix.claim_submission.value)
            if remaining:
                raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
            with allure.step("Get person register request"):
                self.person_register_template, variables, person_register_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.person_register.value, live_data=person_register_live_data)
                self._record_template(RequestPrefix.person_register.value, self.person_register_template)
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(self.person_register_template, person_register_live_data))
            XMLAsserterContext(person_register_response).assert_no_errors()
            with allure.step("Get prior request"):
                self.prior_request_template, variables, prior_request_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.prior_request.value, live_data=prior_request_live_data, variables=variables)
                self._record_template(RequestPrefix.prior_request.value, self.prior_request_template)
            prior_request_response = SendRequestContext().send_request(system, SendPriorRequest(self.prior_request_template, prior_request_live_data))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            with allure.step("Get claim submission request"):
                self.claim_submission_template, variables, claim_submission_live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.claim_submission_haad.value, live_data=claim_submission_live_data, variables=variables)
                self._record_template(RequestPrefix.claim_submission.value, self.claim_submission_template)
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(self.claim_submission_template, claim_submission_live_data))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
            with allure.step("Get remittance advice request"):
                self.remittance_advice_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.remittance_advice.value, live_data=live_data, variables=variables)
                self._record_template(RequestPrefix.remittance_advice.value, self.remittance_advice_template)
        else:
            person_register_response = SendRequestContext().send_request(system, SendPersonRegister(
                self.person_register_template, None))
            XMLAsserterContext(person_register_response).assert_no_errors()
            prior_request_response = SendRequestContext().send_request(system,
                                                                       SendPriorRequest(self.prior_request_template, None))
            XMLAsserterContext(prior_request_response).assert_no_errors()
            claim_submission_response = SendRequestContext().send_request(system, SendClaimSubmission(
                self.claim_submission_template, None))
            XMLAsserterContext(claim_submission_response).assert_no_errors()
        return SendRequestContext().send_request(system, SendRemittanceAdvice(self.remittance_advice_template, live_data)), self.remittance_advice_template, list(self.template_flow)

    def _do_single_request(self, system: Systems, live_data=None):
        raise Exception("Please use full scenario for this transaction type")

class SearchTransactions(AbstractAssertionRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        prerequisite_transaction_response = None
        prerequisite_transaction_template = None
        prerequisite_prerequisite_response = None
        upload_response = None
        if self.prerequisites:
            try:
                self.prerequisites = self.prerequisites.split('\n')
            except AttributeError:
                pass
            prerequisite = self.prerequisites[-1].replace('\t','').replace('•','').strip()
            from utils.request_mapper.request_mapper_context import do_precondition_requests
            prerequisite_transaction_response, prerequisite_transaction_template, prerequisite_prerequisite_response = do_precondition_requests(under_test_request=prerequisite, prerequisites=self.prerequisites[:-1]).do_request(system)
            XMLAsserterContext(prerequisite_transaction_response).assert_no_errors()
            upload_response = _upload_response(prerequisite_transaction_response, prerequisite_prerequisite_response)
            upload_transaction_id = get_transaction_from_request(prerequisite_transaction_template.tag)
            with allure.step("Get search transactions request"):
                self.search_transaction_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.search_transactions.value, live_data=live_data, prerequisites=[{"source": upload_response['request_xml'], "from": "fileName", "to":"transactionFileName", "process":None},
                                                                                                                                                                        {"source": prerequisite_transaction_template, "from":"SenderID", "to":"callerLicense", "process":None},
                                                                                                                                                                        {"source": prerequisite_transaction_template, "from":"ReceiverID", "to":"ePartner", "process":None},
                                                                                                                                                                        {"source": prerequisite_transaction_response['request_xml'], "from": "login", "to":"login", "process":None},
                                                                                                                                                                        {"source": prerequisite_transaction_response['request_xml'], "from": "pwd", "to":"pwd", "process":None},
                                                                                                                                                                        {"source": None, "from": upload_transaction_id, "to":"transactionID", "process":None}])
        else:
            with allure.step("Get search transactions request"):
                self.search_transaction_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.search_transactions.value, live_data=live_data)
        # the condition is important so that any API search, get new, download, set downloaded can reach the upload transaction data
        return SendRequestContext().send_request(system, SendSearchTransactions(self.search_transaction_template, live_data)), prerequisite_transaction_template, upload_response

   


class GetNewPriorAuthorizationTransactions(AbstractAssertionRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        prerequisite_transaction_response = None
        prerequisite_transaction_template = None
        prerequisite_prerequisite_response = None
        upload_response = None
        if self.prerequisites:
            try:
                self.prerequisites = self.prerequisites.split('\n')
            except AttributeError:
                pass
            prerequisite = self.prerequisites[-1].replace('\t','').replace('•','').strip()
            from utils.request_mapper.request_mapper_context import do_precondition_requests
            prerequisite_transaction_response, prerequisite_transaction_template, prerequisite_prerequisite_response = do_precondition_requests(under_test_request=prerequisite, prerequisites=self.prerequisites[:-1]).do_request(system)
            XMLAsserterContext(prerequisite_transaction_response).assert_no_errors()
            upload_response = _upload_response(prerequisite_transaction_response, prerequisite_prerequisite_response)

            with allure.step("Get new prior authorization transactions request"):
                self.get_new_prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.get_new_prior_authorization.value, live_data=live_data, prerequisites=[
                                                                                                                                                                        {"source": upload_response['request_xml'], "from": "fileName", "to":"transactionFileName", "process":None},
                                                                                                                                                                        {"source": prerequisite_transaction_template, "from":"SenderID", "to":"SenderID", "process":None},
                                                                                                                                                                        {"source": prerequisite_transaction_template, "from": "ReceiverID", "to":"login", "process":get_login_from_id},
                                                                                                                                                                        {"source": prerequisite_transaction_template, "from": "ReceiverID", "to":"pwd", "process":get_password_from_id}])
        else:
            with allure.step("Get new prior authorization transactions request"):
                self.get_new_prior_authorization_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.get_new_prior_authorization.value, live_data=live_data)
        # the condition is important so that any API search, get new, download, set downloaded can reach the upload transaction data
        return SendRequestContext().send_request(system, SendGetNewPriorAuthorizationTransactions(self.get_new_prior_authorization_template, live_data)), prerequisite_transaction_template, upload_response

class GetNewTransactions(AbstractAssertionRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        prerequisite_transaction_response = None
        prerequisite_transaction_template = None
        prerequisite_prerequisite_response = None
        upload_response = None
        if self.prerequisites:
            try:
                self.prerequisites = self.prerequisites.split('\n')
            except AttributeError:
                pass
            prerequisite = self.prerequisites[-1].replace('\t', '').replace('•','').strip()
            from utils.request_mapper.request_mapper_context import do_precondition_requests
            prerequisite_transaction_response, prerequisite_transaction_template, prerequisite_prerequisite_response = do_precondition_requests(
                under_test_request=prerequisite, prerequisites=self.prerequisites[:-1]).do_request(system)
            XMLAsserterContext(prerequisite_transaction_response).assert_no_errors()
            upload_response = _upload_response(prerequisite_transaction_response, prerequisite_prerequisite_response)
            with allure.step("Get (get new transactions) request"):
                self.get_new_transaction_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.get_new_transactions.value, live_data=live_data, prerequisites=[
                        {"source": prerequisite_transaction_template, "from": "SenderID", "to": "SenderID", 'process':None},
                        {"source": prerequisite_transaction_template, "from": "ReceiverID", "to": "login","process": get_login_from_id},
                        {"source": prerequisite_transaction_template, "from": "ReceiverID", "to": "pwd","process": get_password_from_id}])
        else:
            with allure.step("Get 'get new transactions' request"):
                self.get_new_transaction_template, variables, live_data = GetRequestTemplate().get_template_request(request_name=RequestsName.get_new_transactions.value, live_data=live_data)
        return SendRequestContext().send_request(system, SendGetNewTransaction(self.get_new_transaction_template, live_data)), prerequisite_transaction_template, upload_response

class DownloadTransaction(AbstractAssertionRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        prerequisite_transaction_response = None
        prerequisite_transaction_template = None
        prerequisite_prerequisite_response = None
        upload_response = None
        if self.prerequisites:
            try:
                self.prerequisites = self.prerequisites.split('\n')
            except AttributeError:
                pass
            prerequisite = self.prerequisites[-1].replace('\t', '').replace('•', '').strip()
            from utils.request_mapper.request_mapper_context import do_precondition_requests
            prerequisite_transaction_response, prerequisite_transaction_template, prerequisite_prerequisite_response = do_precondition_requests(
                under_test_request=prerequisite, prerequisites=self.prerequisites[:-1]).do_request(system)
            XMLAsserterContext(prerequisite_transaction_response).assert_no_errors()
            upload_response = _upload_response(prerequisite_transaction_response, prerequisite_prerequisite_response)
            with allure.step("Get download transaction request"):
                self.get_new_transaction_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.download_transaction.value, live_data=live_data, prerequisites=[
                        {"source": upload_response['content'], "from": "TransactionID", "to": "fileId", 'process':None},
                        # {"source": upload_response['request_xml'], "from": "login", "to": "login", 'process':None},
                        # {"source": upload_response['request_xml'], "from": "pwd", "to": "pwd", 'process':None}])
                        {"source": prerequisite_transaction_template, "from": "ReceiverID", "to": "login",
                         "process": get_login_from_id},
                        {"source": prerequisite_transaction_template, "from": "ReceiverID", "to": "pwd",
                         "process": get_password_from_id}])
        else:
            with allure.step("Get download transaction request"):
                self.get_new_transaction_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.download_transaction.value, live_data=live_data)
        return SendRequestContext().send_request(system, SendDownloadTransaction(
            self.get_new_transaction_template, live_data)), prerequisite_transaction_template, upload_response

class SetTransactionDownloaded(AbstractAssertionRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        prerequisite_transaction_response = None
        prerequisite_transaction_template = None
        prerequisite_prerequisite_response = None
        upload_response = None
        if self.prerequisites:
            try:
                self.prerequisites = self.prerequisites.split('\n')
            except AttributeError:
                pass
            prerequisite = self.prerequisites[-1].replace('\t', '').replace('•', '').strip()
            from utils.request_mapper.request_mapper_context import do_precondition_requests
            prerequisite_transaction_response, prerequisite_transaction_template, prerequisite_prerequisite_response = do_precondition_requests(
                under_test_request=prerequisite, prerequisites=self.prerequisites[:-1]).do_request(system)
            XMLAsserterContext(prerequisite_transaction_response).assert_no_errors()
            upload_response = _upload_response(prerequisite_transaction_response, prerequisite_prerequisite_response)
            with allure.step("Get set transaction downloaded request"):
                self.get_new_transaction_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.set_transaction_downloaded.value, live_data=live_data, prerequisites=[
                        {"source": upload_response['content'], "from": "TransactionID",
                         "to": "fileId", 'process':None},
                        # {"source": upload_response['request_xml'], "from": "login", "to": "login", 'process':None},
                        # {"source": upload_response['request_xml'], "from": "pwd", "to": "pwd", 'process':None}])
                        {"source": prerequisite_transaction_template, "from": "ReceiverID", "to": "login",
                         "process": get_login_from_id},
                        {"source": prerequisite_transaction_template, "from": "ReceiverID", "to": "pwd",
                         "process": get_password_from_id}])
        else:
            with allure.step("Get set transaction downloaded request"):
                self.get_new_transaction_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.set_transaction_downloaded.value, live_data=live_data)
        return SendRequestContext().send_request(system, SendSetTransactionDownloaded(
            self.get_new_transaction_template, live_data)), prerequisite_transaction_template, upload_response

class Reconciliation(AbstractAssertionRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        prerequisite_transaction_response = None
        prerequisite_transaction_template = None
        prerequisite_prerequisite_response = None
        upload_response = None
        if self.prerequisites:
            try:
                self.prerequisites = self.prerequisites.split('\n')
            except AttributeError:
                pass
            prerequisite = self.prerequisites[-1].replace('\t', '').replace('•', '').strip()
            from utils.request_mapper.request_mapper_context import do_precondition_requests
            prerequisite_transaction_response, prerequisite_transaction_template, prerequisite_prerequisite_response = do_precondition_requests(
                under_test_request=prerequisite, prerequisites=self.prerequisites[:-1]).do_request(system)
            XMLAsserterContext(prerequisite_transaction_response).assert_no_errors()
            upload_response = _upload_response(prerequisite_transaction_response, prerequisite_prerequisite_response)
            with allure.step("Get Claim Count Reconciliation"):
                self.claim_count_reconciliation_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.reconciliation_transaction.value, live_data=live_data, prerequisites=[
                                                                                                             {"source":
                                                                                                                  prerequisite_transaction_response[
                                                                                                                      'request_xml'],
                                                                                                              "from": "login",
                                                                                                              "to": "login",
                                                                                                              "process": None},
                                                                                                             {"source":None,
                                                                                                              "from": prerequisite_transaction_template.tag,
                                                                                                              "to": "transactionName",
                                                                                                              "process": None},
                                                                                                             {"source":
                                                                                                                  prerequisite_transaction_response[
                                                                                                                      'request_xml'],
                                                                                                              "from": "pwd",
                                                                                                              "to": "pwd",
                                                                                                              "process": None}])
        else:
            with allure.step("Get Claim Count Reconciliation"):
                self.claim_count_reconciliation_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.reconciliation_transaction.value, live_data=live_data)
        # the condition is important so that any API search, get new, download, set downloaded can reach the upload transaction data
        return SendRequestContext().send_request(system, SendClaimCountConciliation(self.claim_count_reconciliation_template,
                                                                                live_data)), prerequisite_transaction_template, upload_response

class GetPersonInsuranceHistory(AbstractAssertionRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        prerequisite_transaction_response = None
        prerequisite_transaction_template = None
        prerequisite_prerequisite_response = None
        upload_response = None
        if self.prerequisites:
            try:
                self.prerequisites = self.prerequisites.split('\n')
            except AttributeError:
                pass
            prerequisite = self.prerequisites[-1].replace('\t', '').replace('•', '').strip()
            from utils.request_mapper.request_mapper_context import do_precondition_requests
            prerequisite_transaction_response, prerequisite_transaction_template, prerequisite_prerequisite_response = do_precondition_requests(
                under_test_request=prerequisite, prerequisites=self.prerequisites[:-1]).do_request(system)
            XMLAsserterContext(prerequisite_transaction_response).assert_no_errors()
            upload_response = _upload_response(prerequisite_transaction_response, prerequisite_prerequisite_response)
            with allure.step("Get Person Insurance History"):
                self.get_person_insurance_history_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.get_person_insurance_history.value, live_data=live_data, prerequisites=[
                        {"source":
                             prerequisite_transaction_response[
                                 'request_xml'],
                         "from": "login",
                         "to": "login",
                         "process": None},
                        {"source": prerequisite_transaction_template,
                         "from": "EmiratesIDNumber",
                         "to": "EmiratesID",
                         "process": None},
                        {"source": prerequisite_transaction_template,
                         "from": "UnifiedNumber",
                         "to": "UnifiedID",
                         "process": None},
                        {"source":
                             prerequisite_transaction_response[
                                 'request_xml'],
                         "from": "pwd",
                         "to": "pwd",
                         "process": None}])
        else:
            with allure.step("Get Person Insurance History"):
                self.get_person_insurance_history_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.get_person_insurance_history.value, live_data=live_data)
        # the condition is important so that any API search, get new, download, set downloaded can reach the upload transaction data
        return SendRequestContext().send_request(system,
                                                 SendGetPersonInsuranceHistory(self.get_person_insurance_history_template,
                                                                            live_data)), prerequisite_transaction_template, upload_response

class PayForQuality(AbstractRequestMapper):

    def do_request(self, system: Systems, live_data=None):
        if self.pay_for_quality_template is None:
            with allure.step("Get pay for quality request"):
                self.pay_for_quality_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=RequestsName.pay_for_quality.value, live_data=live_data, variables=None)
                self._record_template(RequestPrefix.pay_for_quality.value, self.pay_for_quality_template)
        return SendRequestContext().send_request(system, SendPayForQuality(self.pay_for_quality_template, live_data)), self.pay_for_quality_template, list(self.template_flow)


class MdmRequest(AbstractRequestMapper):
    """One MDM REST transaction: GetRequestTemplate (json_templates/mdm/) + its Send class, like PersonRegister."""
    request_name = None
    prefix = None
    sender = None

    def __init__(self, prerequisites):
        super().__init__(prerequisites)
        self.request_template = None

    def do_request(self, system: Systems, live_data=None):
        if self.request_template is None:
            with allure.step(f"Get {self.request_name} request"):
                self.request_template, variables, live_data = GetRequestTemplate().get_template_request(
                    request_name=self.request_name, live_data=live_data)
                self._record_template(self.prefix, self.request_template)
            self.live_data = live_data
        return SendRequestContext().send_request(system, self.sender(self.request_template, self.live_data)), \
            self.request_template, list(self.template_flow)

    def create_asserter(self, response, system_index=1):
        return JsonAsserterContext(response, self.sender.profile(), system_index=system_index)


class MdmBulkUsersInsert(MdmRequest):
    request_name, prefix, sender = RequestsName.mdm_bulk_users_insert.value, RequestPrefix.mdm_bulk_users_insert.value, SendMdmBulkUsersInsert


class MdmUserAdd(MdmRequest):
    request_name, prefix, sender = RequestsName.mdm_useradd.value, RequestPrefix.mdm_useradd.value, SendMdmUserAdd


class MdmUserAddBatch(MdmRequest):
    request_name, prefix, sender = RequestsName.mdm_useradd_batch.value, RequestPrefix.mdm_useradd_batch.value, SendMdmUserAdd


class MdmUserAddPayer(MdmRequest):
    request_name, prefix, sender = RequestsName.mdm_useradd_payer.value, RequestPrefix.mdm_useradd_payer.value, SendMdmUserAdd


class MdmUserAddProvider(MdmRequest):
    request_name, prefix, sender = RequestsName.mdm_useradd_provider.value, RequestPrefix.mdm_useradd_provider.value, SendMdmUserAdd


MDM_USERADD_STEP = (RequestsName.mdm_useradd.value, RequestPrefix.mdm_useradd.value, SendMdmUserAdd)
MDM_USERREMOVE_STEP = (RequestsName.mdm_userremove.value, RequestPrefix.mdm_userremove.value, SendMdmUserRemove)
MDM_USERREVOKE_STEP = (RequestsName.mdm_userrevoke.value, RequestPrefix.mdm_userrevoke.value, SendMdmUserRevoke)
MDM_LICENSEREMOVE_STEP = (RequestsName.mdm_licenseremove.value, RequestPrefix.mdm_licenseremove.value,
                          SendMdmLicenseRemove)


class MdmUserRequest(MdmRequest):
    """An MDM transaction on an existing user: the `steps` run first, in order, and their variables (username,
    license_1, ...) are passed on to the next step and to the request under test, like PriorRequest after
    PersonRegister. Each step is (request name, Precondition prefix, sender) and must succeed. The default is just
    'mdm useradd' (prefix MdmUserAdd); e.g. useradd + userremove sends the request under test as a removed user."""
    steps = (MDM_USERADD_STEP,)

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            return super().do_request(system=system, live_data=live_data)
        if self.request_template is None:
            step_live_data = self._split_step_live_data([prefix for _, prefix, _ in self.steps])
            variables = None
            for (request_name, prefix, sender), step_data in zip(self.steps, step_live_data):
                _, _, variables = self._send_step(system, request_name, prefix, sender, step_data, variables)
            with allure.step(f"Get {self.request_name} request"):
                self.request_template, variables, self.live_data = GetRequestTemplate().get_template_request(
                    request_name=self.request_name, variables=variables, live_data=live_data)
                self._record_template(self.prefix, self.request_template)
        return SendRequestContext().send_request(system, self.sender(self.request_template, self.live_data)), \
            self.request_template, list(self.template_flow)


class MdmLicenseAdd(MdmUserRequest):
    request_name, prefix, sender = RequestsName.mdm_licenseadd.value, RequestPrefix.mdm_licenseadd.value, SendMdmLicenseAdd


class MdmLicenseRemove(MdmUserRequest):
    request_name, prefix, sender = RequestsName.mdm_licenseremove.value, RequestPrefix.mdm_licenseremove.value, SendMdmLicenseRemove


class MdmLicenseRevoke(MdmUserRequest):
    request_name, prefix, sender = RequestsName.mdm_licenserevoke.value, RequestPrefix.mdm_licenserevoke.value, SendMdmLicenseRevoke


class MdmReset(MdmUserRequest):
    request_name, prefix, sender = RequestsName.mdm_reset.value, RequestPrefix.mdm_reset.value, SendMdmReset


class MdmUserRemove(MdmUserRequest):
    request_name, prefix, sender = RequestsName.mdm_userremove.value, RequestPrefix.mdm_userremove.value, SendMdmUserRemove


class MdmUserRevoke(MdmUserRequest):
    request_name, prefix, sender = RequestsName.mdm_userrevoke.value, RequestPrefix.mdm_userrevoke.value, SendMdmUserRevoke


# The same requests sent after the user or licence was taken away (USER_NOT_ACTIVE / SENDER_NOT_ACTIVE cases).
class MdmLicenseAddRemovedUser(MdmLicenseAdd):
    steps = (MDM_USERADD_STEP, MDM_USERREMOVE_STEP)


class MdmLicenseAddRevokedUser(MdmLicenseAdd):
    steps = (MDM_USERADD_STEP, MDM_USERREVOKE_STEP)


class MdmResetRemovedUser(MdmReset):
    steps = (MDM_USERADD_STEP, MDM_USERREMOVE_STEP)


class MdmResetRevokedUser(MdmReset):
    steps = (MDM_USERADD_STEP, MDM_USERREVOKE_STEP)


class MdmLicenseRemoveRemovedLicense(MdmLicenseRemove):
    steps = (MDM_USERADD_STEP, MDM_LICENSEREMOVE_STEP)


MDM_PAYER = "payer"
MDM_PROVIDER = "provider"


def _join_live_data(*parts):
    return ";".join(p.strip(";") for p in parts if p and p.strip(";")) or None


class MdmSoapRequest(AbstractRequestMapper):
    """A base SOAP transaction sent as MDM users: 'mdm useradd payer' / 'mdm useradd provider' run first (Precondition
    prefixes MdmUserAddPayer / MdmUserAddProvider), then the base SOAP mapper runs unchanged with each step's login,
    pwd, SenderID and ReceiverID passed as live data. Put it before the base mapper, e.g.
    MdmPriorRequest(MdmSoapRequest, PriorRequest). `steps` lists (step prefix, sender, receiver) in chain order; the
    last one is the request under test. Our entries go before the row's, so the Excel row still overrides them."""
    steps = ()
    useradd = {MDM_PAYER: (RequestsName.mdm_useradd_payer.value, RequestPrefix.mdm_useradd_payer.value),
               MDM_PROVIDER: (RequestsName.mdm_useradd_provider.value, RequestPrefix.mdm_useradd_provider.value)}

    def __init__(self, prerequisites):
        super().__init__(prerequisites)
        self.mdm_users = None
        self.mdm_live_data = None

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            # Only the request under test runs, with its isolated template and template credentials.
            return super().do_request(system=system, live_data=live_data)
        if self.mdm_users is None:
            self.mdm_users = {}
            for role in (MDM_PAYER, MDM_PROVIDER):
                if any(role in (sender, receiver) for _, sender, receiver in self.steps):
                    self.mdm_users[role] = self._create_mdm_user(system, role)
            *chain, (_, sender, receiver) = self.steps
            self.prerequisites = _join_live_data(
                *(self._login_live_data(s, r, f"{prefix}.") for prefix, s, r in chain), self.prerequisites)
            self.mdm_live_data = self._login_live_data(sender, receiver)
        return super().do_request(system=system, live_data=_join_live_data(self.mdm_live_data, live_data))

    def _create_mdm_user(self, system: Systems, role):
        request_name, prefix = self.useradd[role]
        useradd_live_data, self.prerequisites = extract_step_live_data(self.prerequisites, prefix)
        with allure.step(f"Get {request_name} request"):
            useradd_template, variables, useradd_live_data = GetRequestTemplate().get_template_request(
                request_name=request_name, live_data=useradd_live_data)
            self._record_template(prefix, useradd_template)
        useradd_response = SendRequestContext().send_request(system, SendMdmUserAdd(useradd_template,
                                                                                     useradd_live_data))
        JsonAsserterContext(useradd_response, SendMdmUserAdd.profile()).assert_no_errors()
        # username/license are read from the body sent, so a Precondition override of them is used for the SOAP login.
        password = next(v["tag_values"][0] for v in variables if v.get("tag_variables") == ["password"])
        return {"login": useradd_template["username"], "pwd": password,
                "license": useradd_template["licenses"][0]["licenseNumber"]}

    def _login_live_data(self, sender, receiver, prefix=""):
        """Live data that makes a SOAP step log in and send as `sender` (and address `receiver`)."""
        sender, receiver = self.mdm_users[sender], self.mdm_users.get(receiver)
        entries = []
        if os.environ.get(EnvVar.USE_SPECIFIC_LOGIN) != "true":
            # With a specific login the sender swaps the login, so the template password that goes with it is kept.
            entries += [f"Body.UploadTransaction.login={sender['login']}",
                        f"Body.UploadTransaction.pwd={sender['pwd']}"]
        entries.append(f"Header.SenderID={sender['license']}")
        if receiver:
            entries.append(f"Header.ReceiverID={receiver['license']}")
        return ";".join(prefix + entry for entry in entries)


class MdmPersonRegister(MdmSoapRequest, PersonRegister):
    steps = ((RequestPrefix.person_register.value, MDM_PAYER, None),)


class MdmPriorRequest(MdmSoapRequest, PriorRequest):
    steps = ((RequestPrefix.person_register.value, MDM_PAYER, None),
             (RequestPrefix.prior_request.value, MDM_PROVIDER, MDM_PAYER))


class MdmPriorAuthorization(MdmSoapRequest, PriorAuthorization):
    steps = ((RequestPrefix.person_register.value, MDM_PAYER, None),
             (RequestPrefix.prior_request.value, MDM_PROVIDER, MDM_PAYER),
             (RequestPrefix.prior_authorization.value, MDM_PAYER, MDM_PROVIDER))


class MdmClaimSubmission(MdmSoapRequest, ClaimSubmission):
    steps = ((RequestPrefix.person_register.value, MDM_PAYER, None),
             (RequestPrefix.prior_request.value, MDM_PROVIDER, MDM_PAYER),
             (RequestPrefix.claim_submission.value, MDM_PROVIDER, MDM_PAYER))


class MdmRemittanceAdvice(MdmSoapRequest, RemittanceAdvice):
    steps = ((RequestPrefix.person_register.value, MDM_PAYER, None),
             (RequestPrefix.prior_request.value, MDM_PROVIDER, MDM_PAYER),
             (RequestPrefix.claim_submission.value, MDM_PROVIDER, MDM_PAYER),
             (RequestPrefix.remittance_advice.value, MDM_PAYER, MDM_PROVIDER))


@dataclass(frozen=True)
class CocStep:
    """One COC transaction: its request name (template), Precondition prefix, sender, and the live data it always
    gets. That live data goes before the row's, so a test case can still override it (e.g. ApplicationStatus=FOO)."""
    request_name: str
    prefix: str
    sender: type
    defaults: str = None
    may_fail: bool = False          # 'submitted!' in brackets: sent, but its result does not stop the chain


def _coc_step(name, sender, defaults=None):
    return CocStep(RequestsName[name].value, RequestPrefix[name].value, sender, defaults)


def _coc_actions(*actions):
    return f"COCs[1].Actions={{json:{json.dumps(list(actions))}}}"


# The default Person Register template, unchanged; a test case shapes it with PersonRegister. Precondition entries.
COC_PERSON_REGISTER = CocStep(RequestsName.person_register.value, RequestPrefix.person_register.value,
                              SendPersonRegister)
REQUEST_COC = _coc_step("request_coc", SendRequestCoc)
COC_DETAILS_ENQUIRY = _coc_step("coc_details_enquiry", SendCocDetailsEnquiry)
COC_PAID = _coc_step("coc_paid", SendCocActions)

# The REST steps a COC request name can use, as the request under test or in brackets before it.
COC_STEPS = {step.request_name: step for step in (
    COC_DETAILS_ENQUIRY,
    _coc_step("coc_details_enquiry_by_emirates_id", SendCocDetailsEnquiry),
    _coc_step("coc_submitted", SendCocReconciliationStatus, "ApplicationStatus=SUBMITTED"),
    _coc_step("coc_returned_incomplete", SendCocReconciliationStatus, "ApplicationStatus=RETURNED_INCOMPLETE"),
    _coc_step("coc_resubmitted", SendCocReconciliationStatus, "ApplicationStatus=RESUBMITTED"),
    _coc_step("coc_approved", SendCocReconciliationStatus, "ApplicationStatus=APPROVED"),
    _coc_step("coc_rejected", SendCocReconciliationStatus, "ApplicationStatus=REJECTED"),
    _coc_step("coc_withdrawn", SendCocReconciliationStatus, "ApplicationStatus=WITHDRAWN"),
    COC_PAID,
    _coc_step("coc_block", SendCocActions, _coc_actions("BLOCK")),
    _coc_step("coc_freeze", SendCocActions, _coc_actions("FREEZE")),
    _coc_step("coc_freeze_block", SendCocActions, _coc_actions("FREEZE", "BLOCK")),
    _coc_step("coc_unfreeze", SendCocActions, _coc_actions("UNFREEZE")),
    _coc_step("coc_unblock", SendCocActions, _coc_actions("UNBLOCK")),
    _coc_step("coc_unfreeze_unblock", SendCocActions, _coc_actions("UNFREEZE", "UNBLOCK")),
    _coc_step("coc_penalty_adjustment", SendCocPenaltyAdjustment),
)}
_COC_NAME = re.compile(r'^\s*(.+?)\s*(?:\((.*)\))?\s*$', re.DOTALL)


def coc_request(under_test_request, prerequisites):
    """The COC mapper for a request name such as 'coc rejected (submitted > returned incomplete > resubmitted)', or
    None when the name is not a COC transaction. The steps in brackets run in order before the request under test;
    their 'coc ' can be left out."""
    match = _COC_NAME.match(under_test_request or "")
    if not match:
        return None
    request_name, steps_text = _coc_name(match.group(1)), match.group(2)
    if request_name == REQUEST_COC.request_name:
        if steps_text is not None:
            raise Exception(f"'{under_test_request}': request coc runs after Person Register only and takes no steps.")
        return CocRequest(prerequisites, REQUEST_COC)
    if request_name not in COC_STEPS:
        return None
    steps = []
    for part in (steps_text or "").split(">"):
        if not part.strip():
            if steps_text is not None and steps_text.strip():
                raise Exception(f"Empty step in '{under_test_request}'. Separate the steps with '>'.")
            continue
        name = _coc_name(part)
        may_fail = name.endswith("!")
        name = name.rstrip("!").strip()
        step = COC_STEPS.get(name) or COC_STEPS.get(f"coc {name}")
        if step is None:
            known = ", ".join(n[len("coc "):] for n in COC_STEPS)
            raise Exception(f"Unknown COC step '{part.strip()}' in '{under_test_request}'. Known steps: {known}")
        steps.append(replace(step, may_fail=True) if may_fail else step)
    return CocRequest(prerequisites, COC_STEPS[request_name], tuple(steps))


def _coc_name(text):
    return " ".join(text.replace("_", " ").lower().split())


def _coc_variable(name, value):
    """A variable record that later templates read as {{VAR.<name>}}, like one a template declared."""
    return {"tag_name": name, "tag_location": None, "tag_functions": [], "tag_values": [value],
            "tag_variables": [name]}


def _last_response(response):
    return response[-1] if isinstance(response, list) else response


def _is(step, known):
    """Same COC step, also for a copy made by 'step!' (may fail)."""
    return step.request_name == known.request_name


REST_VARIANT = "variant"
REST_RAW_BODY = "rawbody"
_REST_OPTION = re.compile(r'^\s*rest\.(\w+)\s*=(.*)$', re.IGNORECASE | re.DOTALL)


def _pop_rest_options(live_data):
    """Take the 'Rest.<option>=value' entries (Variant, RawBody) out of the request under test's Test Data. They
    change how it is sent, not its body. Returns ({option: value}, the remaining live data)."""
    if not live_data:
        return {}, live_data
    options, remaining = {}, []
    for entry in live_data.split(';'):
        match = _REST_OPTION.match(entry)
        if not match:
            remaining.append(entry)
            continue
        option, value = match.group(1).lower(), match.group(2).strip()
        if option not in (REST_VARIANT, REST_RAW_BODY):
            raise Exception(f"Unknown Test Data option 'Rest.{match.group(1)}'. Known: Rest.Variant, Rest.RawBody")
        options[option] = value
    return options, _join_live_data(*remaining)


class CocRequest(AbstractRequestMapper):
    """COC Reconciliation (Accela via Kong). Full scenario: Person Register (lapsed policy) -> Request COC -> the
    bracketed steps -> the request under test. Every step must succeed and takes Precondition entries with its own
    prefix (PersonRegister., RequestCoc., CocSubmitted., CocResubmitted[2]., ...). A bracketed step written with '!'
    (e.g. 'submitted!') may fail: it is sent, and the chain goes on whatever its result. The first paid step gets a
    details enquiry right before it (prefix CocDetailsEnquiry), and every paid step pays the last enquiry's
    PayablePenalty (an enquiry on a paid COC answers -103, so a second paid step gets none).

    Test Data entries for the request under test only (not sent in the body):
      Rest.Variant=<name>   send it as a variant of resources/rest/coc.json (another token scope, no token, ...)
      Rest.RawBody=<text>   send <text> as the body, as is (e.g. invalid JSON); the template is not used

    Variables for the templates: emirates_id (Person Register), coc_ref (Request COC response), app_ref (one Accela
    application for the whole chain), case_ref (manual actions) and payable_penalty (details enquiry). Single API
    sends only the request under test; give it the COC reference as test data."""

    def __init__(self, prerequisites, request: CocStep, steps=()):
        super().__init__(prerequisites)
        self.request = request
        self.steps = steps
        self.request_template = None
        self.live_data = None
        self.rest_options = {}

    def _chain(self):
        """The steps sent before the request under test. Every paid step, in brackets or under test, follows a
        details enquiry, so it pays the current PayablePenalty."""
        if self.request is REQUEST_COC:
            return (COC_PERSON_REGISTER,)
        chain = [COC_PERSON_REGISTER, REQUEST_COC]
        paid = False
        for step in self.steps + (self.request,):
            if _is(step, COC_PAID) and not paid and not _is(chain[-1], COC_DETAILS_ENQUIRY):
                chain.append(COC_DETAILS_ENQUIRY)
            paid = paid or _is(step, COC_PAID)
            chain.append(step)
        return tuple(chain[:-1])

    @staticmethod
    def _defaults(step, payable_penalty):
        if _is(step, COC_PAID) and payable_penalty is not None:
            return _join_live_data(step.defaults,
                                   f"COCs[1].Payment.PaidAmount={{json:{json.dumps(payable_penalty)}}}")
        return step.defaults

    def do_request(self, system: Systems, live_data=None):
        if self.request_template is None:
            year = datetime.now().year
            variables = [_coc_variable("app_ref", generate_numbers_id(f"HSREC-{year}", "6")),
                         _coc_variable("case_ref", generate_numbers_id("DOHCASE", "6"))]
            chain = () if self._should_use_single_request() else self._chain()
            step_live_data = self._split_step_live_data([step.prefix for step in chain])
            payable_penalty = None
            for step, step_data in zip(chain, step_live_data):
                response, _, variables = self._send_step(system, step.request_name, step.prefix, step.sender,
                                                         _join_live_data(self._defaults(step, payable_penalty),
                                                                         step_data), variables,
                                                         check=not step.may_fail)
                if step is REQUEST_COC:
                    variables.append(_coc_variable("coc_ref", self._coc_reference(response)))
                elif _is(step, COC_DETAILS_ENQUIRY):
                    penalty = self._payable_penalty(response)
                    if penalty is not None:
                        payable_penalty = penalty
                        variables.append(_coc_variable("payable_penalty", payable_penalty))
            self.rest_options, live_data = _pop_rest_options(live_data)
            with allure.step(f"Get {self.request.request_name} request"):
                self.request_template, variables, self.live_data = GetRequestTemplate().get_template_request(
                    request_name=self.request.request_name, variables=variables,
                    live_data=_join_live_data(self._defaults(self.request, payable_penalty), live_data))
                if REST_RAW_BODY in self.rest_options:
                    self.request_template = RawBody(self.rest_options[REST_RAW_BODY])
                    self.live_data = None       # the template, and so its live data, is not sent
                self._record_template(self.request.prefix, self.request_template)
        return SendRequestContext().send_request(system, self._sender()), \
            self.request_template, list(self.template_flow)

    def _sender(self):
        variant = self.rest_options.get(REST_VARIANT)
        if not variant:
            return self.request.sender(self.request_template, self.live_data)
        if not issubclass(self.request.sender, SendRestRequest):
            raise Exception(f"Rest.Variant applies to the COC REST services only, not to {self.request.request_name}")
        service = rest_registry().get_service(self.request.sender.service).variant(variant)
        allure.attach(f"{service.name} variant '{service.variant_name}'", name="REST service variant",
                      attachment_type=allure.attachment_type.TEXT)
        return self.request.sender(self.request_template, self.live_data, service=service)

    def create_asserter(self, response, system_index=1):
        return asserter_for(self.request.sender, response, system_index=system_index)

    @staticmethod
    def _coc_reference(response):
        content = _last_response(response).get('content') or ""
        match = re.search(r'<(?:[\w.-]+:)?ReferenceNumber>\s*([^<\s]+)\s*</(?:[\w.-]+:)?ReferenceNumber>', content)
        if not match:
            raise AssertionError(f"Request COC response has no ReferenceNumber:\n{content[:1000]}")
        return match.group(1)

    @staticmethod
    def _payable_penalty(response):
        try:
            results = json.loads(_last_response(response).get('content') or "")["COCResults"]
            return results[0]["PayablePenalty"]
        except (ValueError, KeyError, IndexError, TypeError):
            return None


class DefaultAbstractRequest(AbstractRequestMapper):

    def __init__(self, prerequisites, request_name):
        super().__init__(prerequisites)
        self.request_name = request_name

    def do_request(self, system: Systems, live_data=None):
        raise Exception(f"Unexpected type of request {self.request_name}")
