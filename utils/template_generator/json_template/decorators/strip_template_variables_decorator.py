from utils.template_generator.decorators.base_decorator import BaseDecorator

#: Top-level template key holding helper variables that are evaluated but never sent, e.g.
#: "$vars": {"password": "{{VAR(password).CUSTOM.generate_random_digit_string(12)}}"}
TEMPLATE_VARIABLES_KEY = "$vars"


def strip_template_variables(document):
    if isinstance(document, dict):
        document.pop(TEMPLATE_VARIABLES_KEY, None)
    return document


class StripTemplateVariablesDecorator(BaseDecorator):
    """Runs after the placeholders are replaced: the "$vars" values are in the variables list, not in the body."""

    def create_template(self, request_name, template, parent="", results=None, results_index=0, live_data=None,
                        prerequisites=None, health_checker=None):
        return super().create_template(request_name=request_name, template=strip_template_variables(template),
                                       parent=parent, results=results, live_data=live_data,
                                       results_index=results_index, prerequisites=prerequisites,
                                       health_checker=health_checker)
