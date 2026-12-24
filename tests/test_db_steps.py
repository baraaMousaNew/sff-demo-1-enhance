"""DB steps: query files (sql_templates/), their params filled from the chain, and COC chains that run them, with a
fake database (no JDBC, no network)."""
import pytest

from functions.custom_functions import shift_date
from tests.rest_fixtures import response
from tests.test_coc_transactions import COC_REF, run
from utils.db import connection, sql_templates as sql_templates_module
from utils.db.connection import DbNotConnected, connection_settings, db_client, set_db_client
from utils.db.params import DbParamError, resolve_param
from utils.db.sql_templates import SqlTemplateError, bind_placeholders, inline_values, load_sql_templates, \
    parse_sql_template, query_prefix
from utils.env_vars import EnvVar
from utils.request_mapper.request_mapper import DbStep, _coc_variable
from utils.request_mapper.request_mapper_context import do_requests
from utils.rest.registry import reset_rest_registry

SHIFT_VALIDITY_DATE = """-- Moves the COC's validity date back by two days.
-- param coc_ref       = {{VAR.coc_ref}}
-- param validity_date = {{CUSTOM.shift_date(PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate, -2)}}
-- expect_rows 1
UPDATE COC.Certificate
SET    ValidityDate = :validity_date
WHERE  COCReferenceNumber = :coc_ref;
"""
FIND_ACTION = """-- param coc_ref = {{VAR.coc_ref}}
-- expect_rows any
SELECT ID, ActionDate FROM COC.Action WHERE COCReferenceNumber = :coc_ref
"""
NEEDS_DAYS = """-- param coc_ref = {{VAR.coc_ref}}
-- param days =
UPDATE COC.Action SET ActionDate = DATEADD(dd, -:days, ActionDate) WHERE COCReferenceNumber = :coc_ref
"""
SHIFT_TWO_TABLES = """-- Moves the COC and its details back by :days.
-- param coc_ref = {{VAR.coc_ref}}
-- param days    = -30
-- expect_rows 1
UPDATE COC.Main
SET    ValidityDate = DATEADD(dd, :days, ValidityDate),
       Note = 'a; b'               -- a ';' in quotes or a comment; ends nothing
WHERE  ReferenceNumber = :coc_ref;

/* the details; second */
UPDATE COC.Details SET PolicyExpiryDate = DATEADD(dd, :days, PolicyExpiryDate) WHERE ReferenceNumber = :coc_ref;
"""
SHIFT_BY_DAYS = """-- param coc_ref       = {{VAR.coc_ref}}
-- param days          = -2
-- param validity_date = {{CUSTOM.shift_date(PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate, PARAM.days)}}
UPDATE COC.Certificate SET ValidityDate = :validity_date WHERE COCReferenceNumber = :coc_ref
"""


def enquiry(validity_date="2026-12-23"):
    return {"ResultCode": 0, "ResultDescription": "Success",
            "COCResults": [{"COCReferenceNumber": COC_REF, "COCResultCode": 0, "COCResultDescription": "Success",
                            "COCStatus": "ACTIVE", "PayablePenalty": 900, "ValidityDate": validity_date}]}


class FakeDb:
    def __init__(self, row_count=1, rows=None, error=None):
        self.calls, self.row_count, self.rows, self.error = [], row_count, rows or [], error

    def is_connected(self):
        return True

    def run(self, sql, params=None):
        self.calls.append((sql, list(params or [])))
        if self.error:
            raise RuntimeError(self.error)
        if self.rows:
            return {"columns": list(self.rows[0]), "rows": self.rows, "row_count": len(self.rows)}
        return {"columns": [], "rows": [], "row_count": self.row_count}

    def run_all(self, statements, check=None):
        results = []
        try:
            for number, (sql, params) in enumerate(statements, 1):
                result = self.run(sql, params)
                if check:
                    check(number, result)
                results.append(result)
        except Exception:
            self.rolled_back = True
            raise
        return results

    def disconnect(self):
        pass


