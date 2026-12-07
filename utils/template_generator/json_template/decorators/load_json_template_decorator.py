import copy
import json

import allure

from utils.template_generator.decorators.base_decorator import BaseDecorator


class LoadJsonTemplateDecorator(BaseDecorator):
    """Load the JSON body template. `template` is a file path, an already-loaded object (deep-copied) or None."""

    def create_template(self, request_name, template, parent="", results=None, results_index=0, live_data=None,
                        prerequisites=None, health_checker=None):
        if isinstance(template, str):
            with open(template, "r", encoding="utf-8") as handle:
                document = json.load(handle)
        else:
            document = copy.deepcopy(template)
        allure.attach(json.dumps(document, indent=2, ensure_ascii=False), name="b8ec2b - Get template",
                      attachment_type=allure.attachment_type.JSON)
        return super().create_template(request_name=request_name, template=document, parent=parent, results=results,
                                       live_data=live_data, results_index=results_index, prerequisites=prerequisites,
                                       health_checker=health_checker)
