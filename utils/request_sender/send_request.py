"""SOAP senders: send a built SOAP template to the old system (Shafafiya), the new system (2.0) or both.

Every sender is a declaration on one of two bases:

- SoapUploadSender: a transaction uploaded through the UploadTransaction web method. The template is packed into
  the fileContent of an upload envelope (plain, zipped, or zipped twice), the login is swapped when a specific login
  is set, and the envelope is sent. It supports all four systems (old, new, dual systems, dual old system).
- SoapMethodSender: a web method that is sent as built (SearchTransactions, RequestCOC, ...): old and new system.

To add one, declare a subclass with its label, template/action and the IDs of its "Request URL and action"
attachments. The attachment IDs are what the CSV and Azure reports look up: keep them as they are.
tests/test_soap_senders_snapshot.py records what every sender does.
"""
import base64
import json
import re
from abc import ABC, abstractmethod
import xml.etree.ElementTree as ET
import os

import allure

from functions.custom_functions import generate_filename, zip_file, zip_files
from utils.api_client import APIClient
from utils.request_sender.soap_action_enums import SoapAction
from utils.template_generator.requests_name_enums import RequestsName
from utils.template_generator.template_generator import GetRequestTemplate
from utils.env_vars import EnvVar


def _format_unused_live_data(live_data_str):
    if not live_data_str:
        return ""
    lines = []
    for entry in live_data_str.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        if "=" in entry:
            key, value = entry.split("=", 1)
            key, value = key.strip(), value.strip()
            key = key.replace("<", "&lt;").replace(">", "&gt;")
            if not key:
                lines.append(f"  - (empty tag name) = '{value}'  ← stray '={value}' in test data")
            else:
                lines.append(f"  - '{key}' = '{value}'")
        else:
            lines.append(f"  - (no '=' found): '{entry}'")
    return "\n".join(lines)


def encode_xml(template):
    string_xml = ET.tostring(template, encoding="unicode")
    bytes_xml = string_xml.encode("utf-8")
    base64_xml = base64.b64encode(bytes_xml)
    base64_string_xml = base64_xml.decode("utf-8")
    return base64_string_xml

def encode_zipped(zip_file):
    encoded_data = base64.b64encode(zip_file)
    return encoded_data.decode("utf-8")

def change_login(template, namespace_value, payer_or_provider:str):
    """
    Change the login of the template to a specific login if the USE_SPECIFIC_LOGIN environment variable is set to true.
    :param template: The template to change the login of.
    :param namespace_value: The namespace value of the template.
    :param payer_or_provider: The payer or provider to change the login of.
    :return: The template with the changed login.
    """
    if os.environ.get(EnvVar.USE_SPECIFIC_LOGIN) == "true":
        if payer_or_provider == "payer":
            template.find(f".//{{{namespace_value}}}login").text = os.environ.get(EnvVar.PAYER_VALUE)
        elif payer_or_provider == "provider":
            template.find(f".//{{{namespace_value}}}login").text = os.environ.get(EnvVar.PROVIDER_VALUE)
        elif payer_or_provider == "tpa":
            template.find(f".//{{{namespace_value}}}login").text = os.environ.get(EnvVar.TPA_VALUE)
        elif payer_or_provider == "pharmacy":
            template.find(f".//{{{namespace_value}}}login").text = os.environ.get(EnvVar.PHARMACY_VALUE)
    return template