@pytest.fixture(autouse=True)
def queries(tmp_path, monkeypatch):
    """sql_templates/ of these tests, and no connection unless a test gives one."""
    reset_rest_registry()
    (tmp_path / "coc").mkdir()
    (tmp_path / "coc" / "shift_validity_date.sql").write_text(SHIFT_VALIDITY_DATE, encoding="utf-8")
    (tmp_path / "find_action.sql").write_text(FIND_ACTION, encoding="utf-8")
    (tmp_path / "needs_days.sql").write_text(NEEDS_DAYS, encoding="utf-8")
    (tmp_path / "shift_by_days.sql").write_text(SHIFT_BY_DAYS, encoding="utf-8")
    (tmp_path / "shift_two_tables.sql").write_text(SHIFT_TWO_TABLES, encoding="utf-8")
    monkeypatch.setattr(sql_templates_module, "_templates", load_sql_templates(tmp_path))
    for name in ("IRIS_DB_HOST", "IRIS_DB_PORT", "IRIS_DB_NAMESPACE", "IRIS_DB_USER", "IRIS_DB_PASSWORD",
                 "IRIS_JDBC_JAR"):
        monkeypatch.delenv(name, raising=False)
    set_db_client(None)
    yield
    set_db_client(None)
    reset_rest_registry()


def use_db(db):
    set_db_client(db)
    return db


def enquiry_reply(validity_date="2026-12-23"):
    return lambda sender: response(200, enquiry(validity_date))


def all_labels(mapper):
    return [label for label, _ in mapper.template_flow]


def flow_value(mapper, label):
    return next(value for name, value in mapper.template_flow if name == label)


# ── Query files ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_query_file_gives_its_name_params_and_bound_sql(tmp_path):
    template = load_sql_templates(tmp_path)["shift validity date"]
    assert template.prefix == "DbShiftValidityDate"
    assert list(template.params) == ["coc_ref", "validity_date"]
    assert template.placeholders == ("validity_date", "coc_ref")
    assert "ValidityDate = ?" in template.sql and "COCReferenceNumber = ?" in template.sql
    assert ":" not in template.sql and not template.sql.endswith(";") and "--" not in template.sql
    assert template.expect_rows == "1" and template.rows_ok(1) and not template.rows_ok(0)


def test_placeholders_skip_quotes_comments_and_casts():
    sql, names = bind_placeholders("SELECT ':no', \"a:b\", x::int, '10:30' /* :no */ FROM t -- :no\n"
                                   "WHERE a = :one AND b = :two AND c = :one")
    assert names == ("one", "two", "one")
    assert sql.count("?") == 3 and "':no'" in sql and "x::int" in sql and "/* :no */" in sql and "-- :no" in sql


@pytest.mark.parametrize("text, error", [
    ("UPDATE t SET a = :a", "no '-- param' line for :a"),
    ("-- param a = 1\n-- param b = 2\nUPDATE t SET a = :a", "param b is used neither in the SQL"),
    ("-- param a = 1\n-- param A = 2\nUPDATE t SET a = :a", "declared twice"),
    ("-- param a = 1\n-- expect_rows some\nUPDATE t SET a = :a", "not a row count"),
    ("-- params a = 1\nUPDATE t SET a = 1", "write '-- param <name> = <value>'"),
    ("-- param a = 1\n", "no SQL statement"),
    ("-- param a = {{PARAM.b}}\nUPDATE t SET a = :a", "reads PARAM.b, which is not a param"),
    ("-- param a = {{PARAM.b}}\n-- param b = {{PARAM.c}}\n-- param c = x{{PARAM.b}}\nUPDATE t SET a = :a",
     "loop: b -> c -> b"),
])
def test_a_wrong_query_file_is_refused_when_loaded(text, error):
    with pytest.raises(SqlTemplateError, match=error):
        parse_sql_template(text, "x.sql")


def test_expect_rows_forms():
    for spec, ok, not_ok in (("any", (0, 9), ()), ("0", (0,), (1,)), (">=1", (1, 5), (0,)), (">0", (1,), (0,)),
                             ("<=2", (0, 2), (3,)), ("<3", (2,), (3,))):
        template = parse_sql_template(f"-- expect_rows {spec}\nDELETE FROM t", "x.sql")
        assert all(template.rows_ok(n) for n in ok) and not any(template.rows_ok(n) for n in not_ok), spec


