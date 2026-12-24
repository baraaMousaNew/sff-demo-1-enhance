"""The Batch tab's "Test a case" dialog: the row it builds and the one-row workbook the batch run reads back."""
from datetime import datetime

import pytest

from utils.common_variables import (tc_error_text, tc_id, tc_name, tc_objective, tc_precondition, tc_request_name,
                                    tc_rule_id, tc_test_data)
from utils.excel_handler import ExcelHandler, validate_excel
from utils.quick_case import COLUMNS, SHEET, build_row, flow_hint, search_types, transaction_types, write_workbook

CATALOG = {
    "flows": [
        {"name": "person register", "family": "Person Register", "prefixes": []},
        {"name": "prior request", "family": "Prior Request", "prefixes": ["PersonRegister"]},
        {"name": "claim submission (<test data>)", "family": "Claim Submission",
         "prefixes": ["PersonRegister", "PriorRequest"]},
        {"name": "coc <status> (<step> > <step> > ...)", "family": "COC Reconciliation",
         "prefixes": ["PersonRegister", "RequestCoc", "Coc<Step>"]},
        {"name": "search transactions", "family": "Assertion tab only", "prefixes": []},
    ],
}


def test_required_columns_are_enforced():
    with pytest.raises(ValueError, match="Transaction Type.*Objective"):
        build_row({tc_test_data: "a=1"})


def test_blank_id_and_name_get_defaults_and_text_is_trimmed():
    row = build_row({tc_request_name: " prior request ", tc_objective: "Pass\n"}, now=datetime(2026, 1, 2, 9, 5, 7))
    assert row[tc_id] == "QC-090507"
    assert row[tc_name] == "Quick case - prior request"
    assert row[tc_objective] == "Pass"
    assert set(row) == set(COLUMNS)
    assert row[tc_precondition] == ""


def test_workbook_round_trips_through_the_batch_loader(tmp_path):
    row = build_row({tc_id: "TC-7", tc_request_name: "prior request", tc_rule_id: "92",
                     tc_precondition: "PersonRegister.firstName=John", tc_test_data: "a=1;b=2",
                     tc_objective: "Fail", tc_error_text: "Bad value"})
    path = write_workbook(row, folder=str(tmp_path))
    loaded = ExcelHandler().load_excel(path, SHEET)
    assert len(loaded) == 1
    assert loaded[0][tc_rule_id] == 92              # read back as from any sheet: the run compares str(Rule ID)
    assert {k: str(v) for k, v in loaded[0].items()} == row
    assert validate_excel({SHEET: loaded}) == (True, None)


def test_transaction_types_leave_out_assertion_tab_flows():
    assert "search transactions" not in transaction_types(CATALOG)
    assert transaction_types(CATALOG)[0] == "person register"


@pytest.mark.parametrize("name, expected", [
    ("", ""),
    ("Person Register", "takes no Precondition"),
    ("prior request", "PersonRegister"),
    ("claim submission (memberID=1)", "PriorRequest"),
    ("coc rejected (submitted > returned incomplete)", "RequestCoc"),
    ("search transactions", "Assertion tab"),
    ("no such flow", "Not in the Request Flows catalog"),
])
def test_flow_hint(name, expected):
    assert expected in flow_hint(CATALOG, name)


def test_search_types_matches_contains_ignoring_case_prefix_first():
    types = ["claim submission", "prior request", "coc paid (claim)", "Resubmission Claim"]
    assert search_types(types, "CLAIM") == ["claim submission", "coc paid (claim)", "Resubmission Claim"]
    assert search_types(types, "  sub ") == ["claim submission", "Resubmission Claim"]
    assert search_types(types, "") == types
    assert search_types(types, "nothing") == []
