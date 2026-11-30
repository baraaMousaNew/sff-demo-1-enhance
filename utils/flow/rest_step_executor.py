import json
from typing import List, Optional

import allure

from utils.asserter.json_asserter import JsonAsserterContext
from utils.flow.step_executor import StepExecutor
from utils.rest.registry import RestTransactionDefinition
from utils.rest.response import json_path
from utils.rest.response.response_interpreter import create_interpreter, parse_body
from utils.rest.send_rest_request import PreparedRestRequest, SendRestRequest
from utils.template_generator.json_template.json_template_builder import JsonTemplateBuilder


class RestStepError(AssertionError):
    pass


def _as_list(response):
    return response if isinstance(response, list) else [response]


def _variable_value(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


class RestStepExecutor(StepExecutor):
    """A REST transaction from the registry. One instance per step occurrence (it keeps the resolved request)."""

    def __init__(self, definition: RestTransactionDefinition, builder: Optional[JsonTemplateBuilder] = None,
                 sender_factory=SendRestRequest):
        self.definition = definition
        self.prefix = definition.prefix
        self.name = definition.name
        self._builder = builder or JsonTemplateBuilder()
        self._sender_factory = sender_factory
        self._request_parts = None

    def build(self, live_data, variables):
        definition = self.definition
        with allure.step(f"Get {definition.name} request"):
            body, variables, remaining = self._builder.build(definition.template, live_data=live_data,
                                                             variables=variables, request_name=definition.name)
            parts, variables = self._builder.resolve_placeholders(
                {"path": definition.path, "headers": dict(definition.headers), "query": dict(definition.query)},
                variables=variables, request_name=definition.name)
            self._request_parts = parts
        return body, variables, remaining

    def send_request_object(self, template, remaining_live_data):
        if self._request_parts is None:
            raise RuntimeError(f"build() must run before sending '{self.definition.name}'")
        prepared = PreparedRestRequest(body=template, path=self._request_parts["path"],
                                       headers=self._request_parts["headers"], query=self._request_parts["query"])
        return self._sender_factory(self.definition, prepared, remaining_live_data)

    def assert_ok(self, response) -> None:
        interpreter = create_interpreter(self.definition.response_profile)
        with allure.step(f"Assert {self.definition.name} succeeded"):
            for single in _as_list(response):
                normalized = interpreter.interpret(single)
                if not normalized.is_ok:
                    raise RestStepError(f"Prerequisite step '{self.definition.name}' failed: {normalized.describe()}")

    def captures(self, response) -> List[dict]:
        """Records for definition.captures, read from the response (the last one for dual-system lists)."""
        if not self.definition.captures:
            return []
        body, is_json = parse_body(_as_list(response)[-1].get('content'))
        if not is_json:
            raise RestStepError(f"Cannot capture values from '{self.definition.name}': the response is not JSON")
        records = []
        for variable, path in self.definition.captures.items():
            try:
                value = json_path.get(body, path)
            except json_path.JsonPathError as e:
                raise RestStepError(f"Capture '{variable}' from '{self.definition.name}' failed: {e}") from None
            records.append({"tag_location": None, "tag_name": f"capture:{self.prefix}.{path}", "tag_functions": [],
                            "tag_values": [_variable_value(value)], "tag_variables": [variable]})
        allure.attach("\n".join(f"{r['tag_variables'][0]} = {r['tag_values'][0]}" for r in records),
                      name=f"Captured variables - {self.definition.name}", attachment_type=allure.attachment_type.TEXT)
        return records

    def create_asserter(self, response, system_index: int = 1):
        return JsonAsserterContext(response, self.definition.response_profile, system_index=system_index)
