import allure
import pytest

from tests.rest_fixtures import make_registry, response
from utils.asserter.abstract_asserter_context import AbstractAsserterContext
from utils.asserter.asserter import XMLAsserterContext
from utils.asserter.error_text_processor import ErrorTextProcessor
from utils.asserter.json_asserter import JsonAsserterContext
from utils.asserter.report_row_type import ReportRowType
from utils.common_variables import tc_error_text, tc_objective, tc_occurrences, tc_rule_id
from utils.request_mapper.request_mapper import MdmUserAdd, PersonRegister

Failed = pytest.fail.Exception

OK = response(200, {"results": [{"id": 1, "status": "SUCCESS", "reasonCode": None, "message": None}]})
LAST_SENDER = response(200, {"results": [
    {"status": "SUCCESS", "reasonCode": None, "message": None},
    {"status": "FAILED", "reasonCode": "LAST_SENDER", "message": "Cannot remove the last sender"},
    {"status": "FAILED", "reasonCode": "LAST_SENDER", "message": "Cannot remove the last sender"},
]})
BULK_422 = response(422, {"status": "1", "errors": [{"message": "passwordHash is required"}]})
SERVER_500 = response(500, text="Internal Server Error")


@pytest.fixture
def profiles(tmp_path):
    service, = make_registry(tmp_path).services()
    return dict(service.response_profiles)


@pytest.fixture
def tags(monkeypatch):
    tagged = []
    monkeypatch.setattr(allure.dynamic, "tag", lambda t: tagged.append(t))
    monkeypatch.setattr(allure.dynamic, "label", lambda *a, **k: None)
    return tagged


def case(rule_id='', error_text='', objective='Fail', occurrences=''):
    return {tc_rule_id: rule_id, tc_error_text: error_text, tc_objective: objective, tc_occurrences: occurrences}


def asserter(profiles, resp, profile="items", system_index=1):
    return JsonAsserterContext(resp, profiles[profile], system_index=system_index)


# --- interface / wiring -------------------------------------------------------------------------------------------
def test_both_asserters_implement_the_interface(profiles):
    assert isinstance(XMLAsserterContext({}), AbstractAsserterContext)
    assert isinstance(asserter(profiles, OK), AbstractAsserterContext)


def test_soap_mappers_default_to_xml_asserter():
    created = PersonRegister(None).create_asserter({"content": ""}, 2)
    assert isinstance(created, XMLAsserterContext) and created.system_index == 2


def test_rest_mappers_create_json_asserter():
    created = MdmUserAdd(None).create_asserter(OK, 2)
    assert isinstance(created, JsonAsserterContext) and created.system_index == 2
    assert created.profile.name == "mdm_credentials"


def test_assert_no_errors(profiles):
    asserter(profiles, OK).assert_no_errors()
    asserter(profiles, [OK, OK]).assert_no_errors()
    with pytest.raises(AssertionError, match="Cannot remove the last sender"):
        asserter(profiles, LAST_SENDER).assert_no_errors()


# --- Pass ---------------------------------------------------------------------------------------------------------
def test_pass(profiles):
    asserter(profiles, OK).assert_error_doesnt_exist(case(objective='Pass'), None)


@pytest.mark.parametrize("resp", [LAST_SENDER, SERVER_500, response(201, {"results": []}, text=None)])
def test_pass_fails_on_failure(profiles, tags, resp):
    if resp["status_code"] == 201:
        asserter(profiles, resp).assert_error_doesnt_exist(case(), None)     # no items, 2xx -> ok
        return
    with pytest.raises(Failed, match="Expected success"):
        asserter(profiles, resp).assert_error_doesnt_exist(case(), None)
    assert tags == ["System 1 Failure"]


# --- Fail ---------------------------------------------------------------------------------------------------------
def test_fail_matches_reason_code_and_text(profiles):
    found = asserter(profiles, LAST_SENDER).assert_error_exists(
        case("LAST_SENDER", "Cannot remove the last sender"), True, None)
    assert found == (True, 0)        # row_num = position among the failed items


