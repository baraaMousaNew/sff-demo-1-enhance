"""Help page: DB queries in COC chains (sql_templates/, utils/db/). The list of queries is read from sql_templates/
when the app starts: the same folder test runs read, so it shows the files that are there."""
import sys
from pathlib import Path

from gui.help_render import cards, code, link, note, pairs, project_file, steps, table, text


def queries_folder():
    """The sql_templates/ that test runs read. In the built app that is the folder next to SFF-Demo.exe (runs start
    there), not the copy packed into the exe at build time, so a query file added on a server shows here too."""
    if getattr(sys, "frozen", False):
        beside_exe = Path(sys.executable).resolve().parent / "sql_templates"
        if beside_exe.is_dir():
            return beside_exe
    return project_file("sql_templates")


def query_rows():
    """One row per query file: how a chain names it, its params with their defaults, and its row check."""
    folder = queries_folder()
    if folder is None:
        return [], "The sql_templates/ folder is missing."
    try:
        from utils.db.sql_templates import load_sql_templates
        templates = load_sql_templates(folder)
    except Exception as e:                       # a broken file: say which, rather than hide the page
        return [], f"A query file cannot be read: {e}"
    rows = []
    for template in sorted(templates.values(), key=lambda t: t.name):
        params = "\n".join(f"{name} = {value or '(the test case gives it)'}" for name, value in template.params.items())
        rows.append((f"db {template.name}", template.description or "", params or "none", template.expect_rows))
    return rows, None


def _queries_blocks():
    rows, problem = query_rows()
    if problem:
        return [note(problem, kind="warn")]
    if not rows:
        return [note("There is no query file yet. Add one to `sql_templates/` (see Writing a query file below) and "
                     "restart the app.")]
    return [table(("Write in the chain", "Does", "Params (defaults)", "Rows"), rows, weights=(3, 4, 5, 1),
                  code_cols=(0, 2))]


