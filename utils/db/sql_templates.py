"""SQL templates: one query per .sql file under sql_templates/, named by its file name (shift_validity_date.sql is
the query 'shift validity date', written 'db shift validity date' in a COC chain).

A file holds its params and its expected row count in '--' lines, then the SQL:

    -- Moves a COC's validity date back by two days.
    -- param coc_ref       = {{VAR.coc_ref}}
    -- param validity_date = {{CUSTOM.shift_date(PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate, -2)}}
    -- expect_rows 1
    UPDATE Schema.Table SET ValidityDate = :validity_date WHERE COCReferenceNumber = :coc_ref

- '-- param <name> = <value>' declares a param and its default value. The value is text, a {{...}} expression or
  both (see utils/db/params.py); {{PARAM.<name>}} is another param's value. An empty value means the test case must
  give it (Precondition Db<QueryName>.<name>=<value>).
- ':<name>' in the SQL is sent as a bound '?' parameter, so a value is never pasted into the SQL text.
  Every placeholder needs a param, and every param must be used: in the SQL, or by another param ({{PARAM.<name>}}).
- '-- expect_rows <n>' checks the rows the statement changed (UPDATE, INSERT, DELETE) or returned (SELECT):
  1, 0, >=1, >0, <=5, <3 or any. Default: >=1, so a query that matched nothing fails the step.
- A file can hold several statements, each ended by ';'. They run in order in one transaction, and expect_rows
  checks each of them: if one fails or changes the wrong number of rows, none of them is committed.
- Any other '--' line is a comment; together they are the query's description (shown on the Help tab).
"""
import operator
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

SQL_TEMPLATES_DIR = "sql_templates"
DEFAULT_EXPECT_ROWS = ">=1"

_PARAM = re.compile(r'^--\s*param\s+([A-Za-z_]\w*)\s*=(.*)$', re.IGNORECASE)
_EXPECT = re.compile(r'^--\s*expect_rows\s+(.+?)\s*$', re.IGNORECASE)
_DIRECTIVE = re.compile(r'^--\s*(params?|expect_?rows?)\b', re.IGNORECASE)   # a misspelt directive
_PARAM_REFERENCE = re.compile(r'\bPARAM\.([A-Za-z_]\w*)')
_ROWS = re.compile(r'^(>=|<=|>|<|=)?\s*(\d+)$')
_OPERATORS = {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt, "=": operator.eq,
              None: operator.eq}


class SqlTemplateError(Exception):
    pass


@dataclass(frozen=True)
class SqlTemplate:
    name: str                       # 'shift validity date'
    path: str
    sql: str                        # the statements sent, ';'-separated: ':name' replaced by '?'
    placeholders: Tuple[str, ...]   # the param of each '?', in order (a name can repeat)
    params: Dict[str, str]          # name -> default value (an expression), in file order
    expect_rows: str = DEFAULT_EXPECT_ROWS
    description: str = ""          # its plain '--' comment lines
    statements: Tuple[Tuple[str, Tuple[str, ...]], ...] = ()   # each statement: (sql with '?', its params in order)

    @property
    def prefix(self):
        """Its Precondition prefix and the label of its result: 'shift validity date' -> DbShiftValidityDate."""
        return query_prefix(self.name)

    def rows_ok(self, row_count):
        return expect_rows_check(self.expect_rows)(row_count)


def query_name(text):
    """'Shift_Validity  Date' -> 'shift validity date': the name a file or a chain step gives."""
    return " ".join(str(text).replace("_", " ").lower().split())


def query_prefix(name):
    return "Db" + "".join(word.capitalize() for word in query_name(name).split())


def expect_rows_check(spec) -> Callable[[int], bool]:
    spec = (spec or DEFAULT_EXPECT_ROWS).strip().lower()
    if spec == "any":
        return lambda row_count: True
    match = _ROWS.match(spec)
    if not match:
        raise SqlTemplateError(f"expect_rows '{spec}' is not a row count: use 1, 0, >=1, >0, <=5, <3 or any")
    compare, expected = _OPERATORS[match.group(1)], int(match.group(2))
    return lambda row_count: compare(row_count, expected)


