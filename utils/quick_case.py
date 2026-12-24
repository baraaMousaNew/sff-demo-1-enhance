"""One batch test case typed into a dialog instead of a workbook.

The batch run reads its cases from an Excel file, so a quick case is written as a one-row workbook and run through
the same path as any sheet: same mappers, assertions and Allure report. Nothing here imports Tk.
"""
import os
import tempfile
from datetime import datetime

from openpyxl import Workbook

from utils.common_variables import (tc_additional_reference, tc_description, tc_element, tc_error_text,
                                    tc_field_value, tc_id, tc_name, tc_object, tc_objective, tc_occurrences,
                                    tc_precondition, tc_request_name, tc_rule_id, tc_scenario_type, tc_skip_env1,
                                    tc_test_data)

SHEET = "Quick case"

# Every column the batch run reads; the ones left empty in the dialog are written empty.
COLUMNS = (tc_id, tc_request_name, tc_rule_id, tc_occurrences, tc_precondition, tc_object, tc_element, tc_name,
           tc_description, tc_test_data, tc_objective, tc_scenario_type, tc_error_text, tc_field_value,
           tc_additional_reference, tc_skip_env1)

# A case can't run without these; Precondition and Test Data may be empty (the template is sent as it is).
REQUIRED = (tc_request_name, tc_objective)

OBJECTIVE_PRESETS = ("Pass", "Fail", "Warning", "Notification")

_ASSERTION_ONLY_FAMILY = "Assertion tab only"


def build_row(values, now=None):
    """The test case row for values (column -> text). Raises ValueError naming the required columns left empty."""
    row = {col: str(values.get(col, "") or "").strip() for col in COLUMNS}
    missing = [col for col in REQUIRED if not row[col]]
    if missing:
        raise ValueError("Fill in: " + ", ".join(missing))
    now = now or datetime.now()
    if not row[tc_id]:
        row[tc_id] = f"QC-{now:%H%M%S}"
    if not row[tc_name]:
        row[tc_name] = f"Quick case - {row[tc_request_name]}"
    return row


def write_workbook(row, folder=None):
    """Write row as the only case of a workbook and return its path. Overwrites the previous quick case."""
    folder = folder or os.path.join(tempfile.gettempdir(), "sff-quick-case")
    os.makedirs(folder, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(list(COLUMNS))
    ws.append([row.get(col, "") for col in COLUMNS])
    path = os.path.join(folder, "quick_case.xlsx")
    try:
        wb.save(path)
    except PermissionError:             # the last one is open in Excel
        path = os.path.join(folder, f"quick_case_{datetime.now():%Y%m%d_%H%M%S}.xlsx")
        wb.save(path)
    return path


def transaction_types(catalog):
    """Batch-tab transaction names from the Request Flows catalog, in catalog order."""
    return [flow["name"] for flow in catalog.get("flows", []) if flow.get("family") != _ASSERTION_ONLY_FAMILY]


def search_types(types, query):
    """Names containing query, case ignored; names starting with it come first. Blank query: all names."""
    key = (query or "").strip().lower()
    if not key:
        return list(types)
    starts = [name for name in types if name.lower().startswith(key)]
    contains = [name for name in types if key in name.lower() and not name.lower().startswith(key)]
    return starts + contains


def flow_hint(catalog, name):
    """A one-line hint on what Precondition the named transaction takes."""
    key = (name or "").strip().lower()
    if not key:
        return ""
    flows = {flow["name"]: flow for flow in catalog.get("flows", [])}
    flow = flows.get(key)
    if flow is None and "(" in key:
        # Names that carry their own steps: 'claim submission (...)', 'coc rejected (submitted > ...)'
        pattern = next((f for f in flows.values() if "<" in f["name"] and key.split("(")[0].strip() in f["name"]), None)
        if pattern is None and "coc" in key:
            pattern = next((f for f in flows.values() if f["name"].startswith("coc <")), None)
        flow = pattern
    if flow is None:
        return "Not in the Request Flows catalog: check the name (Help ▸ Request Flows)."
    if flow.get("family") == _ASSERTION_ONLY_FAMILY:
        return "This transaction runs on the Assertion tab, not in batch."
    prefixes = flow.get("prefixes") or []
    if not prefixes:
        return "This flow takes no Precondition entries: leave Precondition empty."
    return "Precondition prefixes: " + ", ".join(prefixes) + "   (e.g. " + prefixes[0] + ".path=value)"
