"""Build JSON request bodies with the same decorator contract as the XML GetRequestTemplate chain.

    LoadJsonTemplate -> CollectJsonVariables -> GenerateVariablesValues (shared with XML) ->
    ReplaceJsonVariables -> StripTemplateVariables ("$vars") -> ApplyJsonLiveData

The variables list is the same list the XML pipeline uses, so values flow between REST and SOAP steps.
"""
import copy
import json
from typing import Any, Optional, Tuple

from utils.rest.response import json_path
from utils.template_generator.decorators.generate_template_variables_values_decorator import \
    GenerateVariablesValuesDecorator
from utils.template_generator.json_template.decorators.apply_json_live_data_decorator import \
    ApplyJsonLiveDataDecorator, split_live_data
from utils.template_generator.json_template.decorators.collect_json_variables_decorator import \
    CollectJsonVariablesDecorator
from utils.template_generator.json_template.decorators.load_json_template_decorator import LoadJsonTemplateDecorator
from utils.template_generator.json_template.decorators.replace_json_variables_decorator import \
    ReplaceJsonVariablesDecorator
from utils.template_generator.json_template.decorators.strip_template_variables_decorator import \
    StripTemplateVariablesDecorator
from utils.template_generator.request_template import RequestTemplate


class JsonTemplateBuilder:

    def build(self, template: Any, live_data: Optional[str] = None, variables: Optional[list] = None,
              request_name: str = "", health_checker=None) -> Tuple[Any, list, Optional[str]]:
        """Return (body, variables, remaining_live_data).

        template: path of a JSON file, an object, or None for body-less requests (then any live data is remaining).
        """
        if template is None:
            if variables is None:
                variables = []
            remaining = live_data if live_data and split_live_data(live_data) else None
            return None, variables, remaining

        def fresh_item(path, variables_for_copy):
            # A freshly generated copy of the template's first matching item, like the XML `<path>=N` handling.
            document, _, _ = self._placeholder_chain().create_template(
                request_name=request_name, template=_load(template), results=variables_for_copy,
                health_checker=health_checker)
            try:
                return json_path.get(document, json_path.first_item_path(path))
            except json_path.JsonPathError:
                return None

        chain = LoadJsonTemplateDecorator(CollectJsonVariablesDecorator(GenerateVariablesValuesDecorator(
            ReplaceJsonVariablesDecorator(StripTemplateVariablesDecorator(
                ApplyJsonLiveDataDecorator(RequestTemplate(), fresh_item=fresh_item))))))
        return chain.create_template(request_name=request_name, template=template, live_data=live_data,
                                     results=variables, health_checker=health_checker)

    def resolve_placeholders(self, value: Any, variables: Optional[list] = None, request_name: str = "",
                             health_checker=None) -> Tuple[Any, list]:
        """Evaluate {{...}} placeholders in any JSON-like value (URL path, headers, query) against the variables."""
        if variables is None:
            variables = []
        wrapper, variables, _ = self._placeholder_chain().create_template(
            request_name=request_name, template={"value": copy.deepcopy(value)}, results=variables,
            health_checker=health_checker)
        return wrapper["value"], variables

    @staticmethod
    def _placeholder_chain():
        # No Load step: callers pass an in-memory object, and no "Get template" attachment is wanted here.
        return CollectJsonVariablesDecorator(GenerateVariablesValuesDecorator(
            ReplaceJsonVariablesDecorator(RequestTemplate())))


def _load(template):
    if isinstance(template, str):
        with open(template, "r", encoding="utf-8") as handle:
            return json.load(handle)
    return copy.deepcopy(template)
