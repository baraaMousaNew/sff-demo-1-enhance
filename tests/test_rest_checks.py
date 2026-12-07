import pytest

from tests.rest_fixtures import response
from utils.asserter.rest_checks import LineFormatError, ResponseView, parse_line
from utils.asserter.rest_checks.operators import OperationFormatError, parse_operation
from utils.rest.response import json_path
from utils.rest.response.json_path import JsonPathError

BODY = {
    "status": "0",
    "received": 2,
    "ratio": 1.0,
    "ok": True,
    "note": None,
    "tags": ["a", "b"],
    "meta": {},
    "results": [
        {"username": "HCP.AUTO-1", "status": "SUCCESS", "reasonCode": None, "licenses": ["T1", "T2"]},
        {"username": "HCP.AUTO-2", "status": "FAILED", "reasonCode": "LAST_SENDER", "message": "a=b; c - d"},
    ],
}


def view(body=BODY, status=200, headers=None, time_ms=120.0, text=None):
    resp = response(status, body, text=text)
    resp["response_headers"] = headers if headers is not None else {"Content-Type": "application/json; charset=utf-8",
                                                                    "X-Request-Id": "abc"}
    resp["response_time"] = time_ms
    return ResponseView.from_response(resp)


def check(line, v=None, resolve=None):
    return parse_line(line, resolve).evaluate(v or view())


# --- json_path.select ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path,expected", [
    ("status", [("status", "0")]),
    ("$", [("$", BODY)]),
    ("$.received", [("received", 2)]),
    ("results[2].reasonCode", [("results[2].reasonCode", "LAST_SENDER")]),
    ("results[*].status", [("results[1].status", "SUCCESS"), ("results[2].status", "FAILED")]),
    ("results[?username=HCP.AUTO-2].status", [("results[2].status", "FAILED")]),
    ("results[?reasonCode=null].username", [("results[1].username", "HCP.AUTO-1")]),
    ("results[*].licenses[2]", [("results[1].licenses[2]", "T2")]),
    ("results[*].message", [("results[2].message", "a=b; c - d")]),
    ("results[3].status", []),
    ("results[?username=nobody]", []),
    ("missing.deeper", []),
])
def test_select(path, expected):
    assert json_path.select(BODY, path) == expected


def test_select_root_list():
    assert json_path.select([{"u": 1}, {"u": 2}], "[*].u") == [("[1].u", 1), ("[2].u", 2)]


def test_select_is_strict_on_lists():
    with pytest.raises(JsonPathError, match=r"'results' is a list; use results\[n\]"):
        json_path.select(BODY, "results.status")


@pytest.mark.parametrize("path", ["results[0].status", "results[x]", "a..b", "results[?=1]"])
def test_select_invalid(path):
    with pytest.raises(JsonPathError):
        json_path.select(BODY, path)


def test_has_selector():
    assert json_path.has_selector("a[*].b") and json_path.has_selector("a[?b=1]")
    assert not json_path.has_selector("a[1].b")


# --- operation parsing ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,operator,value,count_op,require_all", [
    ("= SUCCESS", "=", "SUCCESS", None, False),
    ("=1", "=", "1", None, False),
    ('= ""', "=", '""', None, False),
    ("=", "=", "", None, False),
    ("all = SUCCESS", "=", "SUCCESS", None, True),
    ("!= x", "!=", "x", None, False),
    (">= 2", ">=", "2", None, False),
    ("contains a=b; c - d", "contains", "a=b; c - d", None, False),
    ("!contains x", "!contains", "x", None, False),
    ("in A, B", "in", "A, B", None, False),
    ("exists", "exists", "", None, False),
    ("!EXISTS", "!exists", "", None, False),
    ("count >= 2", "count", "2", ">=", False),
    ("type array", "type", "array", None, False),
])
def test_parse_operation(text, operator, value, count_op, require_all):
    op = parse_operation(text)
    assert (op.operator, op.value, op.count_operator, op.require_all) == (operator, value, count_op, require_all)


@pytest.mark.parametrize("text", ["", "equals x", "exists now", "contains", "count", "count >= two", "inside x"])
def test_parse_operation_errors(text):
    with pytest.raises(OperationFormatError):
        parse_operation(text)


# --- Json lines ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("line", [
    "Json - status = 0",
    "Json - status=0",
    'Json - status = "0"',
    "Json - received = 2",
    "Json - received = 2.0",
    "Json - ratio = 1",
    "Json - ok = true",
    "Json - note = null",
    "Json - note empty",
    "Json - meta empty",
    "Json - tags !empty",
    "Json - received > 1",
    "Json - received <= 2",
    "Json - received in 1, 2, 3",
    "Json - tags contains b",
    "Json - tags !contains c",
    "Json - results[2].message contains a=b; c - d",
    "Json - results[2].message = a=b; c - d",
    "Json - results[1].username matches HCP\\.AUTO-\\d+",
    "Json - results[*].username all matches HCP\\.AUTO-\\d+",
    "Json - results[*].status = FAILED",
    "Json - results[*].reasonCode = LAST_SENDER",
    "Json - results[?username=HCP.AUTO-2].reasonCode = LAST_SENDER",
    "Json - results[1].message !exists",
    "Json - results[*].message exists",
    "Json - results[?username=nobody] !exists",
    "Json - results count = 2",
    "Json - results[*] count >= 2",
    "Json - results[?status=FAILED] count = 1",
    "Json - tags[1] count = 1",
    "Json - $ type object",
    "Json - received type integer",
    "Json - ratio type number",
    "Json - results type array",
    "Json - ok type boolean",
    "Json - note type null",
])
def test_json_passes(line):
    result = check(line)
    assert result.passed, result.failure_message


