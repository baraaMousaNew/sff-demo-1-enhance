"""Objective-cell line -> profile-free Check. A new keyword is a Check class plus one entry in KEYWORDS."""
from typing import Callable, Dict, Optional

from utils.asserter.rest_checks.checks import (BodyCheck, Check, HeaderCheck, HttpStatusCheck, JsonPathCheck,
                                               LineFormatError, ResponseTimeCheck)

# compact keyword (lower case, no spaces) -> parse(line, args)
KEYWORDS: Dict[str, Callable[[str, str], Check]] = {
    'httpstatus': HttpStatusCheck.parse,
    'header': HeaderCheck.parse,
    'json': JsonPathCheck.parse,
    'body': BodyCheck.parse,
    'responsetime': ResponseTimeCheck.parse,
}


def parse_line(line: str, resolve: Optional[Callable[[str], str]] = None) -> Optional[Check]:
    """The Check for a "<Keyword> - <arguments>" line, or None when the keyword isn't a profile-free one.

    resolve is applied to the arguments first ({{TEMPLATE.x}} and friends). Raises LineFormatError on a bad format.
    """
    head, separator, args = line.partition('-')
    keyword = head.lower().replace(' ', '')
    parse = KEYWORDS.get(keyword)
    if parse is None:
        return None
    args = args.strip()
    if separator and args and resolve is not None:
        args = resolve(args)
    return parse(line, args)


__all__ = ['KEYWORDS', 'LineFormatError', 'parse_line']
