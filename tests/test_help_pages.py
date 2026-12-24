"""The Help tab's structured pages: their content is well formed, and the Custom functions page lists exactly the
functions in functions/custom_functions.py, with their real argument names."""
import ast
import pathlib

import re

from gui.help_pages import (assertions, batch_vs_assertion, cicd, custom_report, db_queries, dependency,
                            failure_reasons, qa_bugs, rest, test_data, variables)
from gui.help_pages.functions_catalog import FUNCTIONS, GROUPS
from gui.help_tab import GROUPS as SIDEBAR

PAGES = (rest.PAGE, test_data.PAGE, assertions.PAGE, batch_vs_assertion.PAGE, failure_reasons.PAGE, custom_report.PAGE,
         qa_bugs.PAGE, cicd.PAGE, dependency.PAGE, db_queries.PAGE,
         variables.PAGE)
PAGE_IDS = {page_id for _, pages in SIDEBAR for page_id, *_ in pages}
BLOCK_TYPES = {"text", "cards", "table", "note", "steps", "pairs", "chips", "code", "choice", "link"}


def _public_functions():
    tree = ast.parse(pathlib.Path("functions/custom_functions.py").read_text(encoding="utf-8"))
    return {node.name: [a.arg for a in node.args.args] + ([node.args.vararg.arg] if node.args.vararg else [])
                       + [a.arg for a in node.args.kwonlyargs]
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")}


def _blocks(blocks):
    for block in blocks:
        yield block
        if block["type"] == "choice":
            for _, inner in block["options"]:
                yield from _blocks(inner)


def test_every_custom_function_is_listed_once_with_its_arguments():
    names = [f["name"] for f in FUNCTIONS]
    assert len(names) == len(set(names)), "a function is listed twice"
    public = _public_functions()
    assert set(names) == set(public), (f"missing from the catalog: {sorted(set(public) - set(names))}; "
                                       f"no longer in custom_functions.py: {sorted(set(names) - set(public))}")
    for fn in FUNCTIONS:
        assert [a for a, _ in fn["args"]] == public[fn["name"]], fn["name"]
        assert fn["group"] in GROUPS, fn["name"]
        assert fn["does"], fn["name"]
        if fn["group"] != "Internal":
            assert fn["example"].startswith("{{") and fn["result"], fn["name"]


def test_structured_pages_are_well_formed():
    for page in PAGES:
        assert page["id"] in PAGE_IDS
        for section in page["sections"]:
            assert section["title"] and section["blocks"], (page["id"], section)
            for block in _blocks(section["blocks"]):
                assert block["type"] in BLOCK_TYPES, block
                if block["type"] == "link":
                    assert block["page"] in PAGE_IDS, block
                if block["type"] == "table":
                    width = len(block["headers"])
                    assert len(block["weights"]) == width
                    assert all(len(row) == width for row in block["rows"]), block["headers"]


def test_every_page_is_in_the_sidebar():
    assert {page["id"] for page in PAGES} | {"flows", "functions"} == PAGE_IDS


def test_cicd_page_lists_every_run_tests_option():
    source = pathlib.Path("run_tests.py").read_text(encoding="utf-8")
    in_script = re.findall(r'add_argument\("(--[a-z-]+)"', source)
    on_page = [option.split()[0] for option, _, _ in cicd.OPTIONS]
    assert on_page == in_script
    for option, _, variable in cicd.OPTIONS:
        if variable:
            assert f"EnvVar.{variable}]" in source, option
