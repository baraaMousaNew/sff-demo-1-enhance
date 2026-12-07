from dataclasses import dataclass, field
from typing import Any, List, Optional


@dataclass
class Outcome:
    success: bool
    code: Optional[str] = None
    message: Optional[str] = None
    context: dict = field(default_factory=dict)


@dataclass
class NormalizedResponse:
    http_status: int
    root_success: Optional[bool]
    outcomes: List[Outcome]
    body: Any
    is_json: bool = True

    @property
    def http_ok(self) -> bool:
        return 200 <= self.http_status < 300

    @property
    def failures(self) -> List[Outcome]:
        return [o for o in self.outcomes if not o.success]

    @property
    def is_ok(self) -> bool:
        return self.http_ok and self.root_success is not False and not self.failures

    def describe(self) -> str:
        parts = [f"HTTP {self.http_status}"]
        if self.root_success is False:
            parts.append("root status is not successful")
        for failure in self.failures:
            text = ": ".join(str(p) for p in (failure.code, failure.message) if p)
            parts.append(text or "failed item")
        return "; ".join(parts)