# --- <empty> / <null> keywords (same tokens as Test Data) -------------------------------------------------------------
KEYWORD_BODY = {"blank": "", "note": None, "name": "x", "nullText": "null",
                "results": [{"username": ""}, {"username": "u2"}]}


@pytest.mark.parametrize("line,passed", [
    ("Json - blank = <empty>", True),
    ("Json - blank = {EMPTY}", True),
    ("Json - blank = (Empty)", True),
    ("Json - blank = [empty]", True),
    ("Json - blank=<empty>", True),
    ("Json - results[1].username = {EMPTY}", True),
    ("Json - results[*].username = <empty>", True),
    ("Json - results[*].username all = <empty>", False),
    ("Json - name = <empty>", False),
    ("Json - note = <empty>", False),          # null is not ""
    ("Json - name != <empty>", True),
    ("Json - blank != <empty>", False),
    ("Json - blank in <empty>, x", True),
    ("Json - note = <null>", True),
    ("Json - note = {null}", True),
    ("Json - blank = <null>", False),
    ("Json - nullText = <null>", False),        # the string "null" is not JSON null
    ("Json - name != <null>", True),
    ("Json - name = <other>", False),           # other bracketed text stays a literal
])
def test_json_keywords(line, passed):
    result = check(line, view(body=KEYWORD_BODY))
    assert result.passed is passed, result.failure_message


@pytest.mark.parametrize("line,reason", [
    ('Json - received = "2"', "no value matches"),
    ("Json - status = 1", "no value matches"),
    ("Json - results[*].status all = SUCCESS", "not every value matches"),
    ("Json - results[3].status = SUCCESS", "not found"),
    ("Json - results[?username=nobody].status = SUCCESS", "matched nothing"),
    ("Json - results[1].message exists", "not found"),
    ("Json - results[*].message !exists", "exists (1 match(es))"),
    ("Json - results count = 3", "count is 2"),
    ("Json - received count = 1", "count needs a list"),
    ("Json - status > 1", "no value matches"),
    ("Json - results[1].username > 1", "is not a number"),
    ("Json - status matches (", "Invalid regular expression"),
    ("Json - status type text", "Unknown type"),
    ("Json - results.status = SUCCESS", "is a list"),
])
def test_json_failures(line, reason):
    result = check(line)
    assert not result.passed
    assert reason in result.reason


def test_json_failure_message_lists_actual_values():
    result = check("Json - results[*].status all = SUCCESS")
    assert result.expected == "'results[*].status' all = SUCCESS"
    assert result.actuals == ["results[1].status = SUCCESS", "results[2].status = FAILED"]
    assert "results[2].status = FAILED" in result.failure_message
    assert "FAILED - " in result.report()


def test_json_on_non_json_body():
    result = check("Json - status = 0", view(text="Internal Server Error", status=500))
    assert not result.passed and "not JSON" in result.reason


def test_values_are_resolved_before_parsing():
    resolve = lambda text: text.replace("{{TEMPLATE.username}}", "HCP.AUTO-2")
    assert check("Json - results[?username={{TEMPLATE.username}}].status = FAILED", resolve=resolve).passed


# --- other keywords ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("line,passed", [
    ("HttpStatus - 200", True),
    ("Http Status - 2xx", True),
    ("HttpStatus - 400, 200", True),
    ("HttpStatus - 201", False),
    ("HttpStatus - 4XX, 5xx", False),
    ("Header - content-type contains application/json", True),
    ("Header - Content-Type = application/json", False),
    ("Header - X-Request-Id exists", True),
    ("Header - X-Request-Id=abc", True),
    ("Header - X-Missing !exists", True),
    ("Header - X-Missing = 1", False),
    ("Body - contains HCP.AUTO-2", True),
    ("Body - !contains secret", True),
    ('Body - matches .*"received": 2.*', True),
    ("ResponseTime - < 2000", True),
    ("Response Time - <100", False),
    ("ResponseTime - >= 120", True),
])
def test_other_keywords(line, passed):
    assert check(line).passed is passed


def test_response_time_missing():
    result = check("ResponseTime - < 2000", view(time_ms=None))
    assert not result.passed and "not found" in result.reason


def test_http_status_failure_message():
    result = check("HttpStatus - 422")
    assert "HTTP status is incorrect" in result.failure_message and "200" in result.failure_message


@pytest.mark.parametrize("line", [
    "HttpStatus", "HttpStatus - ok", "HttpStatus - 2x", "Json", "Json - ", "Json - status", "Json - status equals 1",
    "Json - results[0] exists", "Header - ", "Header - X all = 1", "Body - ", "ResponseTime - 2000",
    "ResponseTime - contains 1",
])
def test_format_errors(line):
    with pytest.raises(LineFormatError):
        parse_line(line)


@pytest.mark.parametrize("line", ["No errors", "ReasonCode - X", "Error - x", "Response - a=1", "Something"])
def test_other_lines_are_not_profile_free(line):
    assert parse_line(line) is None