def _segments(sql):
    """The SQL in pieces: (True, text) for code, (False, text) for a quoted 'text' / "identifier" (with doubled
    quotes inside) or a comment, where nothing is a placeholder."""
    i, n, code = 0, len(sql), []
    while i < n:
        ch = sql[i]
        if ch in ("'", '"'):
            end = i + 1
            while end < n:
                if sql[end] == ch:
                    if end + 1 < n and sql[end + 1] == ch:
                        end += 2
                        continue
                    break
                end += 1
            end = min(end + 1, n)
        elif sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end < 0 else end
        elif sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            end = n if end < 0 else end + 2
        else:
            code.append(ch)
            i += 1
            continue
        if code:
            yield True, "".join(code)
            code = []
        yield False, sql[i:end]
        i = end
    if code:
        yield True, "".join(code)


_NAMED = re.compile(r'(?<!:):([A-Za-z_]\w*)')


def bind_placeholders(sql):
    """Replace each ':name' outside quotes and comments with '?'. Returns (sql, names in order). '::' (a cast) and
    a ':' inside quotes ('10:30') are left alone."""
    out, names = [], []

    def bind(match):
        names.append(match.group(1))
        return "?"

    for is_code, text in _segments(sql):
        out.append(_NAMED.sub(bind, text) if is_code else text)
    return "".join(out), tuple(names)


def split_statements(sql):
    """The statements of the SQL, split at each ';' outside quotes and comments, without empty ones."""
    statements, current = [], []
    for is_code, text in _segments(sql):
        if not is_code:
            current.append(text)
            continue
        pieces = text.split(";")
        current.append(pieces[0])
        for piece in pieces[1:]:
            statements.append("".join(current))
            current = [piece]
    statements.append("".join(current))
    return [statement.strip() for statement in statements if _has_code(statement)]


def _has_code(sql):
    return any(is_code and text.strip() for is_code, text in _segments(sql))


def sql_literal(value):
    """A value as an SQL literal: NULL, or quoted text with any ' doubled. Values are bound as text, so they are
    shown as text."""
    return "NULL" if value is None else "'" + str(value).replace("'", "''") + "'"


def inline_values(sql, values):
    """The statement with each '?' (outside quotes and comments) replaced by its value as a literal, to read and to
    paste into the Database tab. Display only: the run binds the values."""
    values = list(values)
    position = 0

    def fill(match):
        nonlocal position
        if position >= len(values):
            raise SqlTemplateError(f"The statement has more '?' than the {len(values)} value(s) given")
        position += 1
        return sql_literal(values[position - 1])

    out = "".join(re.sub(r"\?", fill, text) if is_code else text for is_code, text in _segments(sql))
    if position != len(values):
        raise SqlTemplateError(f"The statement has {position} '?' for {len(values)} value(s)")
    return out


