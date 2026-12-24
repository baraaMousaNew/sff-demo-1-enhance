# DB steps in COC chains

Some COC cases need the database changed between two requests. For example, a COC's validity date is moved back two
days, and the next enquiry shows the result. A **DB step** runs one SQL query, kept in a file, as a step of the chain.
It reads its values from the chain so far: variables, and the earlier steps' requests and responses.

## Scope

- **COC chains only.** A COC test case lists its steps in the transaction name, so a DB step goes there. The other
  transactions have steps fixed in code and take no DB steps for now. The engine part (`DbStep`, run by
  `ChainMapper.do_request`) is shared, so any chain could add DB steps later.
- **Full scenario only.** Single API sends only the request under test and runs no DB step. Their Precondition
  entries are accepted there, like those of the other steps.
- **GUI and CI.** Both give the run its connection the same way (see [Connection](#connection)).

## Writing it in a test case

```
Transaction Type: coc details enquiry (submitted > details enquiry > db shift validity date)
Precondition:     DbShiftValidityDate.days=-3
```

- `db <query>` is a bracketed step, like `submitted` or `details enquiry`. `<query>` is the name of a file in
  `sql_templates/`, with spaces or underscores. `db <query>!` may fail.
- Its Precondition prefix is `Db` followed by the query name in CamelCase. A repeated step takes `[n]`
  (`DbShiftValidityDate[2].days=5`). An entry that names no param of the query fails the row.
- The steps of a paid chain still apply: a details enquiry goes right before the first paid step, also when a DB step
  comes before it.

## Query files

One query per `.sql` file under `sql_templates/`. Subfolders are only for grouping, and file names must be unique
across them. See `sql_templates/README.md` for the full syntax.

```sql
-- param coc_ref       = {{VAR.coc_ref}}
-- param days          = -2
-- param validity_date = {{CUSTOM.shift_date(PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate, PARAM.days)}}
-- expect_rows 1
UPDATE <Schema>.<Table>
SET    ValidityDate = :validity_date
WHERE  COCReferenceNumber = :coc_ref
```

| Part | Meaning |
|---|---|
| `-- param <name> = <value>` | A param and its default value. An empty value must be given by the test case. A param must be used in the SQL or by another param (`{{PARAM.<name>}}`). |
| `:<name>` | Sent as a bound `?` parameter. The value is never pasted into the SQL, so quotes, dates and injected SQL can't break the statement. |
| `-- expect_rows <n>` | `1`, `0`, `>=1`, `>0`, `<=5`, `<3`, `any`. It counts rows changed (UPDATE, INSERT, DELETE) or returned (SELECT). Default `>=1`: a query that matches nothing fails instead of passing silently. |
| other `--` lines | Comments. |
| `;` | Ends a statement. A file can hold several statements that make one change together. They run in order in one transaction, `expect_rows` checks each, and a failure or a wrong row count commits none of them. The response is the last statement's result, with all of them in `statements`. |

When the files are loaded, it is an error to have a placeholder with no param, a param the SQL doesn't use, a
misspelt directive, a bad `expect_rows`, a `PARAM.` reference to no param, params that read each other in a loop, or two
files with the same name. A test case naming an unknown query fails when
its name is read, and the error lists the known queries.

### Param values

Param values use the same expressions as the Objective lines:

| Value | Reads |
|---|---|
| `2026-01-01` | The text itself. |
| `{{VAR.coc_ref}}` | A chain variable: `emirates_id`, `coc_ref`, `app_ref`, `case_ref`, `payable_penalty`. |
| `{{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate}}` | A field of an earlier step's request (`<Prefix>`) or response (`<Prefix>Response`), with 1-based `[n]`. |
| `{{PARAM.days}}` | Another param of the same query, after the test case's override. The order of the `-- param` lines doesn't matter. |
| `{{CUSTOM.shift_date(PRE_TEMPLATE.X.ValidityDate, PARAM.days)}}` | A function of `functions/custom_functions.py`. Arguments can be `VAR.`, `PRE_TEMPLATE.` or `PARAM.` values. |
| `{{DATE_ADD(-2, YYYY-MM-DD)}}` | A built-in function. |

`shift_date(date, days)` is new. It moves a given date, not today, and keeps its format: `2026-12-23` gives
`2026-12-21`, and `23/12/2026 10:30` and `2026-12-23T10:30:00Z` keep their forms too.

Values are sent as text, and IRIS converts them to the column's type. If a column needs another form, a SQL function
can convert it (`CAST(:x AS DATE)`). A pure shift can also be done in SQL alone:
`SET ValidityDate = DATEADD(dd, -2, ValidityDate)`.

### What a DB step records

| Label | Holds |
|---|---|
| `Db<Query>` | `{"sql": ..., "params": {name: value}}`, the query as run |
| `Db<Query>Response` | `{"row_count": n, "columns": [...], "rows": [{column: value}], "error"?: ..., "statements"?: [...]}` (`statements` only for a file with several) |

Later params and Objective lines read them with `PRE_TEMPLATE`, e.g. `{{PRE_TEMPLATE.DbFindActionResponse.rows[1].ID}}`.
The Allure step `Run DB query: <name>` has three attachments:

- **SQL:** the file, the connection, the statement with `?`, and each param's value.
- **SQL (ready to run):** the statement with the values written in as quoted text (`NULL` for none). It's for reading,
  or for pasting into the Database tab to run again. The run itself always binds the values.
- **DB result:** the result above.

The password never appears.

## Connection

Test runs are separate pytest processes, so they can't use the connection the Database tab opened.

1. Once the Database tab connects, it puts its settings in the GUI process's environment
   (`utils/db/connection.py: publish_connection`). Disconnecting removes them.
2. Every run started from the GUI inherits them. The Batch and Assertion tabs inherit `os.environ`, and the E2E tab
   copies it.
3. The run opens its own connection on its first DB step (`db_client()`). All test cases of the process share it, and
   it closes when the process exits.
4. A row with a DB step and no connection fails with "Connect on the Database tab, then start the run again". Rows
   without DB steps never need a connection.

| Variable | |
|---|---|
| `IRIS_DB_HOST`, `IRIS_DB_NAMESPACE`, `IRIS_DB_USER`, `IRIS_DB_PASSWORD` | required |
| `IRIS_DB_PORT` | default 1972 |
| `IRIS_JDBC_JAR` | default: the newest `drivers/intersystems-jdbc*.jar` |

**CI.** `azure-pipelines.yml` passes the variables from the `soap-test-secrets` group. Keep the password a secret
variable. An undefined pipeline variable reaches the step as `$(NAME)`, and that counts as unset. The agent must be
able to reach the IRIS server and needs Java installed, so DB cases need a self-hosted agent on one of those servers.
`jaydebeapi` is in `requirements-ci.txt`.

**JDBC JAR.** Put `intersystems-jdbc-<version>.jar` in `drivers/`. `main.spec` copies `drivers/` and `sql_templates/`
into the dist build.

## Code

| File | Does |
|---|---|
| `utils/db/sql_templates.py` | Loads and checks the query files, binds `:name` to `?` and checks `expect_rows` |
| `utils/db/params.py` | Fills a param value from the chain |
| `utils/db/connection.py` | Hands over settings (GUI and CI) and keeps the process-wide client |
| `utils/iris_db.py` | `IrisDBClient.run()` runs any statement; JAR lookup |
| `utils/request_mapper/request_mapper.py` | `DbStep`, `ChainMapper._run_db_step`, `db <query>` in `coc_request` |
| `gui/database_tab.py` | Publishes the connection on connect and clears it on disconnect |
| `tests/test_db_steps.py` | Files, params, connection and COC chains against a fake database |

## Not done yet

- A dry run that fills and shows each DB step's SQL without connecting.
- `db <query>` in the COC builder of the Request flows view.
- DB steps for the fixed-step transactions (SOAP, MDM).
