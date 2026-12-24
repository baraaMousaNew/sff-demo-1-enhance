"""The COC Reconciliation chains (Person Register -> Request COC -> status steps -> request under test), without network."""
import json
import re
from datetime import datetime, timedelta

import pytest

from tests.rest_fixtures import response
from utils.env_vars import EnvVar
from utils.request_mapper.request_mapper import CocRequest
from utils.request_mapper.request_mapper_context import do_requests
from utils.request_sender.send_coc_request import SendCocRequest
from utils.request_sender.send_request import SendPersonRegister, SendRequestCoc
from utils.request_sender.send_request_context import SendRequestContext
from utils.request_sender.system_enums import Systems
from utils.rest.registry import reset_rest_registry

COC_REF = "7654321"
PAYABLE = 1800.0
UPLOAD_OK = "<UploadTransactionResponse><UploadTransactionResult>0</UploadTransactionResult></UploadTransactionResponse>"
# The real RequestCOC answer: the result code sits in MemberDetails/ResultCode, not in a RequestCOCResult element
REQUEST_COC_OK = ("<soapenv:Envelope xmlns:soapenv=\"http://schemas.xmlsoap.org/soap/envelope/\">"
                  "<soap:Body xmlns:soap=\"http://schemas.xmlsoap.org/soap/envelope/\">"
                  "<RequestCOCResponse xmlns=\"https://www.shafafiya.org/v2/\"><MemberDetails><ResultCode>0</ResultCode>"
                  "<ResultDescription>COC request completed successfully</ResultDescription><Members><Member>"
                  f"<EmiratesIDNumber>784-1960-9803834-0</EmiratesIDNumber><ReferenceNumber>{COC_REF}</ReferenceNumber>"
                  "</Member></Members></MemberDetails></RequestCOCResponse></soap:Body></soapenv:Envelope>")


def coc_success(payable=PAYABLE):
    return {"ResultCode": 0, "ResultDescription": "Success",
            "COCResults": [{"COCReferenceNumber": COC_REF, "COCResultCode": 0, "COCResultDescription": "Success",
                            "PayablePenalty": payable}]}


@pytest.fixture(autouse=True)
def fresh_registry():
    reset_rest_registry()
    yield
    reset_rest_registry()


def run(name, monkeypatch, sequence="full_scenario", preconditions=None, live_data=None, rest_reply=None):
    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, sequence)
    sent = []

    def send_request(self, system, sender):
        sent.append(sender)
        # The real senders refuse live data that matched no field; the defaults and Precondition entries must all land.
        assert not sender.variables, f"unconsumed live data for {type(sender).__name__}: {sender.variables}"
        if isinstance(sender, SendPersonRegister):
            return {"status_code": 200, "content": UPLOAD_OK}
        if isinstance(sender, SendRequestCoc):
            return {"status_code": 200, "content": REQUEST_COC_OK}
        return rest_reply(sender) if rest_reply else response(200, coc_success())

    monkeypatch.setattr(SendRequestContext, "send_request", send_request)
    mapper = do_requests(name, preconditions)
    _, body, template_flow = mapper.do_request(Systems.NEW_SYSTEM, live_data=live_data)
    # The request templates only; mapper.template_flow also has each REST step's recorded '<prefix>Response'.
    return mapper, sent, body, [entry for entry in template_flow
                                if not re.sub(r"\[\d+\]$", "", entry[0]).endswith("Response")]


def labels(template_flow):
    return [label for label, _ in template_flow]


def test_names_route_to_the_coc_mapper():
    for name in ("request coc", "coc details enquiry", "coc approved", "coc paid (submitted > approved)",
                 "COC Rejected (Submitted > Returned_Incomplete > coc resubmitted)", "coc penalty adjustment"):
        assert isinstance(do_requests(name, None), CocRequest), name
    assert not isinstance(do_requests("coc something else", None), CocRequest)


def test_unknown_step_is_rejected():
    with pytest.raises(Exception, match="Unknown COC step 'approve'"):
        do_requests("coc rejected (submitted > approve)", None)
    with pytest.raises(Exception, match="Empty step"):
        do_requests("coc rejected (submitted >)", None)


