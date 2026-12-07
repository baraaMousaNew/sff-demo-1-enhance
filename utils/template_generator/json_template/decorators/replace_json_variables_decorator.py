import json
import re

import allure

from utils.rest.response import json_path
from utils.template_generator.common_variables import variable_pattern
from utils.template_generator.decorators.base_decorator import BaseDecorator


def replace_json_variables(document, results, results_index):
    """Write generated values back into the document for this template's records (results[results_index:])."""
    for record in results[results_index:]:
        location = record.get("tag_location")
        if not isinstance(location, str):
            continue
        current = json_path.get(document, location) if location else document
        if not isinstance(current, str):
            continue
        values = record.get("tag_values") or []
        functions = record.get("tag_functions") or []
        found = re.findall(variable_pattern, current)
        for position, item in enumerate(found):
            if position < len(functions) and item == functions[position] and position < len(values):
                replacement = str(values[position])
            else:
                replacement = f"{{ERROR: function {item}}}"
            current = current.replace("{{" + item + "}}", replacement, 1)
        if location:
            json_path.set_value(document, location, current)
        else:
            document = current
    return document


class ReplaceJsonVariablesDecorator(BaseDecorator):

    def create_template(self, request_name, template, parent="", results=None, results_index=0, live_data=None,
                        prerequisites=None, health_checker=None):
        template = replace_json_variables(template, results, results_index)
        allure.attach(json.dumps(template, indent=2, ensure_ascii=False), name="7e890f - Replace variables values",
                      attachment_type=allure.attachment_type.JSON)
        return super().create_template(request_name=request_name, template=template, parent=parent, results=results,
                                       live_data=live_data, results_index=results_index, prerequisites=prerequisites,
                                       health_checker=health_checker)
