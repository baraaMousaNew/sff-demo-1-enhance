"""SOAP transactions that can be used as steps of REST chains and flows.

Adding a SOAP step is one entry in SOAP_STEPS: its template name (GetRequestTemplate), Precondition prefix and the
name of its sender class in utils/request_sender/send_request.py. The existing hand-written SOAP mappers are not
affected.
"""
import importlib
from dataclasses import dataclass
from typing import Dict, List, Type

from utils.template_generator.requests_name_enums import RequestPrefix, RequestsName

_SENDER_MODULE = "utils.request_sender.send_request"


@dataclass(frozen=True)
class SoapStep:
    name: str                 # step name used in registry chains/flows
    template: str             # GetRequestTemplate request name
    prefix: str               # Precondition prefix / template_flow label
    sender_class: str         # SendDualSystemRequest subclass name, built as sender(template, remaining_live_data)

    def sender(self) -> Type:
        # Resolved lazily: send_request loads resources at import time and is heavy.
        return getattr(importlib.import_module(_SENDER_MODULE), self.sender_class)


SOAP_STEPS: Dict[str, SoapStep] = {step.name.lower(): step for step in [
    SoapStep(RequestsName.person_register.value, RequestsName.person_register.value,
             RequestPrefix.person_register.value, "SendPersonRegister"),
]}


def soap_step_names() -> List[str]:
    return [step.name for step in SOAP_STEPS.values()]


def get_soap_step(name: str) -> SoapStep:
    step = SOAP_STEPS.get((name or "").strip().lower())
    if step is None:
        raise KeyError(f"'{name}' is not in the SOAP step catalog (utils/flow/soap_step_catalog.py)")
    return step
