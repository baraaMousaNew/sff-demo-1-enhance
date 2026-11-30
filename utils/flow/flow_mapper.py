"""FlowMapper: the one generic request mapper for REST transactions and mixed REST/SOAP flows."""
from typing import List, Optional

from utils.flow.step_executor import StepExecutor
from utils.flow.step_executor_factory import StepExecutorFactory
from utils.request_mapper.request_mapper import AbstractRequestMapper, extract_step_live_data
from utils.request_sender.send_request_context import SendRequestContext
from utils.request_sender.system_enums import Systems
from utils.rest.registry import RestRegistry, rest_registry


class _BuiltStep:
    def __init__(self, executor: StepExecutor, template, remaining):
        self.executor = executor
        self.template = template
        self.remaining = remaining


class FlowMapper(AbstractRequestMapper):
    """Runs the resolved steps of a REST transaction / flow; the last step is the request under test.

    full_scenario: every step runs, prerequisites must succeed, captures feed later steps.
    single request: only the request under test is built and sent.
    """

    def __init__(self, request_name: str, prerequisites, registry: Optional[RestRegistry] = None,
                 factory: Optional[StepExecutorFactory] = None, sender_context: Optional[SendRequestContext] = None):
        super().__init__(prerequisites)
        self.request_name = request_name
        self.registry = registry or rest_registry()
        self.factory = factory or StepExecutorFactory(self.registry)
        self.sender_context = sender_context or SendRequestContext()
        self._prerequisite_steps: Optional[List[_BuiltStep]] = None
        self._under_test: Optional[_BuiltStep] = None

    def do_request(self, system: Systems, live_data=None):
        if self._under_test is None:
            return self._build_and_send(system, live_data)
        # Re-send with the templates built the first time (same behaviour as the SOAP mappers' else-branch).
        for step in self._prerequisite_steps:
            self._send_prerequisite(system, step)
        return self._send_under_test(system)

    def create_asserter(self, response, system_index: int = 1):
        if self._under_test is None:
            raise RuntimeError("create_asserter() called before do_request()")
        return self._under_test.executor.create_asserter(response, system_index)

    # --- internals -----------------------------------------------------------------------------------------------
    def _build_and_send(self, system, live_data):
        names = self.registry.resolve_steps(self.request_name)
        executors = [self.factory.create(name) for name in names]
        prerequisites, under_test = executors[:-1], executors[-1]
        if self._should_use_single_request():
            prerequisites = []
        remaining_preconditions = self.prerequisites
        variables = None
        self._prerequisite_steps = []
        for executor in prerequisites:
            step_live_data, remaining_preconditions = extract_step_live_data(remaining_preconditions,
                                                                             self._next_prefix(executor.prefix))
            template, variables, step_remaining = executor.build(step_live_data, variables)
            self._record_template(executor.prefix, template)
            step = _BuiltStep(executor, template, step_remaining)
            self._prerequisite_steps.append(step)
            response = self._send_prerequisite(system, step)
            variables.extend(executor.captures(response))
        if remaining_preconditions:
            raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining_preconditions}")
        template, variables, remaining = under_test.build(live_data, variables)
        self._record_template(under_test.prefix, template)
        self._under_test = _BuiltStep(under_test, template, remaining)
        return self._send_under_test(system)

    def _next_prefix(self, base_prefix):
        """Precondition prefix for the next occurrence of a step: Prefix, then Prefix[2], Prefix[3], ..."""
        occurrence = 1 + sum(1 for label, _ in self.template_flow
                              if label == base_prefix or label.startswith(f"{base_prefix}["))
        return base_prefix if occurrence == 1 else f"{base_prefix}[{occurrence}]"

    def _send_prerequisite(self, system, step: _BuiltStep):
        response = self.sender_context.send_request(
            system, step.executor.send_request_object(step.template, step.remaining))
        step.executor.assert_ok(response)
        return response

    def _send_under_test(self, system):
        step = self._under_test
        response = self.sender_context.send_request(
            system, step.executor.send_request_object(step.template, step.remaining))
        return response, step.template, list(self.template_flow)
