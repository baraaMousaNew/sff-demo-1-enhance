"""Read-only view of a raw REST response, as returned by RestClient. No response profile involved."""
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Tuple

from utils.rest.response.response_interpreter import parse_body


@dataclass(frozen=True)
class ResponseView:
    status: int
    text: Optional[str]
    body: Any
    is_json: bool
    headers: Mapping = field(default_factory=dict)
    time_ms: Optional[float] = None

    @classmethod
    def from_response(cls, response: Mapping) -> "ResponseView":
        text = response.get('content')
        body, is_json = parse_body(text)
        time_ms = response.get('response_time')
        return cls(status=int(response.get('status_code') or 0), text=text, body=body, is_json=is_json,
                   headers=dict(response.get('response_headers') or {}),
                   time_ms=float(time_ms) if time_ms is not None else None)

    def header(self, name: str) -> Optional[Tuple[str, str]]:
        """(actual header name, value), matching the name case-insensitively."""
        wanted = name.strip().lower()
        for key, value in self.headers.items():
            if str(key).lower() == wanted:
                return str(key), value
        return None