def test_status_chain_in_order_with_one_application(monkeypatch):
    _, sent, body, template_flow = run("coc rejected (submitted > returned incomplete > resubmitted)", monkeypatch)
    assert labels(template_flow) == ["PersonRegister", "RequestCoc", "CocSubmitted", "CocReturnedIncomplete",
                                     "CocResubmitted", "CocRejected"]
    statuses = [t["ApplicationStatus"] for _, t in template_flow[2:]]
    assert statuses == ["SUBMITTED", "RETURNED_INCOMPLETE", "RESUBMITTED", "REJECTED"]
    assert len({t["ApplicationReferenceNumber"] for _, t in template_flow[2:]}) == 1
    assert re.fullmatch(rf"HSREC-{datetime.now().year}-\d{{6}}", body["ApplicationReferenceNumber"])
    assert all(t["COCReferenceNumbers"] == [COC_REF] for _, t in template_flow[2:])
    assert [s.path for s in sent[2:]] == ["/accela/coc/reconciliation-status"] * 4
    assert "{{" not in json.dumps(body)


def test_request_coc_uses_the_registered_member(monkeypatch):
    _, _, _, template_flow = run("coc submitted", monkeypatch)
    person, request_coc = template_flow[0][1], template_flow[1][1]
    emirates_id = person.find(".//EmiratesIDNumber")
    if emirates_id is None:       # the production decorator may have wrapped the file in an upload envelope
        emirates_id = next(e for e in person.iter() if e.tag.endswith("EmiratesIDNumber"))
    sent_id = next(e for e in request_coc.iter() if e.tag.endswith("EmiratesIDNumber"))
    assert sent_id.text == emirates_id.text


def expiry_date(person):
    return next(e for e in person.iter() if e.tag.endswith("ExpiryDate")).text


def test_person_register_uses_the_default_template(monkeypatch):
    _, _, _, template_flow = run("coc submitted", monkeypatch)
    assert expiry_date(template_flow[0][1]) == (datetime.now() + timedelta(days=350)).strftime("%d/%m/%Y")


def test_person_register_can_be_changed_by_precondition(monkeypatch):
    _, _, _, template_flow = run(
        "coc submitted", monkeypatch,
        preconditions="PersonRegister.Person.Member.Contract.ExpiryDate={{CUSTOM.sub_days_to_current_date(32)}}")
    assert expiry_date(template_flow[0][1]) == (datetime.now() - timedelta(days=32)).strftime("%d/%m/%Y")


def test_repeated_status_takes_an_occurrence_prefix(monkeypatch):
    _, _, body, template_flow = run(
        "coc approved (submitted > returned incomplete > resubmitted > returned incomplete > resubmitted)",
        monkeypatch, preconditions="CocResubmitted[2].ApplicationStatus=APPROVED;RequestCoc.Body.RequestCOC.Status=New")
    assert labels(template_flow)[-3:] == ["CocReturnedIncomplete[2]", "CocResubmitted[2]", "CocApproved"]
    assert template_flow[-2][1]["ApplicationStatus"] == "APPROVED"
    assert template_flow[4][1]["ApplicationStatus"] == "RESUBMITTED"


def test_test_data_overrides_the_status(monkeypatch):
    _, _, body, _ = run("coc approved (submitted)", monkeypatch, live_data="ApplicationStatus=FOO")
    assert body["ApplicationStatus"] == "FOO"


def test_unknown_precondition_prefix_is_rejected(monkeypatch):
    with pytest.raises(Exception, match="Unconsumed precondition"):
        run("coc approved (submitted)", monkeypatch, preconditions="CocRejected.ApplicationStatus=X")


def test_paid_reads_the_payable_penalty(monkeypatch):
    def reply(sender):
        return response(200, coc_success(1234.5))

    _, sent, body, template_flow = run("coc paid (submitted > approved)", monkeypatch, rest_reply=reply)
    assert labels(template_flow)[-2:] == ["CocDetailsEnquiry", "CocPaid"]
    assert sent[-2].path == "/accela/coc/details-enquiry" and sent[-1].path == "/accela/coc/actions"
    coc = body["COCs"][0]
    assert coc["Actions"] == ["PAID"] and coc["Payment"]["PaidAmount"] == 1234.5
    assert coc["ApplicationReferenceNumber"] == template_flow[2][1]["ApplicationReferenceNumber"]
    assert re.fullmatch(r"RCPT-\d{8}", coc["Payment"]["PaymentReceiptNumber"])
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+04:00", coc["Payment"]["PaymentDate"])