class SendRequest(ABC):

    def __init__(self, template, variables):
        self.template = template
        if variables is None:
            self.variables = ""
        else:
            self.variables = variables

    with open("resources/system_defaults.json", "r") as defaults_file:
        defaults = json.load(defaults_file)

    @staticmethod
    def _custom_new_system_url():
        """Return the user-supplied NEW_TARGET_URL exactly as entered."""
        url = os.environ.get(EnvVar.NEW_TARGET_URL)
        if not url:
            raise ValueError("2.0 environment is set to 'custom' but no custom URL was provided")
        return url

    def get_new_system_url(self):
        env = os.environ.get(EnvVar.NEW_TARGET_ENVIRONMENT)
        if env and env.lower() == "custom":
            return self._custom_new_system_url()
        if env and env.lower() == "dev":
            return self.defaults.get('new_system').get('dev_url')
        if env and env.lower() == "uat":
            return self.defaults.get('new_system').get('uat_url')
        if env and env.lower() == "stage":
            return self.defaults.get('new_system').get('stage_url')
        return self.defaults.get('new_system').get('url')

    def get_new_system_claim_checker_url(self):
        env = os.environ.get(EnvVar.NEW_TARGET_ENVIRONMENT)
        if env and env.lower() == "custom":
            return self._custom_new_system_url()
        if env and env.lower() == "dev":
            return self.defaults.get('claim_checker').get('new_system').get('dev_url')
        if env and env.lower() == "uat":
            return self.defaults.get('claim_checker').get('new_system').get('uat_url')
        if env and env.lower() == "stage":
            return self.defaults.get('claim_checker').get('new_system').get('stage_url')
        return self.defaults.get('claim_checker').get('new_system').get('url')

    @abstractmethod
    def send_request_old_system(self):
        pass

    @abstractmethod
    def send_request_new_system(self):
        pass


class SendDualSystemRequest(SendRequest):

    @abstractmethod
    def send_request_dual_systems(self):
        pass

    @abstractmethod
    def send_request_dual_old_system(self):
        pass


UNMATCHED_LIVE_DATA = "Live data not fully consumed. The following entries could not be matched to any field in the template:\n"
NO_LIVE_DATA_ACCEPTED = "Live data not fully consumed. This request type does not accept live data, but the following was provided:\n"
OLD_RESPONSE_ID, NEW_RESPONSE_ID, REQUEST_ID = "33a829", "a4b5d4", "98efcb"


def _namespace(template):
    return re.search(r'xmlns:ns1="([^"]+)"', ET.tostring(template, encoding="unicode")).group(1)


def _post(url, url_id, response_id, template, soap_action):
    """Attach the URL and action and the request, send it, attach the response (inside the caller's Allure step)."""
    body = ET.tostring(template, encoding="unicode")
    allure.attach(f"URL: {url}\nAction: {soap_action}", name=f"{url_id} - Request URL and action",
                  attachment_type=allure.attachment_type.TEXT)
    allure.attach(body, name=f"{REQUEST_ID} - Request", attachment_type=allure.attachment_type.XML)
    response = APIClient().send_request(url=url, xml_body=body, soap_action=soap_action)
    allure.attach(response['content'], name=f"{response_id} - Response", attachment_type=allure.attachment_type.XML)
    return response


class SoapUploadSender(SendDualSystemRequest):
    """A transaction sent through UploadTransaction, inside an upload envelope.

    label           step titles: "Send {label} - Old System", "- New System", "- Old System Production", "- Old System PTE"
    subject         envelope step title: "Get upload transaction request for {subject}"
    upload_request  the RequestsName of the upload envelope template
    login           whose login replaces the envelope's when USE_SPECIFIC_LOGIN is on (payer, provider, tpa)
    packing         "xml" (base64 XML), "zip" (zipped) or "zip2" (the template zipped twice in one archive)
    claim_checker   send to the Claim Checker service URLs instead of the web service
    url_ids         "Request URL and action" attachment IDs: (old, new, dual systems new, dual old production,
                    dual old PTE); dual systems old uses the old ID
    """
    label = subject = upload_request = login = None
    packing = "xml"
    claim_checker = False
    url_ids = ()

    def _envelope(self):
        """The upload envelope with the template packed into it, and its namespace."""
        if self.packing == "xml":
            self.variables = f"Body.UploadTransaction.fileContent={encode_xml(self.template)};" + self.variables
        else:
            packed = zip_file(self.template) if self.packing == "zip" else zip_files(self.template, self.template)
            self.variables = (f"Body.UploadTransaction.fileContent={encode_zipped(packed)};"
                              f"Body.UploadTransaction.fileName={generate_filename(extension='zip')};" + self.variables)
        with allure.step(f"Get upload transaction request for {self.subject}"):
            template, _, live_data = GetRequestTemplate().get_template_request(
                request_name=self.upload_request.value, live_data=self.variables)
            namespace_value = _namespace(template)
            template = change_login(template, namespace_value, self.login)
            if live_data is not None and live_data != '':
                raise Exception(UNMATCHED_LIVE_DATA + _format_unused_live_data(live_data))
        return template, f"{namespace_value}{SoapAction.UPLOAD_TRANSACTION.value}"

    def _old_urls(self):
        return (self.defaults['claim_checker'] if self.claim_checker else self.defaults)['old_system']

    def _old_url(self):
        key = 'production_url' if os.environ.get(EnvVar.TARGET_ENVIRONMENT) == "production" else 'pte_url'
        return self._old_urls()[key]

    def _new_url(self):
        return self.get_new_system_claim_checker_url() if self.claim_checker else self.get_new_system_url()

    def _send(self, system, url, url_id, response_id, envelope):
        with allure.step(f"Send {self.label} - {system}"):
            return _post(url, url_id, response_id, *envelope)

    def send_request_old_system(self):
        envelope = self._envelope()
        return self._send("Old System", self._old_url(), self.url_ids[0], OLD_RESPONSE_ID, envelope)

    def send_request_new_system(self):
        envelope = self._envelope()
        return self._send("New System", self._new_url(), self.url_ids[1], NEW_RESPONSE_ID, envelope)

    def send_request_dual_systems(self):
        envelope = self._envelope()
        return [self._send("Old System", self._old_url(), self.url_ids[0], OLD_RESPONSE_ID, envelope),
                self._send("New System", self._new_url(), self.url_ids[2], NEW_RESPONSE_ID, envelope)]

    def send_request_dual_old_system(self):
        envelope = self._envelope()
        return [self._send("Old System Production", self._old_urls()['production_url'], self.url_ids[3],
                           OLD_RESPONSE_ID, envelope),
                self._send("Old System PTE", self._old_urls()['pte_url'], self.url_ids[4], NEW_RESPONSE_ID, envelope)]


