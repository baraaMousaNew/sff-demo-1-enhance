# sql_templates

One DB query per `.sql` file (a query can be several statements, see below). Subfolders are only for grouping (`coc/`), but file names must be unique across all of
them. A COC test case runs a query as a bracketed step `db <file name>`, with spaces or underscores:

```
coc details enquiry (submitted > details enquiry > db shift validity date)
```

A file declares its params and its expected row count in `--` lines, then gives the SQL:

```sql
-- Moves the COC's validity date by `days` (default two back) from the date the details enquiry returned.
-- param coc_ref       = {{VAR.coc_ref}}
-- param days          = -2
-- param validity_date = {{CUSTOM.shift_date(PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate, PARAM.days)}}
-- expect_rows 1
UPDATE <Schema>.<Table>
SET    ValidityDate = :validity_date
WHERE  COCReferenceNumber = :coc_ref
```

- `-- param <name> = <value>` declares a param and its default value. The value can be:
  - plain text
  - `{{VAR.<name>}}`: a chain variable (`emirates_id`, `coc_ref`, `app_ref`, `case_ref`, `payable_penalty`)
  - `{{PRE_TEMPLATE.<Step>.<path>}}`: a field of an earlier step's request, or of its response
    (`<Step>Response`), with the same 1-based path syntax as the Objective lines
  - `{{PARAM.<name>}}`: another param of the same query, after the test case's override. A row can then change
    only `days`, with `DbShiftValidityDate.days=-3`
  - `{{CUSTOM.<function>(...)}}`: a function from `functions/custom_functions.py`, whose arguments can also be
    `VAR.`, `PRE_TEMPLATE.` or `PARAM.` values

  An empty value means each test case must give it. Every param must be used, either in the SQL or by another
  param, and params must not read each other in a loop.
- `:<name>` in the SQL is sent as a bound parameter. The value is never pasted into the SQL text, so quotes and dates
  can't break the statement.
- `-- expect_rows` takes `1`, `0`, `>=1`, `>0`, `<=5`, `<3` or `any`. It counts the rows changed (UPDATE, INSERT,
  DELETE) or returned (SELECT). The default is `>=1`, so a query that matches nothing fails the step.
- A file can hold several statements that make one change together, each ended by `;`. They run in order in one
  transaction, and `expect_rows` checks each statement. If one fails or changes the wrong number of rows, none of
  them is committed. `Db<Query>Response` is then the last statement's result, with every statement's result in
  `statements`.
- A test case overrides a param in its Precondition: `DbShiftValidityDate.validity_date=2026-01-01`. The prefix is
  `Db` followed by the query name in CamelCase.
- A step's result is recorded as `Db<Query>Response` = `{"row_count": n, "columns": [...], "rows": [{...}]}`. A later
  query or an Objective line reads it with `{{PRE_TEMPLATE.DbFindActionResponse.rows[1].ID}}`, and reads the params it ran with
  through `{{PRE_TEMPLATE.DbFindAction.params.<name>}}`.
- `db <query>!` may fail: its result (and an SQL error) does not stop the chain.

DB steps run in full scenario only, on the connection of the Database tab (connect there before starting the run) or,
in CI, of the `IRIS_DB_*` variables. See `docs/db_steps_design.md`.
