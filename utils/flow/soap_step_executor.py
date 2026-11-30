from typing import Optional

import allure

from utils.asserter.asserter import XMLAsserterContext
from utils.flow.soap_step_catalog import SoapStep
from utils.flow.step_executor import StepExecutor
from utils.template_generator.template_generator import GetRequestTemplate


class SoapStepExecutor(StepExecutor):
    """Adapter over the existing SOAP pipeline: GetRequestTemplate + the transaction's SendX class."""

    def __init__(self, step: SoapStep, template_builder=None):
        self.step = step
        self.prefix = step.prefix
        self.name = step.name
        self._templates = template_builder or GetRequestTemplate()

    def build(self, live_data, variables):
        with allure.step(f"Get {self.step.name} request"):
            return self._templates.get_template_request(request_name=self.step.template, live_data=live_data,
                                                        variables=variables)

    def send_request_object(self, template, remaining_live_data: Optional[str]):
        return self.step.sender()(template, remaining_live_data)

    def assert_ok(self, response) -> None:
        XMLAsserterContext(response).assert_no_errors()

    def create_asserter(self, response, system_index: int = 1):
        return XMLAsserterContext(response, system_index=system_index)
