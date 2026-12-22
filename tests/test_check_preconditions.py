"""tools/check_preconditions.py: lists the rows whose Precondition column names no step of their flow."""
import pandas as pd

from tools.check_preconditions import main, scan


def write(path, sheets):
    with pd.ExcelWriter(path) as writer:
        for sheet, rows in sheets.items():
            pd.DataFrame(rows).to_excel(writer, sheet_name=sheet, index=False)


def row(tc, name, precondition=""):
    return {"TC ID": tc, "Transaction Type": name, "Precondition": precondition, "Test Data": ""}


def test_lists_only_the_rows_the_rule_rejects(tmp_path):
    path = tmp_path / "cases.xlsx"
    write(path, {
        "PR": [row("ok-1", "person register"),
               row("bad-1", "Person Register", "PersonRegister.Header.SenderID=X")],
        "RA": [row("ok-2", "remittance advice", "PersonRegister.a=1;ClaimSubmission.b=2"),
               row("bad-2", "remittance advice", "RemittanceAdvice.a=1;PriorRequest.b=2"),
               row("ok-3", "third remittance advice", "ClaimSubmission[3].c=3"),
               row("skip", "", "Ghost.x=1"),
               row("assert", "search transactions", "prior request"),
               row("bad-3", "no such transaction")],
        "MDM": [row("ok-4", "mdm reset", "MdmUserAdd.username=x"),
                row("bad-4", "mdm useradd", "MdmUserAdd.username=x")],
    })
    found, checked = scan([str(path)])
    assert checked == 10
    assert {line[2]: (line[4], line[5]) for line in found} == {
        "bad-1": ("takes no Precondition entries", "PersonRegister.Header.SenderID=X"),
        "bad-2": ("entries name no step of this flow", "RemittanceAdvice.a=1"),
        "bad-3": ("unknown transaction type", ""),
        "bad-4": ("takes no Precondition entries", "MdmUserAdd.username=x"),
    }


def test_command_line_writes_csv_and_fails_on_findings(tmp_path, capsys):
    path = tmp_path / "cases.xlsx"
    write(path, {"S": [row("bad", "pay for quality", "PayForQuality.x=1")]})
    assert main([str(path), "--sheets", "S", "--csv", str(tmp_path / "out.csv")]) == 1
    assert "1 of 1 rows" in capsys.readouterr().out
    assert "PayForQuality.x=1" in (tmp_path / "out.csv").read_text(encoding="utf-8-sig")
    write(path, {"S": [row("ok", "pay for quality")]})
    assert main([str(path)]) == 0