def test_query_names_must_be_unique_across_folders(tmp_path):
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "find_action.sql").write_text(FIND_ACTION, encoding="utf-8")
    with pytest.raises(SqlTemplateError, match="Two query files are named 'find action'"):
        load_sql_templates(tmp_path)


def test_query_prefix():
    assert query_prefix("Shift_validity  date") == "DbShiftValidityDate"


# ── Param values ────────────────────────────────────────────────────────────────────────────────────────────────────

FLOW = [("RequestCoc", None), ("CocDetailsEnquiryResponse", enquiry())]
VARIABLES = [_coc_variable("coc_ref", COC_REF), _coc_variable("app_ref", "HSREC-2026-000001")]


def test_params_read_variables_responses_and_functions():
    assert resolve_param("{{VAR.coc_ref}}", VARIABLES, FLOW) == COC_REF
    assert resolve_param("{{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate}}", VARIABLES,
                         FLOW) == "2026-12-23"
    assert resolve_param("{{CUSTOM.shift_date(PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate, "
                         "-2)}}", VARIABLES, FLOW) == "2026-12-21"
    assert resolve_param("ref-{{VAR.coc_ref}}-{{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].PayablePenalty}}",
                         VARIABLES, FLOW) == f"ref-{COC_REF}-900"
    assert resolve_param("2026-01-01", VARIABLES, FLOW) == "2026-01-01"


@pytest.mark.parametrize("value, error", [
    ("{{VAR.nope}}", "no chain variable 'nope'.*coc_ref, app_ref"),
    ("{{PRE_TEMPLATE.CocSubmittedResponse.ResultCode}}", "Cannot find step 'CocSubmittedResponse'"),
    ("{{CUSTOM.no_such_function()}}", "no function 'no_such_function'"),
    ("{{CUSTOM.shift_date(not a date, 1)}}", "is not a YYYY-MM-DD"),
    ("{{coc_ref}}", "cannot read"),
])
def test_a_param_that_cannot_be_filled_says_why(value, error):
    with pytest.raises(DbParamError, match=error):
        resolve_param(value, VARIABLES, FLOW, where="p")


def test_shift_date_keeps_the_format():
    assert shift_date("2026-12-23", "-2") == "2026-12-21"
    assert shift_date("2026-03-01", -1) == "2026-02-28"
    assert shift_date("23/12/2026 10:30", "3") == "26/12/2026 10:30"
    assert shift_date("2026-12-23T10:30:00.123Z", "-2") == "2026-12-21T10:30:00.123Z"
    assert shift_date("2026-12-23T23:30:00+04:00", "1") == "2026-12-24T23:30:00+04:00"


# ── Connection ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_no_connection_settings_means_no_connection(monkeypatch):
    assert connection_settings() is None
    with pytest.raises(DbNotConnected, match="Connect on the Database tab"):
        db_client()
    connection.publish_connection("host", 1972, "NS", "user", "secret")
    assert connection_settings()["namespace"] == "NS"
    assert connection.describe_connection() == "user@host:1972/NS"
    connection.clear_connection()
    assert connection_settings() is None


def test_an_undefined_pipeline_variable_is_no_setting(monkeypatch):
    for name in ("IRIS_DB_HOST", "IRIS_DB_NAMESPACE", "IRIS_DB_USER", "IRIS_DB_PASSWORD"):
        monkeypatch.setenv(name, f"$({name})")
    assert connection_settings() is None


# ── COC chains with DB steps ────────────────────────────────────────────────────────────────────────────────────────

