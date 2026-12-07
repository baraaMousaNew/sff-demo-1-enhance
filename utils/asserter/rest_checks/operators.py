"""Operators for REST assertion lines: parsing "[all] <op> [value]" and comparing one actual value.

A new operator is one entry in _VALUE_OPERATORS (and its name in VALUE_OPERATORS); nothing else changes.
"""
import math
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from utils.rest.response.json_path import to_text
from utils.template_generator.common_variables import EMPTY_KEYWORD, NULL_KEYWORD, enclosed_keyword


class OperatorError(ValueError):
    """The operation can't be evaluated (bad regex, non-numeric value, unknown type name)."""


class OperationFormatError(ValueError):
    """The "<op> <value>" part of a line is malformed."""


COMPARISONS = ('>=', '<=', '!=', '=', '>', '<')          # longest first
NO_VALUE_OPERATORS = ('!exists', 'exists', '!empty', 'empty')
VALUE_WORD_OPERATORS = ('!contains', 'contains', 'matches', 'type', 'in')
WORD_OPERATORS = NO_VALUE_OPERATORS + VALUE_WORD_OPERATORS + ('count',)
OPERATOR_HELP = ("=, !=, contains, !contains, matches, in, >, >=, <, <=, exists, !exists, empty, !empty, type, "
                 "count <comparison>")


# --- values ---------------------------------------------------------------------------------------------------------
def _is_quoted(expected: str) -> bool:
    return len(expected) >= 2 and expected[0] == expected[-1] == '"'


def _unquote(expected: str) -> str:
    return expected[1:-1] if _is_quoted(expected) else expected


def _number(value: Any, side: str) -> float:
    if isinstance(value, bool):
        raise OperatorError(f"{side} value {to_text(value)} is not a number")
    if isinstance(value, (int, float)):
        return float(value)
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        raise OperatorError(f"{side} value '{to_text(value)}' is not a number") from None
    if math.isnan(number):
        raise OperatorError(f"{side} value '{to_text(value)}' is not a number")
    return number


def _as_number_or_none(value: Any) -> Optional[float]:
    try:
        return _number(value, '')
    except OperatorError:
        return None


def value_equals(actual: Any, expected: str) -> bool:
    """Unquoted: compare as text (1 == "1"), numbers also numerically (1.0 == 1). Quoted: must be that string.
    <empty> / <null> (any bracket style, as in Test Data): exactly "" / exactly JSON null."""
    keyword = enclosed_keyword(expected)
    if keyword == EMPTY_KEYWORD:
        return actual == ''
    if keyword == NULL_KEYWORD:
        return actual is None
    if _is_quoted(expected):
        return isinstance(actual, str) and actual == _unquote(expected)
    if to_text(actual) == expected:
        return True
    if isinstance(actual, (int, float)) and not isinstance(actual, bool):
        number = _as_number_or_none(expected)
        return number is not None and float(actual) == number
    return False


def _contains(actual: Any, expected: str) -> bool:
    if isinstance(actual, list):
        return any(value_equals(item, expected) for item in actual)
    if isinstance(actual, dict):
        return _unquote(expected) in actual
    return _unquote(expected) in to_text(actual)


def _matches(actual: Any, expected: str) -> bool:
    try:
        return re.fullmatch(_unquote(expected), to_text(actual), re.DOTALL) is not None
    except re.error as e:
        raise OperatorError(f"Invalid regular expression '{expected}': {e}") from None


def _in(actual: Any, expected: str) -> bool:
    return any(value_equals(actual, option.strip()) for option in expected.split(','))


_TYPES: Dict[str, Callable[[Any], bool]] = {
    'string': lambda v: isinstance(v, str),
    'number': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    'integer': lambda v: (isinstance(v, int) and not isinstance(v, bool)) or (isinstance(v, float) and v.is_integer()),
    'boolean': lambda v: isinstance(v, bool),
    'null': lambda v: v is None,
    'array': lambda v: isinstance(v, list),
    'object': lambda v: isinstance(v, dict),
}


def _type(actual: Any, expected: str) -> bool:
    check = _TYPES.get(_unquote(expected).strip().lower())
    if check is None:
        raise OperatorError(f"Unknown type '{expected}'. Use one of: {', '.join(_TYPES)}")
    return check(actual)


def _empty(actual: Any, _expected: str = '') -> bool:
    return actual is None or actual in ('', [], {})