def test_fail_wrong_reason_code(profiles, tags):
    with pytest.raises(Failed, match="reason code PASSWORD_REUSED"):
        asserter(profiles, LAST_SENDER).assert_error_exists(case("PASSWORD_REUSED"), True, None)
    assert tags == ["System 1 Failure"]


def test_fail_text_mismatch_is_tagged_as_error_text_failure(profiles, tags):
    with pytest.raises(Failed, match="error text"):
        asserter(profiles, LAST_SENDER).assert_error_exists(case("LAST_SENDER", "Something else"), True, None)
    assert tags == ["System 1 Error Text Failure"]


def test_fail_text_not_checked_when_assert_text_off(profiles):
    asserter(profiles, LAST_SENDER).assert_error_exists(case("LAST_SENDER", "Something else"), False, None)


def test_fail_but_request_succeeded(profiles):
    with pytest.raises(Failed, match="request succeeded"):
        asserter(profiles, OK).assert_error_exists(case("LAST_SENDER"), False, None)


@pytest.mark.parametrize("occurrences,ok", [("2", True), (2.0, True), ("1", False)])
def test_fail_occurrences(profiles, occurrences, ok):
    check = lambda: asserter(profiles, LAST_SENDER).assert_error_exists(  # noqa: E731
        case("LAST_SENDER", occurrences=occurrences), False, None)
    if ok:
        check()
    else:
        with pytest.raises(Failed, match="occur 1 time"):
            check()


@pytest.mark.parametrize("expected_type", [ReportRowType.WARNING, ReportRowType.NOTIFICATION])
def test_warning_and_notification_unsupported(profiles, expected_type):
    with pytest.raises(Failed, match="not supported by response profile 'items'"):
        asserter(profiles, LAST_SENDER).assert_error_exists(case("LAST_SENDER"), False, None,
                                                            expected_type=expected_type)


def test_fail_on_http_error_without_items_uses_root_message(profiles):
    asserter(profiles, SERVER_500).assert_error_exists(case(error_text="Internal Server Error"), True, None)
    with pytest.raises(Failed, match="reason code X"):
        asserter(profiles, SERVER_500).assert_error_exists(case("X"), False, None)


def test_profile_without_code_field_ignores_rule_id(profiles):
    asserter(profiles, BULK_422, "bulk").assert_error_exists(
        case("ANY_RULE", "passwordHash is required"), True, None)


def test_error_text_resolves_template_values(profiles):
    body = {"licenses": [{"n": "A"}, {"n": "the last sender"}]}
    asserter(profiles, LAST_SENDER).assert_error_exists(
        case("LAST_SENDER", "Cannot remove {{TEMPLATE.licenses[2].n}}"), True, body)


# --- custom_assert ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lines,resp", [
    ("HttpStatus - 422\nError - passwordHash is required", BULK_422),
    ("Response - status=1;errors[1].message=passwordHash is required", BULK_422),
    ("No errors\nResponse - results[1].id=1;results[1].reasonCode=null", OK),
    ("Response - results[1].reasonCode=<null>", OK),
    ("ReasonCode - LAST_SENDER\nHttp Status - 200", LAST_SENDER),
])
def test_custom_assert_passes(profiles, lines, resp):
    profile = "bulk" if resp is BULK_422 else "items"
    asserter(profiles, resp, profile).custom_assert(case(objective=lines), None)


@pytest.mark.parametrize("lines,match", [
    ("HttpStatus - 200", "HTTP status is incorrect"),
    ("Error - other", "doesn't match"),
    ("Response - status=0", "status"),
    ("Response - missing=1", "missing"),
    ("Response - status=<empty>", "status"),
    ("Response - status=<null>", "status"),
    ("No errors", "Expected success"),
    ("ReasonCode - X", "reason code 'X'"),
    ("Something", "Unexpected assertion"),
    ("HttpStatus", "format"),
])
def test_custom_assert_failures(profiles, lines, match):
    with pytest.raises(Failed, match=match):
        asserter(profiles, BULK_422, "bulk").custom_assert(case(objective=lines), None)


