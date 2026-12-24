"""Global variables ({{GLOBAL.x}}): storage, validation, per-environment lookup, and every evaluator that reads them."""
import json
import os

import pytest

from utils.asserter.error_text_processor import ErrorTextProcessor
from utils.db.params import DbParamError, resolve_param
from utils.env_vars import EnvVar
from utils.global_variables import (GLOBALS_ENV, GlobalNotSetError, GlobalVariable, GlobalVariableError,
                                    current_env, default_globals_path, env_from_url_choice, env_from_url_label,
                                    expand_globals, get_global, load_globals, resolve_expression, save_globals,
                                    validate_variables)
from utils.template_generator.json_template.json_template_builder import JsonTemplateBuilder
from utils.variable_processor import VariableProcessor

VARIABLES = {
    "payer_code": GlobalVariable("A001", {"uat": "B002"}),
    "days": GlobalVariable("3"),
    "stage_only": GlobalVariable(None, {"stage": "77"}),
}


@pytest.fixture
def saved(monkeypatch):
    """VARIABLES saved to the test's globals file; the run targets the 2.0 test server unless a test says otherwise."""
    monkeypatch.delenv(GLOBALS_ENV, raising=False)
    monkeypatch.delenv(EnvVar.NEW_TARGET_ENVIRONMENT, raising=False)
    save_globals(VARIABLES)
    return default_globals_path()


def use_env(monkeypatch, env):
    monkeypatch.setenv(EnvVar.NEW_TARGET_ENVIRONMENT, env)


# --- storage and validation ----------------------------------------------------------------------------------------
def test_round_trip_and_file_format(saved):
    data = json.loads(saved.read_text(encoding="utf-8"))
    assert data == {"version": 1, "variables": {
        "days": {"value": "3"},
        "payer_code": {"value": "A001", "environments": {"uat": "B002"}},
        "stage_only": {"environments": {"stage": "77"}},
    }}
    assert load_globals() == VARIABLES


def test_missing_file_is_empty_and_changes_are_reread(saved, tmp_path):
    assert load_globals(tmp_path / "nope.json") == {}
    save_globals({"days": GlobalVariable("5")})
    assert get_global("days") == "5"


def test_hand_written_plain_values_and_broken_file(tmp_path):
    path = tmp_path / "g.json"
    path.write_text('{"variables": {"x": "1"}}', encoding="utf-8")
    assert load_globals(path) == {"x": GlobalVariable("1")}
    path.write_text("{broken", encoding="utf-8")
    os.utime(path, (1, 1))
    with pytest.raises(GlobalVariableError, match="Can't read"):
        load_globals(path)


def test_validate_rows():
    result = validate_variables([
        ("  payer_code ", " A001 ", [(" UAT ", " B002 "), ("", "")]),
        ("", "", []),
        ("stage_only", "", [("stage", "77")]),
    ])
    assert result == {"payer_code": GlobalVariable("A001", {"uat": "B002"}),
                      "stage_only": GlobalVariable(None, {"stage": "77"})}


@pytest.mark.parametrize("rows,message", [
    ([("", "x", [])], "no name"),
    ([("1abc", "x", [])], "letters, digits"),
    ([("a b", "x", [])], "letters, digits"),
    ([("a", "x", []), ("A", "y", [])], "listed twice"),
    ([("a", "", [])], "has no value"),
    ([("a", "x", [("", "1")])], "no environment"),
    ([("a", "x", [("u a t", "1")])], "environment 'u a t'"),
    ([("a", "x", [("uat", "1"), ("UAT", "2")])], "two values"),
    ([("a", "x", [("uat", "")])], "no value for environment 'uat'"),
])
def test_validate_rejects(rows, message):
    with pytest.raises(ValueError, match=message):
        validate_variables(rows)


# --- lookup --------------------------------------------------------------------------------------------------------
def test_environment_value_wins_over_every_environment(saved, monkeypatch):
    assert get_global("payer_code") == "A001"                       # test server: no own value
    assert get_global("payer_code", env="uat") == "B002"
    assert get_global("PAYER_CODE", env="UAT") == "B002"            # names and environments ignore case
    assert get_global("payer_code", env="") == "A001"               # no environment: value for every one
    use_env(monkeypatch, "uat")
    assert get_global("payer_code") == "B002"


def test_not_set_errors(saved):
    with pytest.raises(GlobalNotSetError, match="'nope' is not set"):
        get_global("nope")
    with pytest.raises(GlobalNotSetError, match="no value for environment 'uat'"):
        get_global("stage_only", env="uat")
    assert get_global("stage_only", env="stage") == "77"


def test_current_env(monkeypatch):
    monkeypatch.delenv(GLOBALS_ENV, raising=False)
    monkeypatch.delenv(EnvVar.NEW_TARGET_ENVIRONMENT, raising=False)
    assert current_env() == "test"                                  # command line default = the GUI's "test"
    use_env(monkeypatch, "UAT")
    assert current_env() == "uat"
    monkeypatch.setenv(GLOBALS_ENV, "pte")                          # Manual/E2E: the picked URL's environment
    assert current_env() == "pte"
    monkeypatch.setenv(GLOBALS_ENV, "")                             # URL typed by hand: none
    assert current_env() == ""


