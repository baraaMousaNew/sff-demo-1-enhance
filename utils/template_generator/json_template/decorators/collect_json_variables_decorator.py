import re

import allure

from utils.rest.response.json_path import Segment, format_path
from utils.template_generator.common_variables import variable_pattern
from utils.template_generator.decorators.base_decorator import BaseDecorator


def collect_json_variables(document, results):
    """Append one variable record per string value holding {{...}} placeholders (same shape as the XML records).

    tag_location is the value's 1-based JSON path instead of an XML Element.
    """
    def walk(node, segments):
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, segments + [Segment(key, None)])
        elif isinstance(node, list):
            for position, value in enumerate(node, start=1):
                if segments and segments[-1].index is None:
                    item_segments = segments[:-1] + [Segment(segments[-1].key, position)]
                else:
                    item_segments = segments + [Segment(None, position)]
                walk(value, item_segments)
        elif isinstance(node, str) and re.search(variable_pattern, node):
            path = format_path(segments)
            results.append({"tag_location": path, "tag_name": path or "$",
                            "tag_functions": re.findall(variable_pattern, node), "tag_values": [],
                            "tag_variables": []})
    walk(document, [])
    return results


class CollectJsonVariablesDecorator(BaseDecorator):

    def create_template(self, request_name, template, parent="", results=None, results_index=0, live_data=None,
                        prerequisites=None, health_checker=None):
        if results is None:
            results = []
        else:
            results_index = len(results)
        collect_json_variables(template, results)
        allure.attach(str(results[results_index:]), name="c6dd61 - Get variables for request",
                      attachment_type=allure.attachment_type.TEXT)
        return super().create_template(request_name=request_name, template=template, parent=parent, results=results,
                                       live_data=live_data, results_index=results_index, prerequisites=prerequisites,
                                       health_checker=health_checker)
