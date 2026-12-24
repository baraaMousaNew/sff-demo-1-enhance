from utils.template_generator.common_variables import variable_pattern, ordered_variable_pattern
import xml.etree.ElementTree as ET
import json
import re
from utils.rest.response import json_path
from utils.global_variables import expand_globals
from utils.variable_processor import VariableProcessor, fill_formula_references, is_formula_function

class ErrorTextProcessor:

    _NO_RESPONSE = object()

    def __init__(self, error_text, template, template_flow=None, response_body=_NO_RESPONSE):
        """response_body: the parsed JSON response under test, read by {{RESPONSE.path}} (REST Objective lines)."""
        self.error_text = error_text
        self.template = template
        self.template_flow = template_flow
        self.response_body = response_body

    def process_error_text(self):
        self.error_text = expand_globals(self.error_text)   # {{GLOBAL.x}}, and GLOBAL.x as a function argument
        pattern = variable_pattern
        matches = re.findall(pattern, self.error_text)
        for match in matches:
            value = None
            match_processed = match
            if match_processed.startswith('CUSTOM.'):
                match_processed = self._process_function(match_processed)
                value = VariableProcessor().evaluate_custom_function(match_processed[7:], None, None)
            elif '(' in match_processed and ')' in match_processed:
                match_processed = self._process_function(match_processed)
                value = VariableProcessor().evaluate_builtin_function(match_processed)
            elif match_processed.startswith('PRE_TEMPLATE.'):
                value = self._search_through_flow(match_processed[13:])
            elif match_processed.startswith('RESPONSE.'):
                value = self._search_through_response(match_processed[9:])
            elif match_processed.startswith('TEMPLATE.'):
                value = self._search_through_template(match_processed[9:])
            if value is None:
                raise Exception(f"Cannot find the value for variable: {match}")
            self.error_text = self.error_text.replace(f'{{{{{match}}}}}', str(value))
        return self.error_text

    def _process_function(self, match_processed):
        formula = self._fill_formula(match_processed)
        if formula is not None:
            return formula
        start = match_processed.find('(')
        end = match_processed.find(')')
        function_variables = match_processed[start+1:end]
        function_variables = function_variables.split(',')
        for function_variable in function_variables:
            function_variable = function_variable.strip()
            if function_variable.startswith('PRE_TEMPLATE.'):
                function_variable_path = function_variable.replace('PRE_TEMPLATE.', '')
                function_variable_value = self._search_through_flow(function_variable_path)
                match_processed = match_processed.replace(function_variable, function_variable_value)
            elif function_variable.startswith('TEMPLATE.'):
                function_variable_path = function_variable.replace('TEMPLATE.', '')
                function_variable_value = self._search_through_template(function_variable_path)
                match_processed = match_processed.replace(function_variable, function_variable_value)
            elif function_variable.startswith('RESPONSE.'):
                function_variable_value = self._search_through_response(function_variable[9:])
                match_processed = match_processed.replace(function_variable, function_variable_value)
        return match_processed

    def _fill_formula(self, call):
        """CUSTOM.calc_amount(<formula>) with every PRE_TEMPLATE / TEMPLATE / RESPONSE reference in the formula
        replaced by its value; None for a call that takes no formula."""
        match = re.fullmatch(r'CUSTOM\.(\w+)\((.*)\)\s*', call.strip(), re.DOTALL)
        functions = VariableProcessor().custom_functions if match else None
        if not functions or not is_formula_function(getattr(functions, match.group(1), None)):
            return None
        readers = {'PRE_TEMPLATE': self._search_through_flow, 'TEMPLATE': self._search_through_template,
                   'RESPONSE': self._search_through_response}

        def value_of(prefix, path):
            if prefix not in readers:
                raise Exception(f"{prefix}.{path} cannot be read in an Objective line; use PRE_TEMPLATE, TEMPLATE, "
                                f"RESPONSE or GLOBAL")
            return readers[prefix](path)

        return f"CUSTOM.{match.group(1)}({fill_formula_references(match.group(2), value_of)})"

    def _search_through_template(self, variable):
        tags_list = [item.strip() for item in variable.split('.')]
        return self._search_element(self.template, tags_list, variable)

    def _search_through_response(self, variable):
        if self.response_body is self._NO_RESPONSE:
            raise Exception(f"RESPONSE.{variable} can be used only in the Objective lines of a REST transaction")
        if not isinstance(self.response_body, (dict, list)):
            raise Exception(f"Cannot resolve RESPONSE.{variable}: the response is not JSON")
        return self._search_json(self.response_body, [variable], f"RESPONSE.{variable}")

    def value_in_flow(self, variable):
        """The value of PRE_TEMPLATE.<variable>: a field of an earlier step's request or recorded response."""
        return self._search_through_flow(variable)

    def _search_through_flow(self, variable):
        if not self.template_flow:
            raise Exception(f"No template flow available to resolve variable: PRE_TEMPLATE.{variable}")
        tags_list = [item.strip() for item in variable.split('.')]
        step_name = tags_list.pop(0)
        step_template = next((step_template for label, step_template in self.template_flow if label == step_name), None)
        if step_template is None:
            available = ', '.join(label for label, _ in self.template_flow)
            raise Exception(f"Cannot find step '{step_name}' in the template flow using variable path: PRE_TEMPLATE.{variable}. Available steps: {available}")
        if not tags_list:
            raise Exception(f"PRE_TEMPLATE variable path must include a field path after the step name: PRE_TEMPLATE.{variable}")
        return self._search_element(step_template, tags_list, variable)

    def _search_element(self, main, tags, variable):
        if isinstance(main, (dict, list)):      # JSON request body (REST step)
            return self._search_json(main, tags, variable)
        order = 0
        element = re.match(ordered_variable_pattern, tags[0])
        for child in main:
            if not element:
                if child.tag == tags[0]:
                    tags.pop(0)
                    if len(tags) > 0:
                        return self._search_element(child, tags, variable)
                    else:
                        ## this line is used to handle the elements with empty value
                        child_text = child.text if child.text else ''
                        return child_text
            else:
                if child.tag == element.group(1):
                    order += 1
                    if order == int(element.group(2)):
                        tags.pop(0)
                        if len(tags) > 0:
                            return self._search_element(child, tags, variable)
                        else:
                            child_text = child.text if child.text else ''
                            return child_text
        raise Exception(f"Cannot find the element in the template using variable path: {variable}")

    @staticmethod
    def _search_json(document, tags, variable):
        """Same 1-based path syntax as JSON test data (licenses[2].facilityNameEn)."""
        try:
            value = json_path.get(document, '.'.join(tags))
        except json_path.JsonPathError as e:
            raise Exception(f"Cannot find the element in the template using variable path: {variable} ({e})") from None
        if value is None:
            return ''
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