def test_a_db_step_reads_the_enquiry_and_updates_the_coc(monkeypatch):
    db = use_db(FakeDb(row_count=1))
    mapper, sent, _, _ = run("coc details enquiry (submitted > details enquiry > db shift validity date)", monkeypatch,
                             rest_reply=enquiry_reply("2026-12-23"))
    assert len(db.calls) == 1
    sql, params = db.calls[0]
    assert sql.startswith("UPDATE COC.Certificate") and params == ["2026-12-21", COC_REF]
    assert all_labels(mapper) == ["PersonRegister", "RequestCoc", "CocSubmitted", "CocSubmittedResponse",
                                  "CocDetailsEnquiry", "CocDetailsEnquiryResponse", "DbShiftValidityDate",
                                  "DbShiftValidityDateResponse", "CocDetailsEnquiry[2]"]
    assert flow_value(mapper, "DbShiftValidityDate")["params"] == {"coc_ref": COC_REF, "validity_date": "2026-12-21"}
    assert flow_value(mapper, "DbShiftValidityDateResponse")["row_count"] == 1
    assert len(sent) == 5                                     # the DB step sends no request


def test_the_precondition_overrides_a_param(monkeypatch):
    db = use_db(FakeDb())
    run("coc details enquiry (submitted > details enquiry > db shift validity date)", monkeypatch,
        rest_reply=enquiry_reply(),
        preconditions="DbShiftValidityDate.validity_date={{CUSTOM.shift_date(PRE_TEMPLATE.CocDetailsEnquiryResponse."
                      "COCResults[1].ValidityDate, -30)}}")
    assert db.calls[0][1] == ["2026-11-23", COC_REF]


def test_a_param_without_a_default_must_be_given(monkeypatch):
    use_db(FakeDb())
    with pytest.raises(Exception, match=r"needs param 'days'.*DbNeedsDays.days=<value>"):
        run("coc details enquiry (submitted > db needs days)", monkeypatch)
    db = use_db(FakeDb())
    run("coc details enquiry (submitted > db needs days)", monkeypatch, preconditions="DbNeedsDays.days=5")
    assert db.calls[0][1] == ["5", COC_REF]


def test_an_unknown_param_in_the_precondition_is_refused(monkeypatch):
    use_db(FakeDb())
    with pytest.raises(Exception, match="'validity' is not a param of DB query 'shift validity date'"):
        run("coc details enquiry (details enquiry > db shift validity date)", monkeypatch, rest_reply=enquiry_reply(),
            preconditions="DbShiftValidityDate.validity=2026-01-01")


def test_a_query_that_matches_no_row_fails_the_step(monkeypatch):
    use_db(FakeDb(row_count=0))
    with pytest.raises(AssertionError, match=r"affected or returned 0 row\(s\); expected 1"):
        run("coc details enquiry (details enquiry > db shift validity date)", monkeypatch, rest_reply=enquiry_reply())


def test_a_db_step_that_may_fail_does_not_stop_the_chain(monkeypatch):
    use_db(FakeDb(error="table not found"))
    mapper, *_ = run("coc details enquiry (details enquiry > db shift validity date!)", monkeypatch,
                     rest_reply=enquiry_reply())
    assert flow_value(mapper, "DbShiftValidityDateResponse")["error"] == "table not found"
    use_db(FakeDb(error="table not found"))
    with pytest.raises(Exception, match="DB query 'shift validity date' failed: table not found"):
        run("coc details enquiry (details enquiry > db shift validity date)", monkeypatch, rest_reply=enquiry_reply())


def test_a_select_result_feeds_later_steps(monkeypatch):
    db = use_db(FakeDb(rows=[{"ID": 41, "ActionDate": "2026-12-01"}]))
    mapper, *_ = run("coc details enquiry (db find action > details enquiry)", monkeypatch, rest_reply=enquiry_reply())
    assert db.calls[0][1] == [COC_REF]
    assert resolve_param("{{PRE_TEMPLATE.DbFindActionResponse.rows[1].ID}}", None, mapper.template_flow) == "41"


def test_a_repeated_db_step_takes_its_occurrence(monkeypatch):
    db = use_db(FakeDb())
    run("coc details enquiry (details enquiry > db needs days > db needs days)", monkeypatch,
        rest_reply=enquiry_reply(), preconditions="DbNeedsDays.days=1;DbNeedsDays[2].days=2")
    assert [params for _, params in db.calls] == [["1", COC_REF], ["2", COC_REF]]


