"""Assertions on REST (JSON) responses.

Pass / Fail objectives and the No errors / ReasonCode / Error lines read a NormalizedResponse built by the
transaction's response profile (resources/rest/<service>.json). Every other custom line (HttpStatus, Header, Json,
Body, ResponseTime) is a profile-free check on the raw response, see utils/asserter/rest_checks.
"""
import json
import math
from typing import List, Optional

import allure
import pytest

from utils.asserter.abstract_asserter_context import AbstractAsserterContext
from utils.asserter.asserter import fail_with_tag
from utils.asserter.error_text_processor import ErrorTextProcessor
from utils.asserter.report_row_type import ReportRowType
from utils.asserter.rest_checks import Check, LineFormatError, ResponseView, parse_line
from utils.asserter.rest_checks.operators import value_equals
from utils.asserter.schema_rules_validator import render_grid_csv
from utils.asserter.text_similarity import get_strings_difference
from utils.common_variables import tc_error_text, tc_objective, tc_occurrences, tc_rule_id
from utils.rest.registry import ResponseProfile
from utils.rest.response import json_path
from utils.rest.response.normalized_response import NormalizedResponse, Outcome
from utils.rest.response.response_interpreter import ResponseInterpreter, create_interpreter
from utils.template_generator.common_variables import enclosed_keyword


def _cell(value) -> str:
    """Excel cell -> trimmed text ('' for empty / NaN, '3' for 3.0)."""
    if value is None:
        return ''
    if isinstance(value, float):
        if math.isnan(value):
            return ''
        if value.is_integer():
            return str(int(value))
    text = str(value).strip()
    return '' if text.lower() == 'nan' else text


def _as_text(value) -> str:
    if value is None:
        return 'null'
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


Failed = pytest.fail.Exception


def _system_failure(system_index, message):
    fail_with_tag(f"System {system_index} Failure", f"system_{system_index}_issue", message)


class JsonAsserterContext(AbstractAsserterContext):
    """Runs each check once for a single response, or per system (index 1 and 2) for a dual-system list."""

    def __init__(self, response, profile: ResponseProfile, system_index: int = 1,
                 interpreter: Optional[ResponseInterpreter] = None):
        self.response = response
        self.profile = profile
        self.system_index = system_index
        self.interpreter = interpreter or create_interpreter(profile)

    def assert_no_errors(self):
        """Prerequisite check (like XMLAsserterContext.assert_no_errors): every response must be a success."""
        with allure.step("Assert no errors found"):
            for response in self.response if isinstance(self.response, list) else [self.response]:
                normalized = self.interpreter.interpret(response)
                if not normalized.is_ok:
                    raise AssertionError(f"Prerequisite REST request failed: {normalized.describe()}")

    def assert_error_exists(self, test_case, assert_text, request_template, assert_object_element: bool = False,
                            assert_field_additional: bool = False, expected_type: ReportRowType = ReportRowType.ERROR,
                            template_flow=None):
        # assert_object_element / assert_field_additional have no REST meaning and are ignored.
        return self._dispatch('assert_error_exists', test_case=test_case, assert_text=assert_text,
                              request_template=request_template, expected_type=expected_type,
                              template_flow=template_flow)

    def assert_error_doesnt_exist(self, test_case, request_template, assert_text: bool = False,
                                  assert_object_element: bool = False, assert_field_additional: bool = False,
                                  expected_type: ReportRowType = None, template_flow=None):
        return self._dispatch('assert_error_doesnt_exist', test_case=test_case)

    def custom_assert(self, test_case, request_template, template_flow=None):
        return self._dispatch('custom_assert', test_case=test_case, request_template=request_template,
                              template_flow=template_flow)

    def _dispatch(self, method_name, **kwargs):
        if not isinstance(self.response, list):
            single = JsonSingleAsserter(self.response, self.profile, self.interpreter)
            return getattr(single, method_name)(system_index=self.system_index, **kwargs)
        if len(self.response) != 2:
            raise ValueError("Response list should have exactly 2 elements")
        return [getattr(JsonSingleAsserter(response, self.profile, self.interpreter), method_name)(
            system_index=index, **kwargs) for index, response in enumerate(self.response, start=1)]


