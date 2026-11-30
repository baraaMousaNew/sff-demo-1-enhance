from abc import ABC, abstractmethod
from typing import Any, List, Optional, Tuple

from utils.request_sender.send_request import SendRequest


class StepExecutor(ABC):
    """One step of a flow (REST or SOAP), behind a protocol-agnostic interface (Strategy).

    The flow threads ONE variables list through every step, so values generated or captured by one step are
    available to later steps as {{VAR.name}}, whatever their protocol.
    """

    #: Precondition prefix and template_flow label, e.g. "MdmUserAdd" / "PersonRegister"
    prefix: str
    #: Human-readable name used for Allure steps
    name: str

    @abstractmethod
    def build(self, live_data: Optional[str], variables: Optional[list]) -> Tuple[Any, list, Optional[str]]:
        """Return (template, variables, remaining_live_data). The template is what goes into template_flow."""

    @abstractmethod
    def send_request_object(self, template: Any, remaining_live_data: Optional[str]) -> SendRequest:
        """The sender handed to SendRequestContext (system dispatch, step delay)."""

    @abstractmethod
    def assert_ok(self, response) -> None:
        """Fail if a prerequisite step's response is not successful."""

    def captures(self, response) -> List[dict]:
        """Variable records read from the response, appended to the shared variables list."""
        return []

    @abstractmethod
    def create_asserter(self, response, system_index: int = 1):
        """Asserter for this step's response when it is the request under test."""