def test_environment_of_a_picked_url():
    options = [{"label": "new_system  ›  uat_url", "url": "https://uat/x"},
               {"label": "new_system  ›  url", "url": "https://test/x"},
               {"label": "old_system  ›  production_url", "url": "https://prod/x"}]
    assert env_from_url_label("new_system  ›  url") == "test"
    assert env_from_url_label("old_system  ›  production_url") == "production"
    assert env_from_url_label("Main") == ""
    assert env_from_url_choice("new_system  ›  uat_url", " https://uat/x ", options) == "uat"
    assert env_from_url_choice("new_system  ›  uat_url", "https://typed/x", options) == ""


def test_expand_and_resolve(saved):
    assert expand_globals("id={{GLOBAL.payer_code}}; d={{ GLOBAL.days }}") == "id=A001; d=3"
    assert expand_globals("{{CUSTOM.fn(GLOBAL.payer_code, 2)}} {{VAR.x}}") == "{{CUSTOM.fn(A001, 2)}} {{VAR.x}}"
    assert expand_globals("GLOBAL.days outside braces") == "GLOBAL.days outside braces"
    assert expand_globals(None) is None
    assert resolve_expression("DATE_ADD(GLOBAL.days, YYYY)") == "DATE_ADD(3, YYYY)"
    assert resolve_expression("GLOBAL.payer_code", env="uat") == "B002"
    with pytest.raises(GlobalNotSetError):
        expand_globals("{{GLOBAL.nope}}")


# --- evaluators ----------------------------------------------------------------------------------------------------
def test_variable_processor_text(saved, monkeypatch):
    use_env(monkeypatch, "uat")
    vp = VariableProcessor()
    out = vp.process_variables("<a>{{GLOBAL.payer_code}}</a><b>{{CUSTOM.literal(GLOBAL.days)}}</b><c>{{VAR.p}}</c>",
                               {"Variable_Definitions": "p={{GLOBAL.payer_code}}"})
    assert out == "<a>B002</a><b>3</b><c>B002</c>"
    assert vp.process_all_variables("{{GLOBAL.nope}}").startswith("{ERROR: Global variable 'nope' is not set")


def test_variable_processor_declares_and_uses_its_own_environment(saved):
    vp = VariableProcessor()
    vp.globals_env = "uat"                                          # the Manual tab's picked URL
    assert vp.evaluate_variable_manual("VAR(p).GLOBAL.payer_code") == "B002"
    assert vp.evaluate_variable_manual("VAR.p") == "B002"
    assert len(vp.evaluate_variable_manual("DATE_ADD(GLOBAL.days, YYYY-MM-DD)")) == 10
    with pytest.raises(GlobalNotSetError):
        vp.evaluate_variable_manual("GLOBAL.stage_only")


def test_template_records(saved):
    records = [{"tag_name": "a", "tag_functions": ["GLOBAL.payer_code", "VAR(d).GLOBAL.days",
                                                   "CUSTOM.literal(GLOBAL.days)"],
                "tag_values": [], "tag_variables": []}]
    VariableProcessor().evaluate_variable(records, None)
    assert records[0]["tag_values"] == ["A001", "3", "3"]
    assert records[0]["tag_variables"] == ["", "d", ""]
    assert records[0]["tag_functions"][0] == "GLOBAL.payer_code"   # kept: the replace step matches on it


def test_json_template_and_test_data(saved, tmp_path, monkeypatch):
    use_env(monkeypatch, "uat")
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"payer": "{{GLOBAL.payer_code}}", "days": "x", "id": "1"}), encoding="utf-8")
    body, variables, _ = JsonTemplateBuilder().build(str(path), live_data="days={{GLOBAL.days}};id={json:{{GLOBAL.days}}}",
                                                     variables=None, request_name="t")
    assert body == {"payer": "B002", "days": "3", "id": 3}


def test_test_data_with_unknown_global_fails(saved, tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"days": "x"}), encoding="utf-8")
    with pytest.raises(Exception, match="Global variable 'nope' is not set"):
        JsonTemplateBuilder().build(str(path), live_data="days={{GLOBAL.nope}}", variables=None, request_name="t")


def test_db_params(saved, monkeypatch):
    use_env(monkeypatch, "uat")
    assert resolve_param("{{GLOBAL.payer_code}}-{{CUSTOM.literal(GLOBAL.days)}}") == "B002-3"
    with pytest.raises(DbParamError, match="param 'p': Global variable 'nope'"):
        resolve_param("{{GLOBAL.nope}}", where="param 'p'")


def test_objective_and_error_text(saved):
    text = ErrorTextProcessor("Payer {{GLOBAL.payer_code}} in {{CUSTOM.literal(GLOBAL.days)}} days", None)
    assert text.process_error_text() == "Payer A001 in 3 days"
    with pytest.raises(GlobalNotSetError):
        ErrorTextProcessor("{{GLOBAL.nope}}", None).process_error_text()