def test_single_api_runs_no_db_step(monkeypatch):
    db = use_db(FakeDb())
    run("coc details enquiry (details enquiry > db shift validity date)", monkeypatch, sequence="single_api",
        live_data=f"References[1].ReferenceValue={COC_REF}", preconditions="DbShiftValidityDate.validity_date=2026-01-01")
    assert db.calls == []


def test_a_run_without_a_connection_says_to_connect(monkeypatch):
    with pytest.raises(DbNotConnected, match="Connect on the Database tab"):
        run("coc details enquiry (details enquiry > db shift validity date)", monkeypatch, rest_reply=enquiry_reply())


def test_an_unknown_query_is_refused_when_the_name_is_read():
    with pytest.raises(SqlTemplateError, match="Unknown DB query 'shift dates'.*shift validity date"):
        do_requests("coc details enquiry (db shift dates)", None)


def test_db_steps_are_chain_steps():
    mapper = do_requests("coc paid (approved > db shift validity date!)", None)
    steps = mapper.chain()
    db_steps = [step for step in steps if isinstance(step, DbStep)]
    assert [(s.request_name, s.prefix, s.may_fail) for s in db_steps] == [("shift validity date",
                                                                          "DbShiftValidityDate", True)]
    # the paid step still gets its details enquiry right before it, after the DB step
    assert [s.prefix for s in steps][-2:] == ["DbShiftValidityDate", "CocDetailsEnquiry"]


# ── Several statements in one file ──────────────────────────────────────────────────────────────────────────────────

def test_a_file_can_hold_several_statements(tmp_path):
    template = load_sql_templates(tmp_path)["shift two tables"]
    assert [names for _, names in template.statements] == [("days", "coc_ref"), ("days", "coc_ref")]
    first, second = (sql for sql, _ in template.statements)
    assert first.startswith("UPDATE COC.Main") and "'a; b'" in first and first.endswith("ReferenceNumber = ?")
    assert second.startswith("/* the details; second */") and second.endswith("ReferenceNumber = ?")
    assert template.description == "Moves the COC and its details back by :days."


def test_several_statements_run_together(monkeypatch):
    db = use_db(FakeDb(row_count=1))
    mapper, *_ = run("coc details enquiry (submitted > db shift two tables)", monkeypatch)
    assert [("COC.Details" in sql, params) for sql, params in db.calls] == [(False, ["-30", COC_REF]),
                                                                            (True, ["-30", COC_REF])]
    response = flow_value(mapper, "DbShiftTwoTablesResponse")
    assert response["row_count"] == 1 and [s["row_count"] for s in response["statements"]] == [1, 1]


def test_a_statement_with_the_wrong_row_count_rolls_back_all(monkeypatch):
    db = use_db(FakeDb(row_count=0))
    with pytest.raises(AssertionError, match=r"\(statement 1 of 2\) affected or returned 0 row\(s\); expected 1.*"
                                             r"Nothing was committed"):
        run("coc details enquiry (submitted > db shift two tables)", monkeypatch)
    assert len(db.calls) == 1 and db.rolled_back


# ── PARAM: a param that reads another ───────────────────────────────────────────────────────────────────────────────

def test_a_param_used_only_by_another_param_is_used(tmp_path):
    template = load_sql_templates(tmp_path)["shift by days"]
    assert list(template.params) == ["coc_ref", "days", "validity_date"]
    assert template.placeholders == ("validity_date", "coc_ref")


def test_param_reads_another_param_with_its_default_or_the_rows_value(monkeypatch):
    db = use_db(FakeDb())
    mapper, *_ = run("coc details enquiry (details enquiry > db shift by days)", monkeypatch,
                     rest_reply=enquiry_reply("2026-12-23"))
    assert db.calls[0][1] == ["2026-12-21", COC_REF]
    assert flow_value(mapper, "DbShiftByDays")["params"] == {"coc_ref": COC_REF, "days": "-2",
                                                            "validity_date": "2026-12-21"}
    db = use_db(FakeDb())
    run("coc details enquiry (details enquiry > db shift by days)", monkeypatch, rest_reply=enquiry_reply("2026-12-23"),
        preconditions="DbShiftByDays.days=-3")
    assert db.calls[0][1] == ["2026-12-20", COC_REF]


