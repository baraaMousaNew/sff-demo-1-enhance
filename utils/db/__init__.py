"""DB steps: SQL queries a COC chain runs between its requests (sql_templates/**/*.sql), with values from the flow.

  sql_templates.py  loads and checks the query files (params, :name placeholders, expect_rows)
  params.py         fills a param from the flow: {{VAR.x}}, {{PRE_TEMPLATE.<Label>.path}}, {{CUSTOM.fn(...)}}
  connection.py     the connection a run gets from the Database tab (or CI) through environment variables
"""
