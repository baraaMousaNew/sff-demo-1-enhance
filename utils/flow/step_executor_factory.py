from utils.flow.soap_step_catalog import SOAP_STEPS
from utils.flow.step_executor import StepExecutor
from utils.rest.registry import RestRegistry, normalize_name


class StepExecutorFactory:
    """Step name -> executor. REST registry first, then the SOAP step catalog."""

    def __init__(self, registry: RestRegistry, soap_steps=None):
        self.registry = registry
        self.soap_steps = SOAP_STEPS if soap_steps is None else soap_steps

    def create(self, name: str) -> StepExecutor:
        if self.registry.is_transaction(name):
            from utils.flow.rest_step_executor import RestStepExecutor
            return RestStepExecutor(self.registry.get_transaction(name))
        if normalize_name(name) in self.soap_steps:
            from utils.flow.soap_step_executor import SoapStepExecutor
            return SoapStepExecutor(self.soap_steps[normalize_name(name)])
        raise KeyError(f"Unknown flow step '{name}': not a REST transaction nor a SOAP catalog step")