def test_custom_assert_profile_free_lines(profiles):
    lines = "\n".join([
        "HttpStatus - 2xx",
        "Json - results[*].status = FAILED",
        "Json - results[?status=FAILED].reasonCode all = LAST_SENDER",
        "Json - results[?reasonCode=LAST_SENDER] count = 2",
        "Json - results[2].message = Cannot remove the last sender",
        "Body - contains LAST_SENDER",
        "ReasonCode - LAST_SENDER",
    ])
    asserter(profiles, LAST_SENDER).custom_assert(case(objective=lines), None)


def test_custom_assert_reports_every_failed_line_and_tags_once(profiles, tags):
    lines = "HttpStatus - 201\nJson - results[1].status = SUCCESS\nReasonCode - NOPE\nJson - results count = 2"
    with pytest.raises(Failed) as error:
        asserter(profiles, LAST_SENDER).custom_assert(case(objective=lines), None)
    message = error.value.msg
    assert message.startswith("3 of 4 assertion line(s) failed in system 1")
    assert "[HttpStatus - 201]" in message and "HTTP status is incorrect" in message
    assert "[ReasonCode - NOPE]" in message and "[Json - results count = 2]" in message
    assert "count is 3" in message
    assert "[Json - results[1].status = SUCCESS]" not in message
    assert tags == ["System 1 Failure"]


def test_custom_assert_format_error_fails_before_running(profiles, monkeypatch):
    ran = []
    monkeypatch.setattr(allure, "step", lambda title: ran.append(title) or _NullStep())
    with pytest.raises(Failed, match="Invalid assertion 'Json - status equals 1'"):
        asserter(profiles, BULK_422, "bulk").custom_assert(case(objective="HttpStatus - 200\nJson - status equals 1"),
                                                            None)
    assert ran == []


def test_custom_assert_json_values_resolve_template(profiles):
    lines = "Json - results[?reasonCode={{TEMPLATE.code}}] count = 2"
    asserter(profiles, LAST_SENDER).custom_assert(case(objective=lines), {"code": "LAST_SENDER"})


class _NullStep:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# --- dual systems -------------------------------------------------------------------------------------------------
def test_dual_dispatch_checks_each_system(profiles, tags):
    asserter(profiles, [OK, OK]).assert_error_doesnt_exist(case(), None)
    with pytest.raises(Failed):
        asserter(profiles, [OK, LAST_SENDER]).assert_error_doesnt_exist(case(), None)
    assert tags == ["System 2 Failure"]


def test_skip_env1_uses_given_system_index(profiles, tags):
    with pytest.raises(Failed):
        asserter(profiles, LAST_SENDER, system_index=2).assert_error_doesnt_exist(case(), None)
    assert tags == ["System 2 Failure"]


# --- ErrorTextProcessor on JSON templates -------------------------------------------------------------------------
def test_error_text_processor_reads_json_templates():
    flow = [("DemoCreate", {"username": "HCP.T.1", "licenses": [{"n": "A"}, {"n": 5}]}), ("PersonRegister", None)]
    text = "{{PRE_TEMPLATE.DemoCreate.username}} / {{PRE_TEMPLATE.DemoCreate.licenses[2].n}} / {{TEMPLATE.x}}"
    assert ErrorTextProcessor(text, {"x": None}, flow).process_error_text() == "HCP.T.1 / 5 / "
    with pytest.raises(Exception, match="Cannot find the element"):
        ErrorTextProcessor("{{TEMPLATE.nope}}", {"x": 1}).process_error_text()


# --- {{RESPONSE.path}} and the COC helper functions -------------------------------------------------------------------
COC_APPROVED = response(200, {"ResultCode": 0, "COCResults": [
    {"FullPenalty": 2400.0, "PayablePenalty": 1800.0, "ReconciliationDiscountRate": 25.0}]})