class SoapMethodSender(SendRequest):
    """A web method sent as built, to the old system's PTE URL or the new system.

    label        step titles: "Send {label} - Old System" / "- New System"
    soap_action  the SoapAction
    url_ids      "Request URL and action" attachment IDs: (old, new)
    unused_live_data_message  the error when live data is left over (these templates take none)
    """
    label = soap_action = None
    url_ids = ()
    unused_live_data_message = NO_LIVE_DATA_ACCEPTED

    def _send(self, system, url, url_id, response_id):
        namespace_value = _namespace(self.template)
        with allure.step(f"Send {self.label} - {system}"):
            if self.variables:
                raise Exception(self.unused_live_data_message + _format_unused_live_data(self.variables))
            return _post(url, url_id, response_id, self.template, f"{namespace_value}{self.soap_action.value}")

    def send_request_old_system(self):
        return self._send("Old System", self.defaults['old_system']['pte_url'], self.url_ids[0], OLD_RESPONSE_ID)

    def send_request_new_system(self):
        return self._send("New System", self.get_new_system_url(), self.url_ids[1], NEW_RESPONSE_ID)


# --- Uploads --------------------------------------------------------------------------------------------------------
# url_ids: (old, new, dual systems new, dual old production, dual old PTE)

class SendPersonRegister(SoapUploadSender):
    label, subject, login = "Person Register Request", "person register", "payer"
    upload_request = RequestsName.person_register_upload_transaction
    url_ids = ("502a68", "1dac54", "084971", "3c4909", "8d6142")


class SendPersonRegisterProvider(SendPersonRegister):
    login = "provider"
    upload_request = RequestsName.person_register_provider_upload_transaction


class SendPersonRegisterTPA(SendPersonRegister):
    login = "tpa"
    upload_request = RequestsName.person_register_tpa_upload_transaction


class SendPriorRequest(SoapUploadSender):
    label, subject, login = "Prior Request", "prior request", "provider"
    upload_request = RequestsName.prior_request_upload_transaction
    url_ids = ("502a68", "9b81e2", "fecb4c", "41d6bc", "6c10ef")


class SendPriorRequestZipped(SendPriorRequest):
    packing = "zip"
    url_ids = ("502a68", "a47436", "371d31", "1d2da7", "f27bc8")


class SendPriorRequestMultipleXmls(SendPriorRequest):
    packing = "zip2"
    url_ids = ("502a68", "abd4b6", "4a4457", "f7e50d", "321876")


