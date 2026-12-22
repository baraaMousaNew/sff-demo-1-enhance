import json

import pytest

from tests.rest_fixtures import CREATE_TEMPLATE
from utils.template_generator.json_template.decorators.apply_json_live_data_decorator import JsonLiveDataError
from utils.template_generator.json_template.json_template_builder import JsonTemplateBuilder


@pytest.fixture
def template_file(tmp_path):
    path = tmp_path / "create.json"
    path.write_text(json.dumps(CREATE_TEMPLATE), encoding="utf-8")
    return str(path)


def build(template, live_data=None, variables=None):
    return JsonTemplateBuilder().build(template, live_data=live_data, variables=variables, request_name="t")


def var(variables, name):
    for record in reversed(variables):
        if name in record["tag_variables"]:
            return record["tag_values"][record["tag_variables"].index(name)]
    raise KeyError(name)


def test_placeholders_are_generated_and_types_kept(template_file):
    body, variables, remaining = build(template_file)
    assert body["username"].startswith("HCP.T.") and "{{" not in body["username"]
    assert body["licenses"][0]["licenseNumber"].startswith("L-")
    assert body["isLocked"] is False
    assert var(variables, "username") == body["username"]
    assert remaining is None
    locations = {r["tag_location"] for r in variables}
    assert {"requestId", "username", "licenses[1].licenseNumber"} <= locations


def test_live_data_literals(template_file):
    body, variables, remaining = build(template_file, "username=HCP.X;isLocked={json:true};requestId={null};"
                                                      "licenses[1].facilityNameEn={empty};newKey={json:[1, 2]}")
    assert body["username"] == "HCP.X"
    assert body["isLocked"] is True
    assert body["requestId"] is None
    assert body["licenses"][0]["facilityNameEn"] == ""
    assert body["newKey"] == [1, 2]
    assert remaining is None


@pytest.mark.parametrize("token,expected", [
    ("<empty>", ""), ("{EMPTY}", ""), ("(empty)", ""), ("[Empty]", ""),
    ("<null>", None), ("{null}", None), ("(NULL)", None), ("[null]", None),
])
def test_live_data_empty_and_null_keywords(template_file, token, expected):
    body, _, remaining = build(template_file, f"username={token}")
    assert body["username"] == expected if expected is not None else body["username"] is None
    assert remaining is None


def test_live_data_variables_and_custom_with_current_value(template_file):
    body, variables, _ = build(template_file, "licenses[1].facilityNameEn={{VAR.username}}")
    assert body["licenses"][0]["facilityNameEn"] == body["username"]


def test_json_literal_evaluates_placeholders_first():
    existing = [{"tag_location": None, "tag_name": "x", "tag_functions": [], "tag_values": ["1800.5"],
                 "tag_variables": ["amount"]}]
    body, _, remaining = build({"amount": 0.0, "list": []},
                               "amount={json:{{VAR.amount}}};list={json:[\"{{VAR.amount}}\", 1]}",
                               variables=existing)
    assert body["amount"] == 1800.5
    assert body["list"] == ["1800.5", 1]
    assert remaining is None


def test_json_literal_evaluates_custom_function_of_a_variable():
    """TC_COC_gap_079: AdjustedPenaltyAmount={json:{{CUSTOM.sub_amount(VAR.payable_penalty, 0.01)}}}."""
    existing = [{"tag_location": None, "tag_name": "x", "tag_functions": [], "tag_values": ["2400.0"],
                 "tag_variables": ["payable_penalty"]}]
    body, _, remaining = build({"amount": 0.0},
                               "amount={json:{{CUSTOM.sub_amount(VAR.payable_penalty, 0.01)}}}",
                               variables=existing)
    assert body["amount"] == 2399.99
    assert remaining is None


def test_repeat_and_remove(template_file):
    body, _, remaining = build(template_file, "<licenses[1]>=3;<isLocked>=0")
    assert len(body["licenses"]) == 3
    numbers = {item["licenseNumber"] for item in body["licenses"]}
    assert len(numbers) == 3                     # copies are regenerated, not cloned
    assert "isLocked" not in body
    assert remaining is None


def test_later_remove_wins_over_earlier_value(template_file):
    # a step default (e.g. ApplicationStatus=SUBMITTED) goes before the row's live data
    body, _, remaining = build(template_file, "isLocked={json:true};<isLocked>=0")
    assert "isLocked" not in body
    assert remaining is None
    body, _, _ = build(template_file, "licenses[1].facilityNameEn=X;<licenses>=0")
    assert "licenses" not in body


def test_value_after_remove_still_applies(template_file):
    body, _, _ = build(template_file, "<isLocked>=0;isLocked={json:true}")
    assert body["isLocked"] is True


def test_unmatched_entries_are_returned(template_file):
    _, _, remaining = build(template_file, "nope.child=1;<licenses[4]>=2;username=ok")
    assert remaining == "<licenses[4]>=2;nope.child=1"


def test_invalid_entries(template_file):
    with pytest.raises(JsonLiveDataError):
        build(template_file, "username")
    with pytest.raises(JsonLiveDataError):
        build(template_file, "isLocked={json:tru}")


def test_shared_variables_list_is_extended(template_file):
    existing = [{"tag_location": None, "tag_name": "x", "tag_functions": [], "tag_values": ["E-1"],
                 "tag_variables": ["outside"]}]
    template = {"ref": "{{VAR.outside}}", "path": "{{VAR(local).CUSTOM.generate_numbers_id(P, 3)}}"}
    body, variables, _ = build(template, variables=existing)
    assert variables is existing and body["ref"] == "E-1"
    assert var(variables, "local") == body["path"]


def test_body_less_request():
    body, variables, remaining = build(None, "x=1")
    assert body is None and variables == [] and remaining == "x=1"
