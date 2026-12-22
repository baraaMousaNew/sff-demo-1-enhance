"""List the test cases whose Precondition column names no step of their transaction's flow.

Such an entry fails the test case ("Unconsumed precondition entries (no matching step in this flow)") in both execution
sequences. Nothing is sent: each row's mapper is built and asked which of its entries no step takes, the same check
do_request makes.

    python tools/check_preconditions.py tests.xlsx [more.xlsx ...] [--sheets "Sheet1, Sheet2"] [--csv report.csv]

Exit code 1 when a row is listed, so it can run in CI. Rows whose Transaction Type is empty are skipped; Assertion-tab
transactions are skipped too (their Precondition column lists transactions, not entries).
"""
import argparse
import contextlib
import csv
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
CALLER_DIR = os.getcwd()
os.chdir(ROOT)      # the mappers read resources/ and templates relative to the project root

with contextlib.redirect_stdout(io.StringIO()):      # the resource cache prints while it loads
    from utils.common_variables import tc_id, tc_precondition, tc_request_name
    from utils.excel_handler import ExcelHandler
    from utils.request_mapper.request_mapper import ChainMapper, MdmSoapRequest
    from utils.request_mapper.request_mapper_context import ASSERTION_MAPPERS, do_requests

COLUMNS = ["File", "Sheet", "TC ID", "Transaction Type", "Problem", "Entries no step takes", "Prefixes it takes"]


def check_row(row):
    """None if the row's Precondition is fine, else (problem, entries no step takes, prefixes the flow takes)."""
    name = str(row.get(tc_request_name, "")).strip()
    if not name or name.lower() in ASSERTION_MAPPERS:
        return None
    precondition = row.get(tc_precondition) or None
    try:
        mapper = do_requests(name, precondition)
    except Exception as e:                       # e.g. an unknown COC step in the name
        return f"invalid transaction type: {e}", "", ""
    if not isinstance(mapper, (ChainMapper, MdmSoapRequest)):
        return "unknown transaction type", "", ""
    unknown = mapper.unknown_preconditions()
    if not unknown:
        return None
    prefixes = mapper.precondition_prefixes()
    problem = "takes no Precondition entries" if not prefixes else "entries name no step of this flow"
    return problem, unknown, ", ".join(prefixes)


def scan(paths, sheets=None):
    handler = ExcelHandler()
    found, rows_checked = [], 0
    for path in paths:
        for sheet in sheets or handler.get_sheet_names(path):
            for row in handler.load_excel(path, sheet):
                rows_checked += 1
                result = check_row(row)
                if result:
                    found.append([os.path.basename(path), sheet, row.get(tc_id, ""), row.get(tc_request_name, ""),
                                  *result])
    return found, rows_checked


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("excel", nargs="+", help="Excel test case files")
    parser.add_argument("--sheets", help="Comma-separated sheet names (default: every sheet)")
    parser.add_argument("--csv", help="Also write the list to this CSV file")
    args = parser.parse_args(argv)
    sheets = [s.strip() for s in args.sheets.split(",")] if args.sheets else None
    paths = [os.path.join(CALLER_DIR, p) for p in args.excel]      # an absolute p stays as it is
    csv_path = os.path.join(CALLER_DIR, args.csv) if args.csv else None

    found, rows_checked = scan(paths, sheets)
    for line in found:
        print(" | ".join(str(cell) for cell in line))
    print(f"\n{len(found)} of {rows_checked} rows need their Precondition column fixed.")
    if csv_path:
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(COLUMNS)
            writer.writerows(found)
        print(f"Written to {csv_path}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