PAGE = {
    "id": "db_queries",
    "title": "DB queries",
    "group": "Writing test cases",
    "hint": "Change the database mid-chain",
    "intro": "Some COC cases need the database changed between two requests, for example a validity date moved back "
             "before the next enquiry. A DB step runs one SQL query, kept in a file under `sql_templates/`, as a "
             "step of the chain. It takes its values from the chain so far: variables, and the requests and "
             "responses of the steps before it.",
    "sections": [
        {
            "title": "Before you run",
            "lead": "Test runs open their own database connection, with the settings of the Database tab.",
            "blocks": [
                steps([
                    ("Connect on the Database tab", "Use the server and login of the environment you are testing. "
                                                    "The tab says when it is connected."),
                    ("Start the run", "Every run started while the tab is connected uses that connection for its DB "
                                      "steps. Disconnecting stops it for the runs started afterwards."),
                    ("A row with no connection fails", "It says \"Connect on the Database tab, then start the run "
                                                       "again\". Rows without DB steps never need a connection."),
                ]),
                note("DB steps run in full scenario only. Single API sends just the request under test and skips "
                     "them (their Precondition entries are still accepted)."),
                text("The JDBC driver `intersystems-jdbc-<version>.jar` goes in the `drivers/` folder next to the "
                     "app. Java must be installed on the machine."),
            ],
        },
        {
            "title": "Write it in a test case",
            "lead": "A DB step is a bracketed step of a COC transaction name, like `submitted` or `details "
                    "enquiry`: `db` followed by the query's file name, with spaces or underscores.",
            "blocks": [
                pairs([
                    ("coc details enquiry (submitted > details enquiry > db shift validity date)",
                     "Enquire, move the validity date back, then enquire again and check the result."),
                    ("coc paid (approved > db shift validity date)",
                     "A details enquiry still comes right before the paid step, after the DB step."),
                    ("coc details enquiry (details enquiry > db shift validity date!)",
                     "`!`: the step may fail (no row, or an SQL error) without stopping the chain."),
                    ("coc details enquiry (db find action > details enquiry > db shift validity date)",
                     "Any number of DB steps, anywhere in the brackets."),
                ], label="Transaction type examples"),
                table(("Precondition", "Does"), [
                    ("DbShiftValidityDate.days=-3", "Gives the param `days` of `db shift validity date` for this "
                                                    "row. The prefix is `Db` plus the query name in CamelCase."),
                    ("DbShiftValidityDate.validity_date=2026-01-01", "Replaces a param's value, here a computed one, "
                                                                     "with a fixed date."),
                    ("DbShiftValidityDate[2].days=-5", "The second `db shift validity date` of the chain."),
                ], weights=(4, 5)),
                text("An entry that names no param of the query fails the row and lists the query's params."),
            ],
        },
        {
            "title": "Queries you can use",
            "lead": "Every file in `sql_templates/` when the app started (next to `SFF-Demo.exe` in the built "
                    "app). Run them as `db <name>`. Restart the app to see a file you just added.",
            "blocks": _queries_blocks(),
        },
        {
            "title": "Writing a query file",
            "lead": "One query per `.sql` file under `sql_templates/`. Subfolders (`coc/`) only group files, so file "
                    "names must be unique across all of them. The file name is the query's name: "
                    "`shift_validity_date.sql` is `db shift validity date`.",
            "blocks": [
                code("-- Moves the COC's validity date by days (default two back) from the date the\n"
                     "-- details enquiry returned.\n"
                     "-- param coc_ref       = {{VAR.coc_ref}}\n"
                     "-- param days          = -2\n"
                     "-- param validity_date = {{CUSTOM.shift_date(PRE_TEMPLATE.CocDetailsEnquiryResponse."
                     "COCResults[1].ValidityDate, PARAM.days)}}\n"
                     "-- expect_rows 1\n"
                     "UPDATE <Schema>.<Table>\n"
                     "SET    ValidityDate = :validity_date\n"
                     "WHERE  COCReferenceNumber = :coc_ref",
                     label="sql_templates/coc/shift_validity_date.sql"),
                table(("Line", "Means"), [
                    ("-- param <name> = <value>", "A param and its default value. Leave the value empty to make "
                                                  "every test case give it."),
                    (":<name>", "Where a param goes in the SQL. It is sent as a bound parameter, never pasted into "
                                "the SQL text, so quotes and dates cannot break the statement."),
                    ("-- expect_rows 1", "The rows the statement must change (UPDATE, INSERT, DELETE) or return "
                                         "(SELECT): `1`, `0`, `>=1`, `>0`, `<=5`, `<3` or `any`. Default `>=1`, so "
                                         "a query that matches nothing fails the step instead of passing."),
                    (";", "Ends a statement. A file can hold several statements that make one change together. "
                          "They run in order in one transaction and `expect_rows` checks each: if one fails or "
                          "changes the wrong number of rows, none of them is committed."),
                    ("-- any other text", "A comment. The comments above the SQL are the query's description in "
                                          "the list above."),
                ], weights=(3, 6)),
                note("A file with a placeholder that has no param, a param used nowhere, a misspelt `-- param` line, "
                     "a bad `expect_rows` or params that read each other in a loop is refused when the run starts, "
                     "with the file and line.", kind="warn"),
            ],
        },
        {
            "title": "Param values",
            "lead": "A value is text, `{{...}}` expressions, or both. They are the same expressions as in the "
                    "Objective lines, plus `PARAM.`.",
            "blocks": [
                table(("Value", "Reads"), [
                    ("2026-01-01", "The text itself."),
                    ("{{VAR.coc_ref}}", "A chain variable: `coc_ref`, `emirates_id`, `app_ref`, `case_ref`, "
                                        "`payable_penalty`."),
                    ("{{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate}}",
                     "A field of an earlier step: its request as `<Step>`, its response as `<Step>Response`. Paths "
                     "count from 1."),
                    ("{{PARAM.days}}", "Another param of the same query, after the row's override. The order of the "
                                       "`-- param` lines does not matter."),
                    ("{{CUSTOM.shift_date(PRE_TEMPLATE.X.ValidityDate, PARAM.days)}}",
                     "A custom function. Its arguments can be `VAR.`, `PRE_TEMPLATE.` and `PARAM.` values."),
                    ("{{DATE_ADD(-2, YYYY-MM-DD)}}", "A built-in function."),
                ], weights=(5, 5)),
                cards([
                    ("shift_date(date, days)", "Moves a given date (not today) and keeps its format: `2026-12-23` "
                                               "with -2 gives `2026-12-21`. Also reads DD/MM/YYYY and dates with a "
                                               "time."),
                    ("Values are sent as text", "The database converts them to the column's type. If a column "
                                                "refuses one, convert it in the SQL: `CAST(:days AS INTEGER)`, "
                                                "`CAST(:validity_date AS DATE)`."),
                ]),
                link("See every custom function", "functions"),
            ],
        },
        {
            "title": "Results and the report",
            "lead": "Each DB step is kept in the chain, so later steps and the Objective can read it.",
            "blocks": [
                table(("Read", "Gives"), [
                    ("{{PRE_TEMPLATE.DbShiftValidityDateResponse.row_count}}", "The rows changed or returned."),
                    ("{{PRE_TEMPLATE.DbFindActionResponse.rows[1].ID}}", "A column of a SELECT's first row."),
                    ("{{PRE_TEMPLATE.DbShiftValidityDate.params.validity_date}}", "The value a param was run with."),
                ], weights=(5, 3)),
                table(("Allure attachment", "Holds"), [
                    ("SQL", "The query file, the connection (without its password), the statement as sent, with "
                            "`?`, and every param's value."),
                    ("SQL (ready to run)", "The statement with the values written in, to read or to paste into the "
                                           "Database tab and run again. The run itself sent them as bound "
                                           "parameters."),
                    ("DB result", "The row count, and the rows of a SELECT (or the error of a step marked `!`)."),
                ], weights=(2, 5)),
                text("Each DB step is an Allure step `Run DB query: <name>`."),
            ],
        },
        {
            "title": "In CI",
            "lead": "The pipeline gives the connection through variables instead of the Database tab.",
            "blocks": [
                table(("Variable", "Value"), [
                    ("IRIS_DB_HOST", "The IRIS server. Required."),
                    ("IRIS_DB_NAMESPACE", "e.g. HIBDB. Required."),
                    ("IRIS_DB_USER", "Required."),
                    ("IRIS_DB_PASSWORD", "Required. Keep it a secret variable."),
                    ("IRIS_DB_PORT", "Default 1972."),
                    ("IRIS_JDBC_JAR", "Default: the newest `drivers/intersystems-jdbc*.jar`."),
                ], weights=(2, 4)),
                text("`azure-pipelines.yml` reads them from the `soap-test-secrets` variable group. The agent must "
                     "reach the IRIS server and have Java, so DB cases need a self-hosted agent on one of those "
                     "servers."),
                link("CI/CD integration", "cicd"),
            ],
        },
        {
            "title": "When a DB step fails",
            "blocks": [
                table(("Message", "What to do"), [
                    ("Connect on the Database tab, then start the run again",
                     "The run had no connection. Connect, then start the run again."),
                    ("affected or returned 0 row(s); expected 1",
                     "The query matched nothing. Check the params in the SQL attachment, e.g. the COC reference."),
                    ("needs param 'days'", "The file gives no value: add `DbShiftValidityDate.days=<value>` to the "
                                           "Precondition."),
                    ("'x' is not a param of DB query", "A Precondition entry names a param the file does not have."),
                    ("Unknown DB query", "No file has that name. The message lists the queries there are."),
                    ("Cannot find step 'CocDetailsEnquiryResponse'",
                     "A PRE_TEMPLATE value reads a step that has not run yet: move the DB step after it."),
                    ("JDBC JAR not found", "Put `intersystems-jdbc-<version>.jar` in `drivers/`, or pick it on the "
                                           "Database tab."),
                ], weights=(4, 5)),
            ],
        },
    ],
}
