"""Tiny path engine for JSON documents (dicts / lists), shared by JSON templates, captures and assertions.

Syntax (mirrors the XML live-data convention):
    licenses[2].facilityNameEn   -> 2nd item of "licenses", key "facilityNameEn"   (indices are 1-based)
    licenses.facilityNameEn      -> same as licenses[1].facilityNameEn when "licenses" is a list
    [1].username                 -> 1st item when the document root is a list
    ""                           -> the document itself

Keys containing '.', '[' or ']' are not addressable.
"""
import copy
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