class SendPriorAuthorization(SoapUploadSender):
    label, subject, login = "Prior Authorization", "prior authorization", "payer"
    upload_request = RequestsName.prior_authorization_upload_transaction
    url_ids = ("502a68", "601f72", "825327", "c0eb78", "b5b47f")


class SendPriorAuthorizationTPA(SendPriorAuthorization):
    login = "tpa"
    upload_request = RequestsName.prior_authorization_tpa_upload_transaction


class SendClaimSubmission(SoapUploadSender):
    label, subject, login = "Claim Submission", "claim submission", "provider"
    upload_request = RequestsName.claim_submission_upload_transaction
    url_ids = ("502a68", "df2a7e", "c0d994", "5a5e00", "2e8cc6")


class SendClaimSubmissionZipped(SendClaimSubmission):
    label, packing = "Claim Submission Zipped", "zip"


class SendClaimChecker(SendClaimSubmission):
    label, subject, claim_checker = "Claim Checker", "claim checker", True


class SendClaimCheckerZipped(SendClaimChecker):
    label, packing = "Claim Checker Zipped", "zip"


class SendRemittanceAdvice(SoapUploadSender):
    label, subject, login = "Remittance Advice", "remittance advice", "payer"
    upload_request = RequestsName.remittance_advice_upload_transaction
    url_ids = ("502a68", "a6a12d", "f94a22", "117cdc", "ce7fdf")


class SendRemittanceAdviceTPA(SendRemittanceAdvice):
    login = "tpa"
    upload_request = RequestsName.remittance_advice_tpa_upload_transaction


class SendCostSubmission(SoapUploadSender):
    label, subject, login = "Cost Submission", "cost submission", "provider"
    upload_request = RequestsName.cost_submission_upload_transaction
    url_ids = ("502a68", "5dbe57", "ad22c9", "a387b7", "66108b")


class SendCostSubmissionZipped(SendCostSubmission):
    label, packing = "Cost Submission Zipped", "zip"


class SendPayForQuality(SoapUploadSender):
    label, subject, login = "Pay For Quality", "pay for quality", "payer"
    upload_request = RequestsName.pay_for_quality_upload_transaction
    url_ids = ("3b7e91", "c2f4a8", "c2f4a8", "8d1f3c", "5a9b2e")


# --- Web methods sent as built ---------------------------------------------------------------------------------------
# url_ids: (old, new)

class SendSearchTransactions(SoapMethodSender):
    label, soap_action, url_ids = "Search Transactions", SoapAction.SEARCH_TRANSACTIONS, ("502a68", "8c4001")


class SendClaimCountConciliation(SoapMethodSender):
    label, soap_action = "Count Claim Reconciliation", SoapAction.GET_CLAIM_COUNT_RECONCILIATION
    url_ids = ("502a68", "8c4001")


class SendGetPersonInsuranceHistory(SoapMethodSender):
    label, soap_action = "Get Person Insurance History", SoapAction.GET_PERSON_INSURANCE_HISTORY
    url_ids = ("511ss8", "8c9901")


class SendGetNewPriorAuthorizationTransactions(SoapMethodSender):
    label = "Get New Prior Authorization Transactions"
    soap_action, url_ids = SoapAction.GET_NEW_PRIOR_AUTHORIZATION_TRANSACTIONS, ("502a68", "9b425b")


class SendGetNewTransaction(SoapMethodSender):
    label, soap_action, url_ids = "Get Transaction", SoapAction.GET_NEW_TRANSACTIONS, ("502a68", "b1632b")


class SendDownloadTransaction(SoapMethodSender):
    label, soap_action, url_ids = "Download Transaction", SoapAction.DOWNLOAD_TRANSACTION_FILE, ("502a68", "8c9a40")


class SendSetTransactionDownloaded(SoapMethodSender):
    label, soap_action = "Set Transaction Downloaded", SoapAction.SET_TRANSACTION_DOWNLOADED
    url_ids = ("502a68", "43a0fd")


class SendRequestCoc(SoapMethodSender):
    """RequestCOC web method (not an upload): the envelope is sent as built, like GetPersonInsuranceHistory."""
    label, soap_action, url_ids = "Request COC", SoapAction.REQUEST_COC, ("502a68", "1dac54")
    unused_live_data_message = UNMATCHED_LIVE_DATA
