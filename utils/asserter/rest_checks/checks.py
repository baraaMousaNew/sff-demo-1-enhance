"""Profile-free checks on a raw REST response. One class per assertion keyword (see line_parser for the registry)."""
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, List, Tuple

from utils.asserter.rest_checks.operators import (COMPARISONS, Operation, OperationFormatError, evaluate,
                                                  parse_operation)
from utils.asserter.rest_checks.response_view import ResponseView
from utils.rest.response import json_path
from utils.rest.response.json_path import to_text


class LineFormatError(ValueError):
    """An assertion line doesn't follow its keyword's format."""


@dataclass
class CheckResult:
    line: str
    passed: bool
    expected: str
    actuals: List[str] = field(default_factory=list)
    reason: str = ''

    @property
    def failure_message(self) -> str:
        actual = '; '.join(self.actuals) if self.actuals else '(nothing)'
        return f"{self.reason}\nExpected: {self.expected}\nActual: {actual}"

    def report(self) -> str:
        lines = [f"Assertion: {self.line}", f"Expected: {self.expected}", "Actual:"]
        lines += [f"  {a}" for a in self.actuals] or ["  (nothing)"]
        lines.append(f"Result: {'PASSED' if self.passed else 'FAILED - ' + self.reason}")
        return "\n".join(lines)


class Check(ABC):
    attachment_id = ''
    title = ''

    def __init__(self, line: str):
        self.line = line

    @abstractmethod
    def evaluate(self, view: ResponseView) -> CheckResult:
        ...


_SUBJECT_END = re.compile(r'[\s=!<>]')


def split_subject(args: str) -> Tuple[str, str]:
    """Split "<subject> <rest>". The subject ends at whitespace or an operator character outside brackets, so
    "status=1", "status = 1" and "users[?name=John Smith].id = 5" all work."""
    depth = 0
    for position, char in enumerate(args):
        if char == '[':
            depth += 1
        elif char == ']':
            depth = max(depth - 1, 0)
        elif depth == 0 and _SUBJECT_END.match(char):
            return args[:position].strip(), args[position:].strip()
    return args.strip(), ''


class OperationCheck(Check):
    """A subject (JSON path, header, body, time) resolved to values, then an operation applied to them."""

    subject_name = ''

    def __init__(self, line: str, subject: str, operation: Operation):
        super().__init__(line)
        self.subject = subject
        self.operation = operation

    @abstractmethod
    def resolve(self, view: ResponseView) -> Tuple[List[Tuple[str, Any]], bool]:
        """(label, value) pairs and whether the subject can match several values."""

    def evaluate(self, view: ResponseView) -> CheckResult:
        expected = f"{self.subject_name} {self.operation.describe()}".strip()
        try:
            found, multiple = self.resolve(view)
        except (json_path.JsonPathError, LineFormatError) as e:
            return CheckResult(self.line, False, expected, [], str(e))
        passed, reason = evaluate(self.operation, found, multiple)
        actuals = [f"{label} = {to_text(value)}" for label, value in found]
        return CheckResult(self.line, passed, expected, actuals, reason and f"{self.subject_name}: {reason}")


class JsonPathCheck(OperationCheck):
    """Json - <path> [all] <operator> [value]"""
    attachment_id, title = '7a9d52', 'Check JSON value'

    def __init__(self, line, subject, operation):
        super().__init__(line, subject, operation)
        self.subject_name = f"'{subject}'"

    def resolve(self, view):
        if not view.is_json:
            raise LineFormatError("The response is not JSON")
        return json_path.select(view.body, self.subject), json_path.has_selector(self.subject)

    @classmethod
    def parse(cls, line: str, args: str) -> "JsonPathCheck":
        path, rest = split_subject(args)
        if not path:
            raise LineFormatError("Use the format Json - <path> <operator> [value], e.g. Json - results[1].status = "
                                  "SUCCESS")
        try:
            json_path.select({}, path)              # validate the path syntax up front
        except json_path.JsonPathError as e:
            raise LineFormatError(str(e)) from None
        return cls(line, path, _operation(rest))


class HeaderCheck(OperationCheck):
    """Header - <name> <operator> [value]"""
    attachment_id, title = 'c41e07', 'Check response header'

    def __init__(self, line, subject, operation):
        super().__init__(line, subject, operation)
        self.subject_name = f"Header '{subject}'"

    def resolve(self, view):
        header = view.header(self.subject)
        return ([header] if header else []), False

    @classmethod
    def parse(cls, line: str, args: str) -> "HeaderCheck":
        name, rest = split_subject(args)
        if not name:
            raise LineFormatError("Use the format Header - <name> <operator> [value], e.g. Header - Content-Type "
                                  "contains application/json")
        return cls(line, name, _operation(rest, allow_all=False))


class BodyCheck(OperationCheck):
    """Body - <operator> <value> on the raw response text."""
    attachment_id, title, subject_name = 'e2f610', 'Check response body', 'Body'

    def resolve(self, view):
        return [('body', view.text or '')], False

    @classmethod
    def parse(cls, line: str, args: str) -> "BodyCheck":
        return cls(line, 'body', _operation(args, allow_all=False))


class ResponseTimeCheck(OperationCheck):
    """ResponseTime - <comparison> <milliseconds>"""
    attachment_id, title, subject_name = '5b83cd', 'Check response time', 'Response time (ms)'

    def resolve(self, view):
        if view.time_ms is None:
            return [], False
        return [('response time (ms)', round(view.time_ms, 1))], False

    @classmethod
    def parse(cls, line: str, args: str) -> "ResponseTimeCheck":
        try:
            operation = parse_operation(args, allowed=COMPARISONS, allow_all=False)
        except OperationFormatError:
            operation = None
        if operation is None or not operation.value:
            raise LineFormatError("Use the format ResponseTime - <comparison> <milliseconds>, e.g. ResponseTime - "
                                  "< 2000")
        return cls(line, 'time', operation)


_STATUS_TOKEN = re.compile(r'^(\d{3}|[1-5]xx)$', re.IGNORECASE)


class HttpStatusCheck(Check):
    """HttpStatus - 200 | 2xx | 400, 422"""
    attachment_id, title = 'f3a1c9', 'Check HTTP status'

    def __init__(self, line: str, expected: List[str]):
        super().__init__(line)
        self.expected = expected

    def evaluate(self, view):
        actual = str(view.status)
        passed = any(actual == token or (token.endswith('xx') and actual[0] == token[0]) for token in self.expected)
        expected = ', '.join(self.expected)
        return CheckResult(self.line, passed, expected, [actual], '' if passed else "HTTP status is incorrect")

    @classmethod
    def parse(cls, line: str, args: str) -> "HttpStatusCheck":
        tokens = [t.strip().lower() for t in args.split(',') if t.strip()]
        if not tokens or not all(_STATUS_TOKEN.match(t) for t in tokens):
            raise LineFormatError("Make sure to use the format HttpStatus - <code>[, <code>] (e.g. 200, 2xx, "
                                  "400, 422)")
        return cls(line, tokens)


def _operation(text: str, allow_all: bool = True) -> Operation:
    try:
        return parse_operation(text, allow_all=allow_all)
    except OperationFormatError as e:
        raise LineFormatError(str(e)) from None
