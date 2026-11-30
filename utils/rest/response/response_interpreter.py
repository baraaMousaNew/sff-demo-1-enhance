"""Turn a raw REST response dict into a NormalizedResponse using a service's response profile."""
import json
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, Optional

from utils.rest.registry import ResponseProfile
from utils.rest.response import json_path
from utils.rest.response.normalized_response import NormalizedResponse, Outcome


def parse_body(content: Optional[str]):
    """(body, is_json). Non-JSON bodies are returned as text."""
    if content is None or str(content).strip() == "":
        return None, False
    try:
        return json.loads(content), True
    except (TypeError, ValueError):
        return content, False


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _field(item: Any, path: Optional[str]) -> Any:
    if not path or not isinstance(item, (dict, list)):
        return None
    try:
        return json_path.get(item, path)
    except json_path.JsonPathError:
        return None


class ResponseInterpreter(ABC):

    def __init__(self, profile: ResponseProfile):
        self.profile = profile

    @abstractmethod
    def interpret(self, response: dict) -> NormalizedResponse:
        ...


class ProfileResponseInterpreter(ResponseInterpreter):
    """Generic, profile-driven interpretation (the default)."""

    def interpret(self, response: dict) -> NormalizedResponse:
        body, is_json = parse_body(response.get('content'))
        status = int(response.get('status_code') or 0)
        profile = self.profile
        root_success = None
        if is_json and profile.root_success_field:
            value = _field(body, profile.root_success_field)
            if value is not None:
                root_success = _text(value) in profile.root_success_values
        outcomes = []
        if is_json:
            items = None
            if profile.outcomes:
                items = _field(body, profile.outcomes)
                if items is not None and not isinstance(items, list):
                    items = [items]
            elif profile.success_field and isinstance(body, dict):
                items = [body]          # single-object response
            for item in items or []:
                outcomes.append(self._outcome(item))
        return NormalizedResponse(http_status=status, root_success=root_success, outcomes=outcomes, body=body,
                                  is_json=is_json)

    def _outcome(self, item: Any) -> Outcome:
        profile = self.profile
        if profile.outcomes_are_failures:
            success = False
        elif profile.success_field:
            success = _text(_field(item, profile.success_field)) in profile.success_values
        else:
            success = True
        return Outcome(
            success=success,
            code=_text(_field(item, profile.code_field)),
            message=_text(_field(item, profile.message_field)),
            context={name: _field(item, name) for name in profile.context_fields},
        )


# Optional custom interpreters, selected by a profile's "interpreter" key. New logic = new class + one entry here.
_INTERPRETERS: Dict[str, Callable[[ResponseProfile], ResponseInterpreter]] = {
    "profile": ProfileResponseInterpreter,
}


def create_interpreter(profile: ResponseProfile) -> ResponseInterpreter:
    key = profile.interpreter or "profile"
    builder = _INTERPRETERS.get(key)
    if builder is None:
        raise ValueError(f"Response profile '{profile.name}': unknown interpreter '{key}'")
    return builder(profile)