def test_an_override_can_read_params_too_but_not_in_a_loop(monkeypatch):
    db = use_db(FakeDb())
    run("coc details enquiry (submitted > db needs days)", monkeypatch, preconditions="DbNeedsDays.days=1{{PARAM.coc_ref}}")
    assert db.calls[0][1] == [f"1{COC_REF}", COC_REF]
    use_db(FakeDb())
    with pytest.raises(Exception, match="loop: days -> validity_date -> days"):
        run("coc details enquiry (details enquiry > db shift by days)", monkeypatch, rest_reply=enquiry_reply(),
            preconditions="DbShiftByDays.days={{PARAM.validity_date}}")
    with pytest.raises(Exception, match="no param 'nope'"):
        run("coc details enquiry (submitted > db needs days)", monkeypatch, preconditions="DbNeedsDays.days={{PARAM.nope}}")


def test_param_outside_a_db_query_is_refused():
    with pytest.raises(DbParamError, match="only in the params of a DB query"):
        resolve_param("{{PARAM.days}}", VARIABLES, FLOW)


# ── Help tab: the list of queries ───────────────────────────────────────────────────────────────────────────────────

def test_the_comments_above_the_sql_are_the_description(tmp_path):
    assert load_sql_templates(tmp_path)["shift validity date"].description == \
        "Moves the COC's validity date back by two days."
    assert load_sql_templates(tmp_path)["find action"].description == ""


def test_the_help_page_lists_every_query_file(tmp_path, monkeypatch):
    from gui.help_pages import db_queries
    monkeypatch.setattr(db_queries, "project_file", lambda relative: tmp_path)
    rows, problem = db_queries.query_rows()
    assert problem is None
    assert [row[0] for row in rows] == ["db find action", "db needs days", "db shift by days",
                                        "db shift two tables", "db shift validity date"]
    needs_days = rows[1]
    assert needs_days[2] == "coc_ref = {{VAR.coc_ref}}\ndays = (the test case gives it)" and needs_days[3] == ">=1"
    (tmp_path / "broken.sql").write_text("UPDATE t SET a = :a", encoding="utf-8")
    rows, problem = db_queries.query_rows()
    assert rows == [] and "broken.sql" in problem


# ── Report: the SQL with its values, ready to run ───────────────────────────────────────────────────────────────────

def test_inline_values_quotes_each_value_in_place_of_its_question_mark():
    sql, _ = bind_placeholders("UPDATE t SET a = :a, note = '?' /* ? */ WHERE b = :b AND c = :c -- ?")
    assert inline_values(sql, ["2026-12-21", "O'Brien", None]) == \
        "UPDATE t SET a = '2026-12-21', note = '?' /* ? */ WHERE b = 'O''Brien' AND c = NULL -- ?"
    with pytest.raises(SqlTemplateError, match="2 '\\?' for 3 value"):
        inline_values("SELECT ? , ?", [1, 2, 3])
    with pytest.raises(SqlTemplateError, match="more '\\?' than the 1"):
        inline_values("SELECT ?, ?", [1])


def test_the_report_has_the_sql_ready_to_run(monkeypatch):
    import utils.request_mapper.request_mapper as request_mapper
    attached = {}
    real_attach = request_mapper.allure.attach
    monkeypatch.setattr(request_mapper.allure, "attach",
                        lambda body, name=None, **kw: attached.__setitem__(name, body) or real_attach(body, name=name, **kw))
    use_db(FakeDb())
    run("coc details enquiry (details enquiry > db shift by days)", monkeypatch, rest_reply=enquiry_reply("2026-12-23"),
        preconditions="DbShiftByDays.days=-3")
    ready = attached["SQL (ready to run)"]
    assert ready.splitlines()[-1] == (f"UPDATE COC.Certificate SET ValidityDate = '2026-12-20' "
                                      f"WHERE COCReferenceNumber = '{COC_REF}'")
    assert "secret" not in ready and "?" not in ready.splitlines()[-1]