def test_response_placeholder_in_objective_lines(profiles):
    lines = ("Json - COCResults[1].PayablePenalty = {{CUSTOM.apply_discount(RESPONSE.COCResults[1].FullPenalty, "
             "RESPONSE.COCResults[1].ReconciliationDiscountRate)}}\n"
             "Json - COCResults[1].FullPenalty > {{RESPONSE.COCResults[1].PayablePenalty}}")
    asserter(profiles, COC_APPROVED).custom_assert(case(objective=lines), None)


def test_response_placeholder_mismatch_fails(profiles, tags):
    with pytest.raises(Failed, match="PayablePenalty"):
        asserter(profiles, COC_APPROVED).custom_assert(
            case(objective="Json - COCResults[1].PayablePenalty = {{RESPONSE.COCResults[1].FullPenalty}}"), None)


def test_previous_step_response_through_pre_template(profiles):
    flow = [("CocDetailsEnquiryResponse", {"COCResults": [{"FullPenalty": 2400.0}]})]
    asserter(profiles, COC_APPROVED).custom_assert(case(objective=(
        "Json - COCResults[1].FullPenalty = {{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].FullPenalty}}")),
        None, template_flow=flow)


def test_sub_amount_of_previous_step_response(profiles):
    """TC_COC_gap_079: the adjusted amount is the enquiry's PayablePenalty less 0.01."""
    flow = [("CocDetailsEnquiryResponse", {"COCResults": [{"PayablePenalty": 2400.0}]})]
    adjusted = response(200, {"ResultCode": 0, "COCResults": [{"AdjustedPenalty": 2399.99}]})
    asserter(profiles, adjusted).custom_assert(case(objective=(
        "Json - COCResults[1].AdjustedPenalty = {{CUSTOM.sub_amount("
        "PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].PayablePenalty, 0.01)}}")), None, template_flow=flow)


def test_response_placeholder_outside_rest_objectives():
    with pytest.raises(Exception, match="only in the Objective lines of a REST transaction"):
        ErrorTextProcessor("{{RESPONSE.a}}", None).process_error_text()
    with pytest.raises(Exception, match="the response is not JSON"):
        ErrorTextProcessor("{{RESPONSE.a}}", None, None, None).process_error_text()


def test_coc_helper_functions():
    from functions.custom_functions import apply_discount, remove_text, sub_amount
    assert sub_amount("2400.0", "0.01") == "2399.99"
    assert sub_amount(2025, " 0.01") == "2024.99"
    assert sub_amount("0.10", "0.01") == "0.09"
    assert sub_amount("100", "30", " 0.5") == "69.50"
    assert sub_amount("10.015", "0.005", "0.005") == "10.01"  # rounded once, at the end
    assert sub_amount("100") == "100.00"
    assert sub_amount("10", "0.0005", decimals="3") == "10.000"
    with pytest.raises(ValueError):
        sub_amount()
    assert apply_discount("2400.0", "25.00") == "1800.00"
    assert apply_discount(1000.01, 12.5) == "875.01"
    assert apply_discount(0, 25) == "0.00"
    assert remove_text("784-1990-1234567-1", "-") == "784199012345671"


def test_add_and_multiply_amount():
    from functions.custom_functions import add_amount, multiply_amount
    assert add_amount("2399.99", "0.01") == "2400.00"
    assert add_amount(10, " 5") == "15.00"
    assert add_amount("10.5", "-0.25") == "10.25"
    assert add_amount("100", "30", " 0.5") == "130.50"
    assert add_amount("10.001", "0.002", "0.002") == "10.01"  # rounded once, at the end
    assert add_amount("1", "0.0005", decimals="3") == "1.001"
    assert add_amount("1.5", "1", decimals=0) == "3"
    with pytest.raises(ValueError):
        add_amount()
    assert multiply_amount("120.50", "3") == "361.50"
    assert multiply_amount("99.99", "0.125") == "12.50"
    assert multiply_amount(0, 7) == "0.00"
    assert multiply_amount("100", "3", " 0.5") == "150.00"
    assert multiply_amount("10.005", "1", "1") == "10.01"  # rounded once, at the end
    assert multiply_amount("1.5", "0.3", decimals="3") == "0.450"
    with pytest.raises(ValueError):
        multiply_amount()