def parse_sql_template(text, path="<text>", name=None) -> SqlTemplate:
    name = query_name(name or Path(path).stem)
    params: Dict[str, str] = {}
    expect_rows = DEFAULT_EXPECT_ROWS
    body, comments = [], []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        param, expect = _PARAM.match(stripped), _EXPECT.match(stripped)
        if param:
            key = param.group(1)
            if key.lower() in (k.lower() for k in params):
                raise SqlTemplateError(f"{path}:{number}: param '{key}' is declared twice")
            params[key] = param.group(2).strip()
        elif expect:
            expect_rows = expect.group(1)
            expect_rows_check(expect_rows)                   # fails here on a bad value, not when the step runs
        elif _DIRECTIVE.match(stripped):
            raise SqlTemplateError(f"{path}:{number}: write '-- param <name> = <value>' or '-- expect_rows <n>', "
                                   f"not '{stripped}'")
        elif stripped.startswith("--"):
            if not body and stripped[2:].strip():
                comments.append(stripped[2:].strip())     # comments above the SQL, not inside it
        else:
            body.append(line)
    statements = tuple(bind_placeholders(statement) for statement in split_statements("\n".join(body)))
    if not statements:
        raise SqlTemplateError(f"{path}: no SQL statement")
    sql = ";\n\n".join(statement for statement, _ in statements)
    placeholders = tuple(name for _, names in statements for name in names)
    declared = {k.lower(): k for k in params}
    missing = sorted({p for p in placeholders if p.lower() not in declared})
    if missing:
        raise SqlTemplateError(f"{path}: no '-- param' line for {', '.join(':' + m for m in missing)}")
    references = {k: param_references(v) for k, v in params.items()}
    for key, names in references.items():
        unknown = [n for n in names if n.lower() not in declared]
        if unknown:
            raise SqlTemplateError(f"{path}: param '{key}' reads PARAM.{unknown[0]}, which is not a param "
                                   f"(params: {', '.join(params)})")
    referenced = {n.lower() for names in references.values() for n in names}
    unused = [k for k in params if k.lower() not in {p.lower() for p in placeholders} and k.lower() not in referenced]
    if unused:
        raise SqlTemplateError(f"{path}: param {', '.join(unused)} is used neither in the SQL (write :{unused[0]}) "
                               f"nor by another param ({{{{PARAM.{unused[0]}}}}})")
    cycle = _param_cycle({k.lower(): [n.lower() for n in v] for k, v in references.items()})
    if cycle:
        raise SqlTemplateError(f"{path}: params read each other in a loop: {' -> '.join(cycle)}")
    placeholders = tuple(declared[p.lower()] for p in placeholders)
    statements = tuple((statement, tuple(declared[n.lower()] for n in names)) for statement, names in statements)
    return SqlTemplate(name, str(path), sql, placeholders, params, expect_rows, " ".join(comments), statements)


def param_references(value):
    """The params a value reads with PARAM.<name>, in order."""
    return _PARAM_REFERENCE.findall(value or "")


def _param_cycle(graph):
    """A loop among params that read each other ([a, b, a]), or None."""
    done, path = set(), []

    def visit(name):
        if name in path:
            return path[path.index(name):] + [name]
        if name in done:
            return None
        path.append(name)
        for other in graph.get(name, ()):
            found = visit(other)
            if found:
                return found
        path.pop()
        done.add(name)
        return None

    for name in graph:
        found = visit(name)
        if found:
            return found
    return None


def load_sql_templates(root=SQL_TEMPLATES_DIR) -> Dict[str, SqlTemplate]:
    templates: Dict[str, SqlTemplate] = {}
    root = Path(root)
    if not root.is_dir():
        return templates
    for path in sorted(root.rglob("*.sql")):
        template = parse_sql_template(path.read_text(encoding="utf-8"), path)
        if template.name in templates:
            raise SqlTemplateError(f"Two query files are named '{template.name}': {templates[template.name].path} "
                                   f"and {path}. File names must be unique across folders.")
        templates[template.name] = template
    return templates


_templates: Optional[Dict[str, SqlTemplate]] = None
_lock = threading.Lock()


def sql_templates() -> Dict[str, SqlTemplate]:
    """The query files, loaded once per process from sql_templates/."""
    global _templates
    if _templates is None:
        with _lock:
            if _templates is None:
                _templates = load_sql_templates()
    return _templates


def reset_sql_templates():
    global _templates
    with _lock:
        _templates = None


def sql_template(name) -> SqlTemplate:
    templates = sql_templates()
    template = templates.get(query_name(name))
    if template is None:
        known = ", ".join(sorted(templates)) or f"none: {SQL_TEMPLATES_DIR}/ has no .sql file"
        raise SqlTemplateError(f"Unknown DB query '{name}'. Known queries: {known}")
    return template
