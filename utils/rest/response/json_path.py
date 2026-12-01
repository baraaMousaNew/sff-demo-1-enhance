"""Tiny path engine for JSON documents (dicts / lists), shared by JSON templates, captures and assertions.

Syntax (mirrors the XML live-data convention):
    licenses[2].facilityNameEn   -> 2nd item of "licenses", key "facilityNameEn"   (indices are 1-based)
    licenses.facilityNameEn      -> same as licenses[1].facilityNameEn when "licenses" is a list
    [1].username                 -> 1st item when the document root is a list
    ""                           -> the document itself

Keys containing '.', '[' or ']' are not addressable.
"""
import copy
import json
import re
from dataclasses import dataclass
from typing import Any, Callable, List, Optional

_SEGMENT = re.compile(r'^([^\[\]]*)(?:\[(\d+)\])?$')


class JsonPathError(Exception):
    pass


@dataclass(frozen=True)
class Segment:
    key: Optional[str]      # None for a bare index on a list root ("[2]")
    index: Optional[int]    # 1-based, None when not given

    def __str__(self):
        key = self.key or ""
        return f"{key}[{self.index}]" if self.index is not None else key


def parse(path: str) -> List[Segment]:
    path = (path or "").strip()
    if not path:
        return []
    segments = []
    for raw in path.split('.'):
        raw = raw.strip()
        match = _SEGMENT.match(raw)
        if not raw or not match:
            raise JsonPathError(f"Invalid JSON path segment '{raw}' in '{path}'")
        key = match.group(1) or None
        index = int(match.group(2)) if match.group(2) is not None else None
        if key is None and index is None:
            raise JsonPathError(f"Invalid JSON path segment '{raw}' in '{path}'")
        if index is not None and index < 1:
            raise JsonPathError(f"Indices are 1-based; got [{index}] in '{path}'")
        segments.append(Segment(key, index))
    return segments


def format_path(segments: List[Segment]) -> str:
    return '.'.join(str(s) for s in segments)


def _step(current: Any, segment: Segment, path: str, implicit_first: bool) -> Any:
    if segment.key is not None:
        if not isinstance(current, dict) or segment.key not in current:
            raise JsonPathError(f"'{segment.key}' not found while resolving '{path}'")
        current = current[segment.key]
    if segment.index is not None:
        if not isinstance(current, list):
            raise JsonPathError(f"'{segment}' is not a list while resolving '{path}'")
        if segment.index > len(current):
            raise JsonPathError(f"Index [{segment.index}] out of range (size {len(current)}) while resolving '{path}'")
        current = current[segment.index - 1]
    elif implicit_first and isinstance(current, list):
        if not current:
            raise JsonPathError(f"'{segment}' is an empty list while resolving '{path}'")
        current = current[0]
    return current


def _parent(doc: Any, segments: List[Segment], path: str) -> Any:
    current = doc
    for segment in segments[:-1]:
        current = _step(current, segment, path, implicit_first=True)
    return current


def get(doc: Any, path: str) -> Any:
    segments = parse(path)
    current = doc
    for position, segment in enumerate(segments):
        current = _step(current, segment, path, implicit_first=position < len(segments) - 1)
    return current


def exists(doc: Any, path: str) -> bool:
    try:
        get(doc, path)
        return True
    except JsonPathError:
        return False


def set_value(doc: Any, path: str, value: Any) -> None:
    """Set the value at path. A missing final key is created when its parent object exists."""
    segments = parse(path)
    if not segments:
        raise JsonPathError("Cannot replace the document root")
    parent = _parent(doc, segments, path)
    last = segments[-1]
    if last.key is not None and last.index is None:
        if not isinstance(parent, dict):
            raise JsonPathError(f"Parent of '{last.key}' is not an object while resolving '{path}'")
        parent[last.key] = value
        return
    container = _list_container(parent, last, path)
    if last.index > len(container):
        raise JsonPathError(f"Index [{last.index}] out of range (size {len(container)}) while resolving '{path}'")
    container[last.index - 1] = value


