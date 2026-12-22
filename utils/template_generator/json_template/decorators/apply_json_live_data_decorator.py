"""Apply test data (live data) to a JSON body. Same syntax as the XML pipeline plus JSON-only literals.

    path=value              set a value (creates the key when its parent object exists)
    path=<empty>            ""          (also {empty}, (empty), [empty]; any case)
    path={{CUSTOM.fn(value)}} / {{VAR.x}}   evaluated like XML leaves (`value` = current value)
    path=<null>             JSON null   (also {null}, (null), [null]; any case)
    path={json:<literal>}   raw JSON literal, e.g. {json:true}, {json:5}, {json:[]}; placeholders in it are
                            evaluated first, e.g. {json:{{VAR.amount}}} is a JSON number
    <path>=N                make the list item appear N times (copies regenerated from the template)
    <path>=0                remove the key or list item

Entries that match nothing are returned as the remaining live data, so the caller can report them.
"""
import json
import re
from typing import Callable, List, Optional

import allure

from utils.rest.response import json_path
from utils.template_generator.common_variables import NULL_KEYWORD, enclosed_keyword
from utils.template_generator.decorators.base_decorator import BaseDecorator
from utils.template_generator.live_data_strategy.leaf_elements.leaf_elements import LeafValueContext

_STRUCTURAL = re.compile(r'^<(.+)>$')
_JSON_LITERAL = re.compile(r'^\{json:(.*)\}$', re.IGNORECASE | re.DOTALL)
_PLACEHOLDER = re.compile(r'\{\{.*?\}\}')


class JsonLiveDataError(Exception):
    pass


def split_live_data(live_data: Optional[str]) -> List[tuple]:
    """'a=1;<b>=2' -> [('a', '1'), ('<b>', '2')]. Raises on an entry without '='."""
    entries = []
    if not live_data or not live_data.strip():
        return entries
    for part in live_data.split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise JsonLiveDataError(f"Value {part} is not a valid value")
        key, value = (item.strip() for item in part.split("=", 1))
        entries.append((key, value))
    return entries


def leaf_value(raw_value: str, current, variables):
    if enclosed_keyword(raw_value) == NULL_KEYWORD:
        return None
    if current is None:
        current_text = ""
    elif isinstance(current, str):
        current_text = current
    else:
        current_text = json.dumps(current, ensure_ascii=False)
    literal = _JSON_LITERAL.match(raw_value)
    if literal:
        text = literal.group(1)
        # {json:{{VAR.amount}}}: each placeholder first, then the JSON
        text = _PLACEHOLDER.sub(
            lambda m: str(LeafValueContext().get_leaf_value(current_text, m.group(0), variables)), text)
        try:
            return json.loads(text)
        except ValueError as e:
            raise JsonLiveDataError(f"Invalid JSON literal in '{raw_value}' ({text}): {e}") from None
    return LeafValueContext().get_leaf_value(current_text, raw_value, variables)


def _normalized(path: str) -> str:
    try:
        return json_path.format_path(json_path.parse(path))
    except json_path.JsonPathError:
        return path.strip()


def _drop_values_removed_later(entries: List[tuple]) -> List[tuple]:
    """Drop each `path=value` entry that a LATER `<path>=0` removes (the same path or one under it).

    Structural entries run before value entries, so without this a step default such as ApplicationStatus=SUBMITTED,
    which goes before the row's live data, would recreate a key the row removes with <ApplicationStatus>=0.
    A value entry written after the removal still applies (`<x>=0;x=1` sets x)."""
    kept = []
    for position, (key, value) in enumerate(entries):
        if not _STRUCTURAL.match(key):
            path = _normalized(key)
            removed = False
            for later_key, later_value in entries[position + 1:]:
                match = _STRUCTURAL.match(later_key)
                if match and later_value.strip() == "0":
                    gone = _normalized(match.group(1))
                    if path == gone or path.startswith(gone + ".") or path.startswith(gone + "["):
                        removed = True
                        break
            if removed:
                continue
        kept.append((key, value))
    return kept


def apply_json_live_data(document, live_data: Optional[str], variables: list,
                         fresh_item: Optional[Callable[[str, list], object]] = None):
    """Returns (document, remaining_live_data_or_None).

    fresh_item(path, variables) returns a regenerated template item for `<path>=N` copies (or None to deep-copy).
    """
    entries = split_live_data(live_data)
    if not entries:
        return document, live_data if live_data and live_data.strip() else None
    entries = _drop_values_removed_later(entries)
    structural = sorted(((k, v) for k, v in entries if _STRUCTURAL.match(k)), key=lambda kv: len(kv[0]))
    leaves = [(k, v) for k, v in entries if not _STRUCTURAL.match(k)]
    variable_copy = list(variables or [])     # like XML: values generated here don't leak into later steps
    remaining = []
    for key, value in structural:
        path = _STRUCTURAL.match(key).group(1).strip()
        try:
            count = int(value)
        except ValueError:
            raise JsonLiveDataError(f"Error while measuring the count repeats of element from value: {value}") from None
        try:
            json_path.repeat(document, path, count,
                             (lambda p=path: fresh_item(p, variable_copy)) if fresh_item else None)
        except json_path.JsonPathError:
            remaining.append(f"{key}={value}")
    for key, value in leaves:
        try:
            current = json_path.get(document, key) if json_path.exists(document, key) else None
            json_path.set_value(document, key, leaf_value(value, current, variable_copy))
        except json_path.JsonPathError:
            remaining.append(f"{key}={value}")
    return document, ";".join(remaining) if remaining else None


class ApplyJsonLiveDataDecorator(BaseDecorator):

    def __init__(self, abstract_request_template, fresh_item: Optional[Callable[[str, list], object]] = None):
        super().__init__(abstract_request_template)
        self._fresh_item = fresh_item

    def create_template(self, request_name, template, parent="", results=None, results_index=0, live_data=None,
                        prerequisites=None, health_checker=None):
        template, remaining = apply_json_live_data(template, live_data, results, self._fresh_item)
        if live_data and live_data.strip():
            allure.attach(json.dumps(template, indent=2, ensure_ascii=False), name="e86ab1 - Replace live variables",
                          attachment_type=allure.attachment_type.JSON)
        return super().create_template(request_name=request_name, template=template, parent=parent, results=results,
                                       live_data=remaining, results_index=results_index, prerequisites=prerequisites,
                                       health_checker=health_checker)