def test_the_built_app_lists_the_queries_beside_the_exe(tmp_path, monkeypatch):
    from gui.help_pages import db_queries
    (tmp_path / "sql_templates").mkdir()
    (tmp_path / "sql_templates" / "added_on_server.sql").write_text("-- expect_rows any\nSELECT 1", encoding="utf-8")
    monkeypatch.setattr(db_queries.sys, "frozen", True, raising=False)
    monkeypatch.setattr(db_queries.sys, "executable", str(tmp_path / "SFF-Demo.exe"))
    assert db_queries.queries_folder() == (tmp_path / "sql_templates").resolve()
    assert [row[0] for row in db_queries.query_rows()[0]] == ["db added on server"]


def test_skip_the_automatic_enquiry_after_a_db_step(monkeypatch):
    use_db(FakeDb())
    enquiries = []

    def reply(sender):
        if sender.path.endswith("details-enquiry"):
            enquiries.append(sender)
            body = enquiry()
            body["COCResults"][0]["PayablePenalty"] = 100 * len(enquiries)
            return response(200, body)
        return response(200, enquiry())

    mapper, _, body, _ = run("coc paid (details enquiry > submitted > db shift validity date > details enquiry > "
                             "approved > db shift validity date)", monkeypatch, rest_reply=reply,
                             live_data="Chain.Skip=CocDetailsEnquiry[3]")
    requests = [label for label in all_labels(mapper) if not label.split("[")[0].endswith("Response")]
    assert requests == ["PersonRegister", "RequestCoc", "CocDetailsEnquiry", "CocSubmitted", "DbShiftValidityDate",
                        "CocDetailsEnquiry[2]", "CocApproved", "DbShiftValidityDate[2]", "CocPaid"]
    assert len(enquiries) == 2
    assert body["COCs"][0]["Payment"]["PaidAmount"] == 200     # the last enquiry that ran: before the second shift


def test_a_skipped_db_step_runs_no_query_and_keeps_the_numbering(monkeypatch):
    db = use_db(FakeDb())
    mapper, *_ = run("coc details enquiry (details enquiry > db needs days > db needs days)", monkeypatch,
                     rest_reply=enquiry_reply(), preconditions="DbNeedsDays[2].days=2",
                     live_data="Chain.Skip=DbNeedsDays")
    assert [params for _, params in db.calls] == [["2", COC_REF]]
    assert "DbNeedsDays[2]" in all_labels(mapper) and "DbNeedsDaysResponse[2]" in all_labels(mapper)
    assert "DbNeedsDays" not in all_labels(mapper)


def test_a_db_param_can_be_a_formula(tmp_path, monkeypatch):
    (tmp_path / "coc" / "shift_by_formula.sql").write_text(
        "-- param coc_ref = {{VAR.coc_ref}}\n"
        "-- param days    = 10\n"
        "-- param amount  = {{CUSTOM.calc_amount(PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].PayablePenalty"
        " - PARAM.days * 2.5, decimals=1)}}\n"
        "UPDATE COC.Certificate SET Penalty = :amount WHERE COCReferenceNumber = :coc_ref\n", encoding="utf-8")
    monkeypatch.setattr(sql_templates_module, "_templates", load_sql_templates(tmp_path))
    db = use_db(FakeDb())
    run("coc details enquiry (details enquiry > db shift by formula)", monkeypatch, rest_reply=enquiry_reply())
    assert db.calls[0][1] == ["875.0", COC_REF]                  # 900 - 10 x 2.5
    db = use_db(FakeDb())
    run("coc details enquiry (details enquiry > db shift by formula)", monkeypatch, rest_reply=enquiry_reply(),
        preconditions="DbShiftByFormula.days=-4")
    assert db.calls[0][1] == ["910.0", COC_REF]                  # 900 - (-4) x 2.5