def remove(doc: Any, path: str) -> None:
    """Remove a key, or a list item when the last segment has an index."""
    segments = parse(path)
    if not segments:
        raise JsonPathError("Cannot remove the document root")
    parent = _parent(doc, segments, path)
    last = segments[-1]
    if last.index is None:
        if not isinstance(parent, dict) or last.key not in parent:
            raise JsonPathError(f"'{last.key}' not found while resolving '{path}'")
        del parent[last.key]
        return
    container = _list_container(parent, last, path)
    if last.index > len(container):
        raise JsonPathError(f"Index [{last.index}] out of range (size {len(container)}) while resolving '{path}'")
    del container[last.index - 1]


def repeat(doc: Any, path: str, count: int, fresh_item: Optional[Callable[[], Any]] = None) -> None:
    """Make the list item at path appear `count` times (XML `<path>=N` semantics).

    count == 0 removes the item (a path without an index removes the whole key), count == 1 only checks that it
    exists, count > 1 inserts count-1 copies right after it. Copies come from fresh_item() (a regenerated template
    item) when it returns something, otherwise a deep copy. For count > 0 a bare list key means its first item.
    """
    if count < 0:
        raise JsonPathError(f"Repeat count must be >= 0, got {count} for '{path}'")
    segments = parse(path)
    if not segments:
        raise JsonPathError("Cannot repeat the document root")
    last = segments[-1]
    if last.index is None and count == 0:
        remove(doc, path)        # `<key>=0` removes the key itself (a whole list too); `<key[n]>=0` removes one item
        return
    if last.index is None and not isinstance(_step_or_none(doc, segments, path), list):
        if count == 1:
            get(doc, path)
            return
        raise JsonPathError(f"'{path}' is not a list item and cannot be repeated")
    if last.index is None:
        last = Segment(last.key, 1)
        segments = segments[:-1] + [last]
    parent = _parent(doc, segments, path)
    container = _list_container(parent, last, path)
    if last.index > len(container):
        raise JsonPathError(f"Index [{last.index}] out of range (size {len(container)}) while resolving '{path}'")
    position = last.index - 1
    if count == 0:
        del container[position]
        return
    for offset in range(1, count):
        item = fresh_item() if fresh_item else None
        if item is None:
            item = copy.deepcopy(container[position])
        container.insert(position + offset, item)


def _step_or_none(doc: Any, segments: List[Segment], path: str) -> Any:
    try:
        parent = _parent(doc, segments, path)
        return _step(parent, segments[-1], path, implicit_first=False)
    except JsonPathError:
        return None


def first_item_path(path: str) -> str:
    """The same path with every index set to [1]; used to find the template item a repeat is copied from."""
    return format_path([Segment(s.key, 1 if s.index is not None else None) for s in parse(path)])


def _list_container(parent: Any, last: Segment, path: str) -> list:
    if last.key is None:
        container = parent
    elif isinstance(parent, dict) and last.key in parent:
        container = parent[last.key]
    else:
        raise JsonPathError(f"'{last.key}' not found while resolving '{path}'")
    if not isinstance(container, list):
        raise JsonPathError(f"'{last}' is not a list while resolving '{path}'")
    return container


# --- assertion selectors -------------------------------------------------------------------------------------------
# select() is the read-only path flavour used by REST assertions. On top of the syntax above it understands
#     results[*].status            every item of a list
#     results[?username=X].status  items whose `username` renders as X (the filter key may itself be a path)
#     $                            the whole document ("$.a" and "a" are the same path)
# and it is strict: stepping into a key of a list without [n] / [*] / [?..] is an error instead of meaning item 1.

def to_text(value: Any) -> str:
    """How a JSON value is shown and compared in assertions: strings as-is, everything else as JSON."""
    if value is None:
        return 'null'
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def has_selector(path: str) -> bool:
    return '[*]' in (path or '') or '[?' in (path or '')