def test_divide_amount():
    from functions.custom_functions import divide_amount
    assert divide_amount("361.50", "3") == "120.50"
    assert divide_amount("100", "4", " 2") == "12.50"
    assert divide_amount("10", "3") == "3.33"
    assert divide_amount("2", "3") == "0.67"
    assert divide_amount("10", "3", decimals="3") == "3.333"
    assert divide_amount("0.125", "1", "1") == "0.13"  # rounded once, at the end
    with pytest.raises(ValueError):
        divide_amount("10", "0")
    with pytest.raises(ValueError):
        divide_amount()


def test_amount_decimals_from_a_template_call():
    from utils.variable_processor import VariableProcessor
    processor = VariableProcessor()
    assert processor.evaluate_custom_function("add_amount(1, 0.0005, 2)", None, None) == "3.00"
    assert processor.evaluate_custom_function("add_amount(1, 0.0005, decimals=3)", None, None) == "1.001"
    assert processor.evaluate_custom_function("multiply_amount(1.5,0.3,decimals = 3)", None, None) == "0.450"


def test_equals_in_a_text_argument_stays_text():
    from utils.variable_processor import VariableProcessor
    processor = VariableProcessor()
    assert processor.evaluate_custom_function("remove_text(a=b-c, -)", None, None) == "a=bc"


def test_multiply_amount_of_a_global(profiles, monkeypatch):
    """Json - COCResults[1].FullPenalty = {{CUSTOM.multiply_amount(GLOBAL.coc_fine,3)}}"""
    from utils.env_vars import EnvVar
    from utils.global_variables import GLOBALS_ENV, GlobalVariable, save_globals
    monkeypatch.delenv(GLOBALS_ENV, raising=False)
    monkeypatch.delenv(EnvVar.NEW_TARGET_ENVIRONMENT, raising=False)
    save_globals({"coc_fine": GlobalVariable("800", {})})
    objective = "Json - COCResults[1].FullPenalty = {{CUSTOM.multiply_amount(GLOBAL.coc_fine,3)}}"
    asserter(profiles, COC_APPROVED).custom_assert(case(objective=objective), None)   # 800 x 3 = 2400.00 vs 2400.0
    save_globals({"coc_fine": GlobalVariable("700", {})})
    with pytest.raises(pytest.fail.Exception, match="Expected: 'COCResults\\[1\\].FullPenalty' = 2100.00"):
        asserter(profiles, COC_APPROVED).custom_assert(case(objective=objective), None)



def test_calc_amount_works_out_a_formula():
    from functions.custom_functions import calc_amount
    assert calc_amount("200 - 100 * 10 /60") == "183.33"             # * and / before -
    assert calc_amount("(200 - 100) * 10 / 60") == "16.67"           # brackets first
    assert calc_amount("100 - 30 - 0.5") == "69.50"                  # left to right
    assert calc_amount("100 / 4 / 2") == "12.50"
    assert calc_amount("2400.0 - 0.01") == "2399.99"
    assert calc_amount("0.1 + 0.2") == "0.30"                        # exact decimals, not floats
    assert calc_amount("10.001 + 0.002 + 0.002") == "10.01"          # rounded once, at the end
    assert calc_amount("-5 + -(2 * 3)") == "-11.00"
    assert calc_amount(" 361.50 ") == "361.50"
    assert calc_amount(".5 * 3") == "1.50"
    assert calc_amount("10 / 3", decimals="3") == "3.333"
    assert calc_amount("1.5 + 1", decimals=0) == "3"


@pytest.mark.parametrize("formula, error", [
    ("2 +", "a number is missing at the end in '2 \\+'"),
    ("(1 + 2", "a bracket is not closed"),
    ("1 + 2)", "'\\)' is not expected here"),
    ("2 3", "an operator is missing"),
    ("1 + * 2", "a number is missing before '\\*'"),
    ("1 / (2 - 2)", "division by zero"),
    ("2 ^ 3", "'\\^' is not allowed in '2 \\^ 3'. Use numbers, \\+ - \\* / and brackets"),
    ("VAR.total * 2", "'V' is not allowed"),
    ("", "needs a formula"),
])
def test_calc_amount_says_what_is_wrong(formula, error):
    from functions.custom_functions import calc_amount
    with pytest.raises(ValueError, match=error):
        calc_amount(formula)