_VALUE_OPERATORS: Dict[str, Callable[[Any, str], bool]] = {
    '=': value_equals,
    '!=': lambda a, e: not value_equals(a, e),
    'contains': _contains,
    '!contains': lambda a, e: not _contains(a, e),
    'matches': _matches,
    'in': _in,
    'type': _type,
    'empty': _empty,
    '!empty': lambda a, e: not _empty(a),
    '>': lambda a, e: _number(a, 'Actual') > _number(e, 'Expected'),
    '>=': lambda a, e: _number(a, 'Actual') >= _number(e, 'Expected'),
    '<': lambda a, e: _number(a, 'Actual') < _number(e, 'Expected'),
    '<=': lambda a, e: _number(a, 'Actual') <= _number(e, 'Expected'),
}


def compare(operator: str, actual: Any, expected: str) -> bool:
    return _VALUE_OPERATORS[operator](actual, expected)


# --- operations -----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Operation:
    operator: str
    value: str = ''
    count_operator: Optional[str] = None      # for "count <comparison> <n>"
    require_all: bool = False

    def describe(self) -> str:
        parts = ['all'] if self.require_all else []
        parts.append(self.operator)
        if self.count_operator:
            parts.append(self.count_operator)
        if self.value != '' or self.operator in ('=', '!='):
            parts.append(self.value)
        return ' '.join(parts)


def _match_operator(text: str, allowed: Tuple[str, ...]) -> Optional[str]:
    lowered = text.lower()
    for word in (w for w in WORD_OPERATORS if w in allowed):
        if lowered.startswith(word) and (len(text) == len(word) or text[len(word)].isspace()):
            return word
    for symbol in (s for s in COMPARISONS if s in allowed):
        if text.startswith(symbol):
            return symbol
    return None


def parse_operation(text: str, allowed: Tuple[str, ...] = WORD_OPERATORS + COMPARISONS,
                    allow_all: bool = True) -> Operation:
    """Parse "[all] <operator> [value]". The value is the rest of the text, kept as written (trimmed)."""
    text = (text or '').strip()
    require_all = False
    if allow_all and re.match(r'all\s', text, re.IGNORECASE):
        require_all, text = True, text[3:].strip()
    operator = _match_operator(text, allowed)
    if operator is None:
        raise OperationFormatError(f"Missing or unknown operator in '{text}'. Operators: {OPERATOR_HELP}")
    rest = text[len(operator):].strip()
    if operator == 'count':
        count_operator = _match_operator(rest, COMPARISONS)
        value = rest[len(count_operator):].strip() if count_operator else ''
        if not count_operator or _as_number_or_none(value) is None:
            raise OperationFormatError("Use the format count <comparison> <number>, e.g. count >= 2")
        return Operation('count', value, count_operator, require_all)
    if operator in NO_VALUE_OPERATORS:
        if rest:
            raise OperationFormatError(f"'{operator}' takes no value, got '{rest}'")
        return Operation(operator, '', None, require_all)
    if rest == '' and operator not in ('=', '!='):
        raise OperationFormatError(f"'{operator}' needs a value")
    return Operation(operator, rest, None, require_all)


def evaluate(operation: Operation, found: List[Tuple[str, Any]], multiple: bool) -> Tuple[bool, str]:
    """Apply an operation to what a subject resolved to.

    found: (label, value) pairs. multiple: the subject is a selector path, so found may hold 0..n values; otherwise
    it holds 0 (missing) or 1. Returns (passed, reason); reason is '' when passed.
    """
    operator = operation.operator
    if operator == 'exists':
        return (True, '') if found else (False, 'not found' if not multiple else 'matched nothing')
    if operator == '!exists':
        return (True, '') if not found else (False, f"exists ({len(found)} match(es))")
    if not found:
        return False, 'matched nothing' if multiple else 'not found'
    try:
        if operator == 'count':
            if multiple:
                count = len(found)
            else:
                value = found[0][1]
                if not isinstance(value, (list, dict, str)):
                    return False, f"count needs a list, object or text; got {to_text(value)}"
                count = len(value)
            passed = compare(operation.count_operator, count, operation.value)
            return passed, '' if passed else f"count is {count}"
        results = [compare(operator, value, operation.value) for _, value in found]
    except OperatorError as e:
        return False, str(e)
    passed = all(results) if operation.require_all else any(results)
    if passed:
        return True, ''
    return False, 'not every value matches' if operation.require_all and multiple else 'no value matches'