@dataclass(frozen=True)
class _Selector:
    kind: str                  # "index" | "all" | "filter"
    index: int = 0
    filter_key: str = ""
    filter_value: str = ""


@dataclass(frozen=True)
class _SelectSegment:
    key: Optional[str]
    selectors: tuple


_SELECT_SEGMENT = re.compile(r'^([^\[\]]*)((?:\[[^\]]*\])*)$')


def _split_top_level(path: str) -> List[str]:
    """Split on '.' outside brackets, so filter values may contain dots ([?username=HCP.AUTO-1])."""
    parts, depth, current = [], 0, []
    for char in path:
        if char == '[':
            depth += 1
        elif char == ']':
            depth = max(depth - 1, 0)
        if char == '.' and depth == 0:
            parts.append(''.join(current))
            current = []
        else:
            current.append(char)
    parts.append(''.join(current))
    return parts


def _parse_selector(raw: str, path: str) -> _Selector:
    raw = raw.strip()
    if raw == '*':
        return _Selector('all')
    if raw.isdigit():
        if int(raw) < 1:
            raise JsonPathError(f"Indices are 1-based; got [{raw}] in '{path}'")
        return _Selector('index', index=int(raw))
    if raw.startswith('?') and '=' in raw:
        key, value = raw[1:].split('=', 1)
        if key.strip():
            return _Selector('filter', filter_key=key.strip(), filter_value=value.strip())
    raise JsonPathError(f"Invalid selector '[{raw}]' in '{path}'. Use [n], [*] or [?key=value]")


def _parse_select_path(path: str) -> List[_SelectSegment]:
    segments = []
    for raw in _split_top_level(path):
        raw = raw.strip()
        match = _SELECT_SEGMENT.match(raw)
        if not raw or not match:
            raise JsonPathError(f"Invalid JSON path segment '{raw}' in '{path}'")
        key = match.group(1).strip() or None
        selectors = tuple(_parse_selector(s, path) for s in re.findall(r'\[([^\]]*)\]', match.group(2)))
        if key is None and not selectors:
            raise JsonPathError(f"Invalid JSON path segment '{raw}' in '{path}'")
        segments.append(_SelectSegment(key, selectors))
    return segments


def _filter_matches(item: Any, selector: _Selector) -> bool:
    try:
        found = select(item, selector.filter_key)
    except JsonPathError:
        return False
    return any(to_text(value) == selector.filter_value for _, value in found)


def _apply_segment(label: str, value: Any, segment: _SelectSegment, path: str) -> List[tuple]:
    if segment.key is not None:
        if isinstance(value, list):
            shown = label or '$'
            raise JsonPathError(f"'{shown}' is a list; use {shown}[n], {shown}[*] or {shown}[?key=value] "
                                f"before '.{segment.key}' (in '{path}')")
        if not isinstance(value, dict) or segment.key not in value:
            return []
        label = f"{label}.{segment.key}" if label else segment.key
        value = value[segment.key]
    items = [(label, value)]
    for selector in segment.selectors:
        selected = []
        for item_label, item in items:
            if not isinstance(item, list):
                continue
            if selector.kind == 'index':
                if selector.index <= len(item):
                    selected.append((f"{item_label}[{selector.index}]", item[selector.index - 1]))
                continue
            for position, element in enumerate(item, start=1):
                if selector.kind == 'all' or _filter_matches(element, selector):
                    selected.append((f"{item_label}[{position}]", element))
        items = selected
    return items


def select(doc: Any, path: str) -> List[tuple]:
    """All (concrete path, value) pairs the path resolves to; [] when nothing matches.

    Concrete paths are 1-based (results[2].status). Raises JsonPathError for a malformed path or for a key step
    on a list (strict traversal).
    """
    path = (path or '').strip()
    if path.startswith('$'):
        path = path[1:].lstrip('.')
    if not path:
        return [('$', doc)]
    current = [('', doc)]
    for segment in _parse_select_path(path):
        current = [pair for label, value in current for pair in _apply_segment(label, value, segment, path)]
    return [(label or '$', value) for label, value in current]