def test_calc_amount_takes_no_second_formula():
    from functions.custom_functions import calc_amount
    with pytest.raises(TypeError):                   # 2,400 + 1 would split into two arguments
        calc_amount("2", "400 + 1")


def test_calc_amount_from_a_template_call():
    from utils.variable_processor import VariableProcessor
    processor = VariableProcessor()
    assert processor.evaluate_custom_function("calc_amount(200 - 100 * 10 /60)", None, None) == "183.33"
    assert processor.evaluate_custom_function("calc_amount((200-100)*10/60)", None, None) == "16.67"
    assert processor.evaluate_custom_function("calc_amount(10 / 3, decimals = 3)", None, None) == "3.333"
    variables = [{"tag_name": "x", "tag_location": None, "tag_functions": [], "tag_values": ["-5"],
                  "tag_variables": ["refund"]},
                 {"tag_name": "y", "tag_location": None, "tag_functions": [], "tag_values": ["2400.0"],
                  "tag_variables": ["payable_penalty"]}]
    assert processor.evaluate_custom_function("calc_amount(VAR.payable_penalty * 3 - VAR.refund)", None, None,
                                              variables) == "7205.00"
    processor.extracted_variables = {"count": "4"}
    assert processor.evaluate_custom_function("calc_amount(VAR.payable_penalty / EXTRACT.count)", None, None,
                                              variables) == "600.00"
    assert processor.evaluate_custom_function("calc_amount(VAR.nothing + 1)", None, None, variables) == \
        "{ERROR: Undefined variable 'nothing' passed to calc_amount}"
    # other functions still read a VAR.x argument only when it is the whole argument
    assert processor.evaluate_custom_function("remove_text(VAR.payable_penalty, .0)", None, None, variables) == "2400"


def test_calc_amount_of_a_global_and_an_earlier_response(profiles, monkeypatch):
    """Json - COCResults[1].FullPenalty = {{CUSTOM.calc_amount(GLOBAL.coc_fine * 3)}}"""
    from utils.env_vars import EnvVar
    from utils.global_variables import GLOBALS_ENV, GlobalVariable, save_globals
    monkeypatch.delenv(GLOBALS_ENV, raising=False)
    monkeypatch.delenv(EnvVar.NEW_TARGET_ENVIRONMENT, raising=False)
    save_globals({"coc_fine": GlobalVariable("800", {})})
    for formula in ("GLOBAL.coc_fine * 3", "(GLOBAL.coc_fine + 400) * 2", "GLOBAL.coc_fine * 6 / 2"):
        objective = f"Json - COCResults[1].FullPenalty = {{{{CUSTOM.calc_amount({formula})}}}}"
        asserter(profiles, COC_APPROVED).custom_assert(case(objective=objective), None)   # 2400.00 vs 2400.0
    flow = [("CocDetailsEnquiryResponse", {"COCResults": [{"PayablePenalty": 1200}]})]
    objective = ("Json - COCResults[1].FullPenalty = {{CUSTOM.calc_amount("
                 "PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].PayablePenalty * 2)}}")
    asserter(profiles, COC_APPROVED).custom_assert(case(objective=objective), None, template_flow=flow)
    objective = ("Json - COCResults[1].PayablePenalty = {{CUSTOM.calc_amount("
                 "RESPONSE.COCResults[1].FullPenalty * (100 - RESPONSE.COCResults[1].ReconciliationDiscountRate) / 100)}}")
    asserter(profiles, COC_APPROVED).custom_assert(case(objective=objective), None)        # 2400 x 75 / 100 = 1800
    with pytest.raises(pytest.fail.Exception, match="1799.00"):
        asserter(profiles, COC_APPROVED).custom_assert(case(objective=objective.replace("/ 100)", "/ 100 - 1)")), None)
