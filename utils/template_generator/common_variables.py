import re
from typing import Optional

enclosed_variable_pattern = r'^{([^}]*)}$|^<([^>]*)>$|^\(([^)]*)\)$|^\[([^\]]*)\]$'
ordered_variable_pattern = r'(\w+)\[(\d+)\]$'
variable_pattern = r'\{\{(.*?)\}\}'

EMPTY_KEYWORD = 'empty'
NULL_KEYWORD = 'null'
_VALUE_KEYWORDS = (EMPTY_KEYWORD, NULL_KEYWORD)


def enclosed_keyword(value) -> Optional[str]:
    """'empty' or 'null' when value is that keyword in any bracket style and case (<empty>, {EMPTY}, (null), [Null]),
    otherwise None. Shared by Test Data and assertions so both read <empty>/<null> the same way."""
    if not isinstance(value, str):
        return None
    match = re.match(enclosed_variable_pattern, value.strip())
    if not match:
        return None
    keyword = next((group for group in match.groups() if group is not None), '').strip().lower()
    return keyword if keyword in _VALUE_KEYWORDS else None
