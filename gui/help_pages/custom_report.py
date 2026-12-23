"""Help page: Custom report."""
from gui.help_render import cards, note, pairs, steps, table

PAGE = {
    "id": "custom_report",
    "title": "Custom report",
    "group": "Reports & automation",
    "hint": "Build a report from results",
    "intro": "An Excel file built from the Allure results of a run: one sheet per question you want answered, "
             "such as every failure, pass rates per rule, or failures counted by rule. Use the purple Generate "
             "Custom Report button on the Batch or Assertion tab.",
    "sections": [
        {
            "title": "Make a report",
            "blocks": [
                cards([
                    ("During a run", "When you start a run, answer Yes to \"Do you want to generate a custom "
                                     "report?\". Set it up before the tests start; the save dialog opens when "
                                     "they finish."),
                    ("Any time after", "Click Generate Custom Report. It uses the results already on disk (the "
                                       "last run's, or the allure-results folder), so you can try other layouts "
                                       "without running tests again."),
                ]),
                steps([
                    ("Add sheets", "Each sheet is set up on its own: Add Sheet, Rename, Remove (one must "
                                   "remain). The selected sheet drives the next two steps."),
                    ("Pick criteria", "Which rows the sheet shows. A row is included if it matches any "
                                      "criterion. With none, the sheet shows every row, and you are asked to "
                                      "confirm."),
                    ("Pick columns", "Move columns from Available to Selected. Statistics sheets have fixed "
                                     "columns, so this list is locked for them."),
                    ("Save", "All sheets go into one .xlsx file."),
                ]),
            ],
        },
        {
            "title": "Criteria",
            "blocks": [
                table(("Criterion", "Shows", "Tab"), [
                    ("Legacy System Failure", "Rows that failed with System 1 Failure.", "Batch, Assertion"),
                    ("System 2.0 Failure", "Rows that failed with System 2 Failure.", "Batch"),
                    ("Legacy / System 2.0 Error Text Failure", "Rows that failed on Error Text. Only filled with "
                                                               "Assert Error Text on.", "Batch"),
                    ("System Comparison Failure (and Error Text)", "Rows where the two systems differed.",
                     "Batch"),
                    ("Group By Criteria", "Instead of one row per test, groups the rows by the selected columns "
                                          "and adds a Count.", "Batch, Assertion"),
                    ("Default Statistics", "One row per Rule ID: total, passed, failed on old and new system, "
                                           "completion %. Fixed columns.", "Batch, Assertion"),
                    ("Transactions Default Statistics", "The same per transaction type (sheet name). Fixed "
                                                        "columns.", "Batch, Assertion"),
                ], weights=(3, 5, 2), code_cols=()),
                note("The two statistics criteria can't be combined with any other criterion. The Assertion tab "
                     "tags every failure System 1 Failure, so it has no System 2 or comparison criteria.",
                     kind="warn"),
            ],
        },
        {
            "title": "Columns",
            "blocks": [
                table(("Column", "Holds"), [
                    ("Rule ID", "The row's Rule ID."),
                    ("Test Case Name", "The test case's name and ID."),
                    ("Test Case Status", "passed, failed, skipped or broken."),
                    ("Request Content", "The request that was sent."),
                    ("Response Content", "The response, for one system."),
                    ("Response Content Legacy / System 2.0", "Each system's response, when both ran (Batch "
                                                             "only)."),
                    ("Error Text Difference", "How the Error Text differed (Batch, with Assert Error Text on)."),
                ], weights=(2, 4), code_cols=()),
            ],
        },
        {
            "title": "Example: four sheets in one file",
            "blocks": [
                pairs([
                    ("All Failures", "Legacy System Failure; columns Rule ID, Test Case Name, Status, Response. "
                                     "One row per failed test."),
                    ("Stats by Rule", "Default Statistics: pass and fail counts per Rule ID."),
                    ("Stats by Transaction", "Transactions Default Statistics: the same per sheet."),
                    ("Failure Count by Rule", "Legacy System Failure + Group By Criteria, column Rule ID: how many "
                                              "failures each rule has."),
                ], label="Sheet → set up as"),
            ],
        },
    ],
}
