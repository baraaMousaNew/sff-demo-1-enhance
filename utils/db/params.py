"""The value of a DB step's param: text with {{...}} expressions, filled from the chain so far.

  {{VAR.coc_ref}}                                   a chain variable (emirates_id, coc_ref, app_ref, ...)
  {{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate}}
                                                    a field of an earlier step's request or recorded response,
                                                    with the Objective lines' path syntax (1-based [n])
  {{CUSTOM.shift_date(PRE_TEMPLATE.X.ValidityDate, -2)}}
                                                    a function of functions/custom_functions.py; an argument can be
                                                    VAR.<name>, PRE_TEMPLATE.<path> or plain text
  {{PARAM.days}}                                    another param of the same query, after the test case's
                                                    override (so {{CUSTOM.shift_date(PRE_TEMPLATE..., PARAM.days)}}
                                                    lets a row change only the days)
  {{DATE_ADD(-2, YYYY-MM-DD)}}                      a built-in function (DATE, DATETIME, DATE_ADD, ...)
  {{GLOBAL.payer_code}}                             a global variable of the Variables tab (also as an argument:
                                                    {{CUSTOM.shift_date(PRE_TEMPLATE..., GLOBAL.days)}})

A value with no {{...}} is used as it is. Values are sent as text; the database converts them to the column's type.
"""
import re

from utils.asserter.error_text_processor import ErrorTextProcessor
from utils.global_variables import GlobalNotSetError, expand_globals
from utils.template_generator.common_variables import variable_pattern
from utils.variable_processor import VariableProcessor, fill_formula_references, is_formula_function, \
    split_keyword_args


class DbParamError(Exception):
    pass


def resolve_params(values, variables=None, template_flow=None, where="DB query", missing=None):
    """Every param of a query, filled: values is {name: value expression} (the test case's overrides already
    applied). A param that reads {{PARAM.<other>}} gets the other's filled value; the order of `values` does not
    matter. missing(name) is the message for a param with no value."""
    names = {name.lower(): name for name in values}
    filled = {}

    def fill(name, reading=()):
        if name in filled:
            return filled[name]
        if name in reading:
            raise DbParamError(f"{where}: params read each other in a loop: "
                               f"{' -> '.join(reading[reading.index(name):] + (name,))}")
        value = values[name]
        if value is None or str(value).strip() == "":
            raise DbParamError(missing(name) if missing else f"{where}: param '{name}' has no value")

        def param(other):
            key = names.get(other.strip().lower())
            if key is None:
                raise DbParamError(f"{where}, param '{name}': no param '{other}' (PARAM.{other}). "
                                   f"Params: {', '.join(values)}")
            return fill(key, reading + (name,))

        filled[name] = resolve_param(value, variables, template_flow, f"{where}, param '{name}'", param)
        return filled[name]

    for name in values:
        fill(name)
    return {name: filled[name] for name in values}


def resolve_param(value, variables=None, template_flow=None, where="param", param=None):
    """The text a param's value gives, with every {{...}} replaced. param(name) gives {{PARAM.<name>}}."""
    value = "" if value is None else str(value)
    try:
        value = expand_globals(value)
    except GlobalNotSetError as e:
        raise DbParamError(f"{where}: {e}") from None

    def replace(match):
        return str(_evaluate(match.group(1).strip(), variables, template_flow, where, param))

    return re.sub(variable_pattern, replace, value)


def _evaluate(expression, variables, template_flow, where, param):
    if expression.startswith("CUSTOM."):
        return _custom(expression[len("CUSTOM."):], variables, template_flow, where, param)
    if "(" in expression and expression.endswith(")"):
        return VariableProcessor().evaluate_builtin_function(expression)
    return _reference(expression, variables, template_flow, where, param)


def _reference(expression, variables, template_flow, where, param):
    if expression.startswith("PARAM."):
        if param is None:
            raise DbParamError(f"{where}: PARAM.<name> can be used only in the params of a DB query")
        return param(expression[len("PARAM."):])
    if expression.startswith("VAR."):
        name = expression[len("VAR."):].strip()
        value = lookup_variable(variables, name)
        if value is None:
            known = ", ".join(_variable_names(variables)) or "none"
            raise DbParamError(f"{where}: no chain variable '{name}' (VAR.{name}). Variables so far: {known}")
        return value
    if expression.startswith("PRE_TEMPLATE."):
        try:
            return ErrorTextProcessor(None, None, template_flow).value_in_flow(expression[len("PRE_TEMPLATE."):])
        except Exception as e:
            raise DbParamError(f"{where}: {e}") from None
    raise DbParamError(f"{where}: cannot read '{{{{{expression}}}}}'. Use VAR.<name>, PRE_TEMPLATE.<step>.<path>, "
                       f"PARAM.<name>, GLOBAL.<name>, CUSTOM.<function>(...) or a built-in function")


def _custom(call, variables, template_flow, where, param):
    match = re.fullmatch(r'\s*(\w+)\s*(?:\((.*)\))?\s*', call, re.DOTALL)
    if not match:
        raise DbParamError(f"{where}: cannot read the function call 'CUSTOM.{call}'")
    name, arguments = match.group(1), match.group(2)
    functions = VariableProcessor().custom_functions
    function = getattr(functions, name, None) if functions else None
    if not callable(function):
        raise DbParamError(f"{where}: no function '{name}' in functions/custom_functions.py")
    args = []
    for argument in _split_arguments(arguments):
        if is_formula_function(function):        # calc_amount(VAR.x * 3 - PRE_TEMPLATE...): references anywhere
            args.append(_fill_formula(argument, variables, template_flow, where, param))
        elif argument.startswith(("VAR.", "PRE_TEMPLATE.", "PARAM.")):
            args.append(_reference(argument, variables, template_flow, where, param))
        else:
            args.append(argument)
    positional, keywords = split_keyword_args(function, args)
    try:
        return function(*positional, **keywords)
    except Exception as e:
        raise DbParamError(f"{where}: CUSTOM.{name}({', '.join(map(str, args))}) failed: {e}") from None


def _fill_formula(formula, variables, template_flow, where, param):
    def value_of(prefix, path):
        if prefix not in ("VAR", "PRE_TEMPLATE", "PARAM"):
            raise DbParamError(f"{where}: {prefix}.{path} cannot be read in a DB param; use VAR, PRE_TEMPLATE, PARAM "
                               f"or GLOBAL")
        return _reference(f"{prefix}.{path}", variables, template_flow, where, param)
    return fill_formula_references(formula, value_of)


def _split_arguments(text):
    if text is None or not text.strip():
        return []
    return [part.strip().strip("\"'") for part in text.split(",")]


def lookup_variable(variables, name):
    """A chain variable's value (the latest one of that name), as templates read {{VAR.<name>}}."""
    for record in reversed(variables or []):
        for index, variable in enumerate(record.get("tag_variables") or []):
            if variable.lower() == name.lower():
                values = record.get("tag_values") or []
                return values[index] if index < len(values) else None
    return None


def _variable_names(variables):
    names = []
    for record in variables or []:
        for variable in record.get("tag_variables") or []:
            if variable not in names:
                names.append(variable)
    return names