class JsonSingleAsserter:

    def __init__(self, response: dict, profile: ResponseProfile, interpreter: ResponseInterpreter):
        self.response = response
        self.profile = profile
        self.normalized: NormalizedResponse = interpreter.interpret(response)
        self.view = ResponseView.from_response(response)
        self._collecting = False        # custom_assert: fail lines without tagging, tag once at the end

    # --- objectives ---------------------------------------------------------------------------------------------
    def assert_error_doesnt_exist(self, test_case, system_index):
        with allure.step(f"Assert the request succeeded in system {system_index}"):
            self._assert_succeeded(system_index)
        return False, -1

    def assert_error_exists(self, test_case, assert_text, request_template, system_index,
                            expected_type=ReportRowType.ERROR, template_flow=None):
        rule_id = _cell(test_case.get(tc_rule_id))
        expected_type = expected_type or ReportRowType.ERROR
        with allure.step(f"Assert {str(expected_type.value).lower()} {rule_id} exists in the response of system "
                         f"{system_index}"):
            if expected_type != ReportRowType.ERROR:
                _system_failure(system_index, f"Objective {expected_type.value.title()} is not supported by response "
                                              f"profile '{self.profile.name}'")
            error_text = _cell(test_case.get(tc_error_text)) if assert_text else ''
            if error_text:
                error_text = ErrorTextProcessor(error_text, request_template, template_flow).process_error_text()
            check_code = bool(rule_id) and bool(self.profile.code_field)

            failures = self._failures()
            if not failures:
                self._attach_summary(f"35b0bf - Expected rule id {rule_id} wasn't found",
                                     f"Expected a failure but the request succeeded\n\nExpected error: {error_text}")
                _system_failure(system_index, "Expected a failure but the request succeeded")

            rows = self._grid(failures, rule_id if check_code else '', error_text)
            code_rows = [r for r in rows if r["columns"]["rule_id"]["matched"]]
            allure.attach(render_grid_csv([self._csv_row(r) for r in rows]),
                          name=f"9c2d47 - Match grid for rule {rule_id}", attachment_type=allure.attachment_type.CSV)
            if not code_rows:
                self._attach_summary(f"35b0bf - Expected rule id {rule_id} wasn't found",
                                     f"No failed item has reason code '{rule_id}'\n\nExpected error: {error_text}")
                _system_failure(system_index, f"The response doesn't contain the reason code {rule_id}")

            matched = [r for r in code_rows if r["all_matched"]]
            best = matched[0] if matched else code_rows[0]
            note = "" if check_code or not rule_id else \
                f"\n\nRule ID '{rule_id}' not checked: profile '{self.profile.name}' has no code_field"
            self._attach_summary(f"418d8f - Expected rule id {rule_id} was found",
                                 f"Expected error: '{error_text}'\n\nMatched error: '{best['outcome'].message}'{note}")

            strict = self._assert_occurrences(test_case, rule_id, len(matched), system_index)
            if error_text:
                self._assert_error_text(matched if strict and matched else [best], error_text, system_index)
        return True, best["row_num"]

    def custom_assert(self, test_case, request_template, system_index, template_flow=None):
        expected = test_case.get(tc_objective)
        if not expected:
            pytest.fail("No expected result found in test case")
        lines = [part.strip() for part in str(expected).split('\n') if part.strip()]

        response_body = self.view.body if self.view.is_json else None

        def resolve(text):
            return ErrorTextProcessor(text, request_template, template_flow, response_body).process_error_text()

        # Parse every line first, so a malformed line fails before anything is reported.
        planned = [(line, self._plan(line, resolve, request_template is not None)) for line in lines]
        failures = []
        self._collecting = True
        try:
            for line, run in planned:
                try:
                    run(system_index)
                except Failed as e:
                    failures.append((line, e.msg))
        finally:
            self._collecting = False
        if failures:
            details = "\n\n".join(f"[{line}]\n{message}" for line, message in failures)
            _system_failure(system_index, f"{len(failures)} of {len(lines)} assertion line(s) failed in system "
                                          f"{system_index}:\n\n{details}")

    def _plan(self, line, resolve, resolve_error_text):
        """The callable(system_index) that checks one Objective line."""
        try:
            check = parse_line(line, resolve)
        except LineFormatError as e:
            pytest.fail(f"Invalid assertion '{line}': {e}")
        if check is not None:
            return lambda system_index: self._run_check(check, system_index)
        compact = line.lower().replace(' ', '')
        value = line.split('-', 1)[1].strip() if '-' in line else None
        if compact.startswith('noerrors'):
            def no_errors(system_index):
                with allure.step(f"Assert no errors found in system {system_index}"):
                    self._assert_succeeded(system_index)
            return no_errors
        if compact.startswith('reasoncode'):
            self._require(value, "ReasonCode - <code>")
            return lambda system_index: self._assert_reason_code(value, system_index)
        if compact.startswith('response'):
            self._require(value, "Response - path=value;path2=value")
            return lambda system_index: self._assert_response_paths(value, system_index)
        if compact.startswith('error'):
            self._require(value, "Error - <message>")
            message = resolve(value) if resolve_error_text else value
            return lambda system_index: self._assert_error_message(message, system_index)
        pytest.fail(f"Unexpected assertion: {line}")

    def _run_check(self, check: Check, system_index):
        result = check.evaluate(self.view)
        with allure.step(f"Assert {check.line} in system {system_index}"):
            allure.attach(f"{result.report()}\n\nHTTP status: {self.view.status}\n\nResponse headers:\n"
                          f"{self._pretty_headers()}\n\nResponse:\n{self._pretty_body()}",
                          name=f"{check.attachment_id} - {check.title}", attachment_type=allure.attachment_type.TEXT)
            if not result.passed:
                self._fail(system_index, result.failure_message)

    # --- checks ---------------------------------------------------------------------------------------------------
    def _assert_succeeded(self, system_index):
        if self.normalized.is_ok:
            self._attach_summary("72bb78 - Request succeeded", "No failed items in the response")
            return
        self._attach_summary("7efb21 - Request did not succeed", self.normalized.describe())
        self._fail(system_index, f"Expected success but got: {self.normalized.describe()}")

    def _assert_reason_code(self, expected, system_index):
        codes = [o.code for o in self._failures()]
        with allure.step(f"Assert reason code {expected} in system {system_index}"):
            self._attach_summary("418d8f - Check reason code" if expected in codes else "35b0bf - Check reason code",
                                 f"Expected reason code: {expected}\nFailed items' codes: {codes}")
            if expected not in codes:
                self._fail(system_index, f"No failed item has reason code '{expected}'. Found: {codes}")

    def _assert_error_message(self, expected, system_index):
        messages = [o.message for o in self._failures()]
        with allure.step(f"Assert error message in system {system_index}"):
            allure.attach(f"Expected error message: {expected}\nActual error messages: {messages}",
                          name="d8b2e5 - Check error message", attachment_type=allure.attachment_type.TEXT)
            if not any((m or '').strip() == expected for m in messages):
                self._fail(system_index, f"Expected error message doesn't match actual\nExpected: {expected}\n"
                                              f"Actual: {messages}")

    def _assert_response_paths(self, pairs, system_index):
        body = self.normalized.body
        with allure.step(f"Assert response values {pairs} in system {system_index}"):
            if not self.normalized.is_json:
                self._fail(system_index, "The response is not JSON")
            mismatches, report = [], []
            for pair in [p.strip() for p in pairs.split(';') if p.strip()]:
                if '=' not in pair:
                    pytest.fail(f"Invalid response pair '{pair}'. Use the format path=value")
                path, expected = (part.strip() for part in pair.split('=', 1))
                try:
                    raw = json_path.get(body, path)
                    actual = _as_text(raw)
                    matched = value_equals(raw, expected) if enclosed_keyword(expected) else actual == expected
                except json_path.JsonPathError as e:
                    actual, matched = f"(missing: {e})", False
                report.append(f"{path}: expected '{expected}', actual '{actual}'")
                if not matched:
                    mismatches.append(path)
            allure.attach("\n".join(report) + f"\n\nResponse:\n{self._pretty_body()}",
                          name="a3f8b1 - Check response values", attachment_type=allure.attachment_type.TEXT)
            if mismatches:
                self._fail(system_index, f"Response values don't match for: {', '.join(mismatches)}")

    def _assert_occurrences(self, test_case, rule_id, actual, system_index):
        raw = _cell(test_case.get(tc_occurrences))
        if not raw:
            return False
        expected = int(float(raw))
        if actual != expected:
            allure.attach(f"Expected rule {rule_id} to occur {expected} time(s), found {actual}",
                          name=f"6f2c9a - Rule {rule_id} occurrence count mismatch",
                          attachment_type=allure.attachment_type.TEXT)
            _system_failure(system_index, f"Expected rule {rule_id} to occur {expected} time(s) in the response, "
                                          f"found {actual}")
        allure.attach(f"Rule {rule_id} occurred {actual} time(s) as expected",
                      name=f"1d7e4b - Rule {rule_id} occurrence count matches",
                      attachment_type=allure.attachment_type.TEXT)
        return True

    def _assert_error_text(self, rows, error_text, system_index):
        mismatches = [(i, r["outcome"].message) for i, r in enumerate(rows, start=1)
                      if not r["columns"]["text"]["matched"]]
        if not mismatches:
            allure.attach(f"Actual matches expected on all {len(rows)} occurrence(s): '{error_text}'",
                          name="3b4195 - Error text fully matches the expected",
                          attachment_type=allure.attachment_type.TEXT)
            return
        details = "\n\n".join(f"Occurrence {i}: Actual: '{text}'\nDifference: "
                              f"'{get_strings_difference(error_text, text or '')}'" for i, text in mismatches)
        allure.attach(f"Expected: '{error_text}'\n\nMismatched on {len(mismatches)} of {len(rows)} occurrence(s)"
                      f"\n\n{details}", name="392130 - Error text doesn't fully match with expected",
                      attachment_type=allure.attachment_type.TEXT)
        fail_with_tag(f"System {system_index} Error Text Failure", f"system_{system_index}_error_text_issue",
                      f"The response doesn't contain the error text on {len(mismatches)} of {len(rows)} occurrence(s)")

    # --- helpers --------------------------------------------------------------------------------------------------
    def _fail(self, system_index, message):
        """Fail a check: tagged straight away, or (inside custom_assert) only collected and tagged once at the end."""
        if self._collecting:
            pytest.fail(message)
        _system_failure(system_index, message)

    def _pretty_headers(self) -> str:
        return "\n".join(f"{name}: {value}" for name, value in self.view.headers.items()) or "(none)"

    def _failures(self) -> List[Outcome]:
        """Failed items; a failed response without items (e.g. HTTP 4xx/5xx) counts as one failure."""
        failures = self.normalized.failures
        if failures or self.normalized.is_ok:
            return failures
        return [Outcome(success=False, code=None, message=self._root_message())]

    def _root_message(self) -> Optional[str]:
        body = self.normalized.body
        if self.normalized.is_json:
            if self.profile.message_field and isinstance(body, (dict, list)):
                try:
                    return _as_text(json_path.get(body, self.profile.message_field))
                except json_path.JsonPathError:
                    pass
            return _as_text(body) if body is not None else None
        return body

    @staticmethod
    def _grid(failures, rule_id, error_text):
        rows = []
        for row_num, outcome in enumerate(failures):
            code_ok = not rule_id or (outcome.code or '') == rule_id
            text_ok = not error_text or (outcome.message or '').strip() == error_text.strip()
            rows.append({"row_num": row_num, "outcome": outcome, "all_matched": code_ok and text_ok,
                         "columns": {"rule_id": {"expected": rule_id, "actual": outcome.code, "matched": code_ok},
                                     "text": {"expected": error_text, "actual": outcome.message,
                                              "matched": text_ok}}})
        return rows

    @staticmethod
    def _csv_row(row):
        text = row["columns"]["text"]
        return {"row_num": row["row_num"], "rule_id": row["outcome"].code, "type": ReportRowType.ERROR.value,
                "all_matched": row["all_matched"], "columns": {tc_error_text: text}}

    def _pretty_body(self) -> str:
        body = self.normalized.body
        if self.normalized.is_json:
            return json.dumps(body, indent=2, ensure_ascii=False)
        return '' if body is None else str(body)

    def _attach_summary(self, name, text):
        allure.attach(f"{text}\n\nHTTP status: {self.normalized.http_status}\n\nResponse:\n{self._pretty_body()}",
                      name=name, attachment_type=allure.attachment_type.TEXT)

    @staticmethod
    def _require(value, usage):
        if not value:
            pytest.fail(f"Make sure to use the format {usage}")