def test_paid_amount_can_be_overridden(monkeypatch):
    _, _, body, _ = run("coc paid (submitted > approved)", monkeypatch,
                        live_data="COCs[1].Payment.PaidAmount={json:1.0}")
    assert body["COCs"][0]["Payment"]["PaidAmount"] == 1.0


def test_paid_in_brackets_also_pays_the_payable_penalty(monkeypatch):
    _, _, _, template_flow = run("coc details enquiry (submitted > approved > paid)", monkeypatch,
                                 rest_reply=lambda sender: response(200, coc_success(99.5)))
    assert labels(template_flow) == ["PersonRegister", "RequestCoc", "CocSubmitted", "CocApproved",
                                     "CocDetailsEnquiry", "CocPaid", "CocDetailsEnquiry[2]"]
    assert template_flow[5][1]["COCs"][0]["Payment"]["PaidAmount"] == 99.5


def test_an_enquiry_already_in_brackets_is_not_repeated(monkeypatch):
    _, _, _, template_flow = run("coc paid (submitted > approved > details enquiry)", monkeypatch)
    assert labels(template_flow) == ["PersonRegister", "RequestCoc", "CocSubmitted", "CocApproved",
                                     "CocDetailsEnquiry", "CocPaid"]


def test_manual_actions_use_the_case_reference(monkeypatch):
    _, _, body, template_flow = run("coc unfreeze unblock (freeze block)", monkeypatch)
    freeze_block = template_flow[2][1]["COCs"][0]
    assert freeze_block["Actions"] == ["FREEZE", "BLOCK"]
    assert body["COCs"][0]["Actions"] == ["UNFREEZE", "UNBLOCK"]
    assert re.fullmatch(r"DOHCASE-\d{6}", body["COCs"][0]["ApplicationReferenceNumber"])
    assert freeze_block["ApplicationReferenceNumber"] == body["COCs"][0]["ApplicationReferenceNumber"]


def test_penalty_adjustment_and_enquiries(monkeypatch):
    _, sent, body, _ = run("coc penalty adjustment", monkeypatch)
    assert sent[-1].path == "/accela/coc/penalty-adjustment"
    assert body == {"COCs": [{"COCReferenceNumber": COC_REF, "AdjustmentType": "CANCELLATION",
                              "AdjustedPenaltyAmount": 0.0}]}
    _, _, body, template_flow = run("coc details enquiry by emirates id", monkeypatch)
    assert body["References"][0]["ReferenceType"] == "EMIRATES_ID"
    assert re.fullmatch(r"784-\d{4}-\d{7}-\d", body["References"][0]["ReferenceValue"])


def test_failed_step_stops_the_chain(monkeypatch):
    def reply(sender):
        if sender.path.endswith("reconciliation-status") and sender.template["ApplicationStatus"] == "SUBMITTED":
            return response(422, {"ResultCode": -10, "ResultDescription": "failed",
                                  "COCResults": [{"COCReferenceNumber": COC_REF, "COCResultCode": -104,
                                                  "COCResultDescription": "already under application"}]})
        return response(200, coc_success())

    with pytest.raises(AssertionError, match="Prerequisite REST request failed"):
        run("coc approved (submitted)", monkeypatch, rest_reply=reply)


def test_request_coc_result_code_is_read(monkeypatch):
    """RequestCOC answers with MemberDetails/ResultCode: 0 passes the step, anything else stops the chain."""
    from utils.error_validator import ErrorValidator
    assert ErrorValidator().extract_response_code(REQUEST_COC_OK) == "0"
    assert ErrorValidator().extract_response_code(UPLOAD_OK) == "0"

    def send_request(self, system, sender):
        if isinstance(sender, SendRequestCoc):
            return {"status_code": 200, "content": REQUEST_COC_OK.replace("<ResultCode>0<", "<ResultCode>-2<")}
        return {"status_code": 200, "content": UPLOAD_OK}

    monkeypatch.setenv(EnvVar.SOAP_EXECUTION_SEQUENCE, "full_scenario")
    monkeypatch.setattr(SendRequestContext, "send_request", send_request)
    with pytest.raises(pytest.fail.Exception, match="Response code '-2'"):
        do_requests("coc details enquiry", None).do_request(Systems.NEW_SYSTEM, live_data=None)


def test_request_under_test_is_asserted_with_the_coc_profile(monkeypatch):
    mapper, _, _, _ = run("coc approved (submitted)", monkeypatch)
    failure = response(422, {"ResultCode": -10, "COCResults": [{"COCResultCode": -106,
                                                                "COCResultDescription": "refused"}]})
    with pytest.raises(AssertionError):
        mapper.create_asserter(failure).assert_no_errors()


def test_request_coc_alone(monkeypatch):
    _, sent, _, template_flow = run("request coc", monkeypatch)
    assert labels(template_flow) == ["PersonRegister", "RequestCoc"]
    assert isinstance(sent[-1], SendRequestCoc)


def test_single_api_mode_sends_only_request_under_test(monkeypatch):
    _, sent, body, _ = run("coc approved (submitted)", monkeypatch, sequence="single_api",
                           live_data="COCReferenceNumbers[1]=1111111")
    assert len(sent) == 1 and isinstance(sent[0], SendCocRequest)
    assert body["COCReferenceNumbers"] == ["1111111"] and body["ApplicationStatus"] == "APPROVED"


REFUSED = {"ResultCode": -10, "ResultDescription": "One or more COCs failed validation. No change was applied.",
           "COCResults": [{"COCReferenceNumber": COC_REF, "COCResultCode": -117,
                           "COCResultDescription": "COC 7654321 cannot be paid until reconciliation application "
                                                   "HSREC-1 is approved."}]}


def test_help_tab_assertions_on_a_coc_failure():
    from utils.common_variables import tc_error_text, tc_objective, tc_occurrences, tc_rule_id
    from utils.request_mapper.request_mapper import asserter_for

    def case(rule_id='', objective='Fail'):
        return {tc_rule_id: rule_id, tc_error_text: '', tc_objective: objective, tc_occurrences: ''}

    refused = response(422, REFUSED)
    asserter_for(SendCocRequest, refused).assert_error_exists(case("-117"), False, None)
    asserter_for(SendCocRequest, refused).custom_assert(
        case(objective="HttpStatus - 422\nJson - ResultCode = -10\nReasonCode - -117"), None)
    with pytest.raises(BaseException):
        asserter_for(SendCocRequest, refused).custom_assert(case(objective="ReasonCode - -106"), None)


# --- steps that may fail, paid twice, recorded responses ----------------------------------------------------------
def coc_failure(code=-101):
    return {"ResultCode": -10, "ResultDescription": "One or more COCs failed validation. No change was applied.",
            "COCResults": [{"COCReferenceNumber": "9999999", "COCResultCode": code,
                            "COCResultDescription": "No Data found"}]}


def test_a_step_marked_with_bang_may_fail(monkeypatch):
    def reply(sender):
        if sender.path.endswith("reconciliation-status"):
            return response(422, coc_failure())
        return response(200, coc_success())

    mapper, sent, body, _ = run("coc details enquiry (submitted!)", monkeypatch, rest_reply=reply,
                                preconditions="CocSubmitted.<COCReferenceNumbers[1]>=2;"
                                              "CocSubmitted.COCReferenceNumbers[2]=9999999")
    template_flow = mapper.template_flow
    assert labels(template_flow) == ["PersonRegister", "RequestCoc", "CocSubmitted", "CocSubmittedResponse",
                                     "CocDetailsEnquiry"]
    assert template_flow[2][1]["COCReferenceNumbers"] == [COC_REF, "9999999"]
    assert template_flow[3][1]["COCResults"][0]["COCResultCode"] == -101
    assert sent[-1].path == "/accela/coc/details-enquiry"


def test_bang_is_only_for_that_step(monkeypatch):
    with pytest.raises(AssertionError, match="Prerequisite REST request failed"):
        run("coc details enquiry (submitted! > approved)", monkeypatch,
            rest_reply=lambda sender: response(422, coc_failure()))


def test_second_paid_step_gets_no_enquiry_and_pays_the_same_amount(monkeypatch):
    _, _, body, template_flow = run("coc paid (submitted > approved > paid)", monkeypatch,
                                    rest_reply=lambda sender: response(200, coc_success(77.25)))
    assert labels(template_flow) == [
        "PersonRegister", "RequestCoc", "CocSubmitted", "CocApproved", "CocDetailsEnquiry", "CocPaid",
        "CocPaid[2]"]
    assert body["COCs"][0]["Payment"]["PaidAmount"] == 77.25


def test_rest_step_responses_are_recorded_for_objective_lines(monkeypatch):
    mapper, _, _, _ = run("coc penalty adjustment (details enquiry)", monkeypatch,
                          rest_reply=lambda sender: response(200, coc_success(42.0)))
    flow = dict(mapper.template_flow)
    assert "RequestCocResponse" not in flow                   # SOAP steps: templates only
    assert flow["CocDetailsEnquiryResponse"]["COCResults"][0]["PayablePenalty"] == 42.0


# --- Test Data options: Rest.Variant / Rest.RawBody ---------------------------------------------------------------
def test_variant_applies_to_the_request_under_test_only(monkeypatch):
    _, sent, body, _ = run("coc approved (submitted)", monkeypatch, live_data="Rest.Variant=read_only")
    assert sent[-1].rest_service.variant_name == "read_only"
    assert sent[-1].rest_service.auth.settings["scope"] == "coc.reconciliation.read"
    assert sent[-2].rest_service.variant_name is None
    assert body["ApplicationStatus"] == "APPROVED"


def test_variant_in_single_api_mode(monkeypatch):
    _, sent, _, _ = run("coc details enquiry", monkeypatch, sequence="single_api",
                        live_data=f"References[1].ReferenceValue={COC_REF};rest.variant = No_Token")
    assert len(sent) == 1 and sent[0].rest_service.auth.type == "none"


def test_raw_body_replaces_the_template(monkeypatch):
    from utils.rest.rest_client import RawBody
    _, sent, body, template_flow = run("coc submitted", monkeypatch, live_data='Rest.RawBody={"ApplicationType": ')
    assert isinstance(body, RawBody) and body == '{"ApplicationType":'
    assert sent[-1].template == body and template_flow[-1] == ("CocSubmitted", body)


def test_unknown_rest_option_and_variant(monkeypatch):
    with pytest.raises(Exception, match="Unknown Test Data option 'Rest.Scope'"):
        run("coc submitted", monkeypatch, live_data="Rest.Scope=x")
    with pytest.raises(Exception, match="no variant 'ghost'"):
        run("coc submitted", monkeypatch, live_data="Rest.Variant=ghost")


def test_emirates_id_without_dashes(monkeypatch):
    _, _, body, _ = run("coc details enquiry by emirates id", monkeypatch,
                        live_data="References[1].ReferenceValue={{CUSTOM.remove_text(VAR.emirates_id, -)}}")
    value = body["References"][0]["ReferenceValue"]
    assert re.fullmatch(r"784\d{12}", value), value


def test_rest_options_are_refused_for_the_soap_request_coc(monkeypatch):
    for option in ("Rest.Variant=read_only", "Rest.RawBody=abc"):
        with pytest.raises(Exception, match="apply to REST requests only, not to request coc"):
            run("request coc", monkeypatch, live_data=option)


def test_single_api_accepts_entries_for_steps_of_the_chain(monkeypatch):
    _, sent, _, _ = run("coc approved (submitted)", monkeypatch, sequence="single_api",
                        preconditions="PersonRegister.Header.SenderID=S1;CocSubmitted.ApplicationType=X",
                        live_data="COCReferenceNumbers[1]=1111111")
    assert len(sent) == 1
    with pytest.raises(Exception, match="Unconsumed precondition entries"):
        run("coc approved (submitted)", monkeypatch, sequence="single_api", preconditions="CocRejected.x=1")


# --- Test Data option: Chain.Skip -----------------------------------------------------------------------------------
def all_labels(mapper):
    return [label for label, _ in mapper.template_flow]


def test_skip_the_automatic_enquiry(monkeypatch):
    _, sent, body, template_flow = run("coc paid (submitted > approved)", monkeypatch,
                                       live_data="Chain.Skip=CocDetailsEnquiry")
    assert labels(template_flow) == ["PersonRegister", "RequestCoc", "CocSubmitted", "CocApproved", "CocPaid"]
    assert "/accela/coc/details-enquiry" not in [s.path for s in sent[2:]]
    assert body["COCs"][0]["Payment"]["PaidAmount"] == 0.0         # the template's amount: no enquiry read one


def test_skipped_steps_keep_the_numbering_of_the_others(monkeypatch):
    mapper, _, _, template_flow = run(
        "coc approved (details enquiry > submitted > details enquiry)", monkeypatch,
        preconditions="CocDetailsEnquiry[2].References[1].ReferenceType=COC",
        live_data="chain.skip = cocdetailsenquiry[1]")
    assert labels(template_flow) == ["PersonRegister", "RequestCoc", "CocSubmitted", "CocDetailsEnquiry[2]",
                                     "CocApproved"]
    assert "CocDetailsEnquiryResponse[2]" in all_labels(mapper)
    assert "CocDetailsEnquiryResponse" not in all_labels(mapper)


def test_skip_several_steps_and_the_request_under_test_keeps_its_label(monkeypatch):
    _, _, _, template_flow = run("coc paid (submitted > paid > resubmitted)", monkeypatch,
                                 live_data="Chain.Skip=CocSubmitted, CocPaid")
    assert labels(template_flow) == ["PersonRegister", "RequestCoc", "CocDetailsEnquiry", "CocResubmitted",
                                     "CocPaid[2]"]


def test_skip_is_refused_for_a_label_that_is_no_step(monkeypatch):
    with pytest.raises(Exception, match=r"'CocDetailsEnquiry\[2\]' is no step of this chain. Its steps: "
                                        r"PersonRegister, RequestCoc, CocSubmitted, CocApproved, CocDetailsEnquiry$"):
        run("coc paid (submitted > approved)", monkeypatch, live_data="Chain.Skip=CocDetailsEnquiry[2]")


def test_skip_is_refused_for_the_request_under_test(monkeypatch):
    with pytest.raises(Exception, match="'CocApproved' is the request under test"):
        run("coc approved (submitted)", monkeypatch, live_data="Chain.Skip=CocApproved")
    with pytest.raises(Exception, match=r"'CocPaid\[2\]' is the request under test"):
        run("coc paid (submitted > paid)", monkeypatch, live_data="Chain.Skip=CocPaid[2]")


def test_skip_is_refused_when_the_precondition_gives_the_step_entries(monkeypatch):
    with pytest.raises(Exception, match="Chain.Skip skips CocSubmitted, but the Precondition gives it entries: "
                                        "ApplicationType=X"):
        run("coc approved (submitted)", monkeypatch, preconditions="CocSubmitted.ApplicationType=X",
            live_data="Chain.Skip=CocSubmitted")


def test_skip_needs_a_label_and_other_chain_options_are_unknown(monkeypatch):
    with pytest.raises(Exception, match="Chain.Skip names no step"):
        run("coc approved (submitted)", monkeypatch, live_data="Chain.Skip= , ")
    with pytest.raises(Exception, match="Unknown Test Data option 'Chain.Only'. Known: Chain.Skip"):
        run("coc approved (submitted)", monkeypatch, live_data="Chain.Only=CocSubmitted")


def test_skip_in_single_api_is_checked_but_sends_only_the_request(monkeypatch):
    _, sent, _, _ = run("coc approved (submitted)", monkeypatch, sequence="single_api",
                        live_data="COCReferenceNumbers[1]=1111111;Chain.Skip=CocSubmitted")
    assert len(sent) == 1
    with pytest.raises(Exception, match="is no step of this chain"):
        run("coc approved (submitted)", monkeypatch, sequence="single_api",
            live_data="COCReferenceNumbers[1]=1111111;Chain.Skip=CocRejected")
