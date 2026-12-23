"""Help page: Objectives and assertions (the Assertion engine)."""
from gui.help_render import cards, choice, code, link, note, pairs, steps, table, text

PAGE = {
    "id": "assertion_engine",
    "title": "Objectives & assertions",
    "group": "Checking results",
    "hint": "What each Objective checks",
    "intro": "The Objective column says what a row expects. Its first word decides the check: `Pass`, `Fail`, "
             "`Warning` or `Notification`; anything else is read as assertion lines. This page covers SOAP rows "
             "on the Batch tab and the statements of the Assertion tab. REST rows have their own lines on the "
             "REST transactions page.",
    "sections": [
        {
            "title": "Choose the Objective",
            "lead": "Pick one to see when the row passes.",
            "blocks": [
                choice("Objective starts with", [
                    ("Pass", [
                        cards([("Passes when",
                                "The response code is success, warning only or failed with errors, and the report "
                                "has no row with the Rule ID."),
                               ("Use it to", "Prove a rule does not fire for valid data.")]),
                    ]),
                    ("Fail / Warning / Notification", [
                        text("The report must hold a row of that type (ERROR, WARNING or NOTIFICATION) for the "
                             "Rule ID. The checks run in this order, and the first one that fails fails the row:"),
                        steps([
                            ("Response code", "Allowed for that type of row."),
                            ("A report exists", "The error or warning report isn't empty."),
                            ("The rule is found", "A row with the Rule ID (see How the Rule ID finds a row)."),
                            ("Occurrences", "If the column is filled, the number of matching rows must equal it."),
                            ("Object and Element", "Only with Assert Object/Element on."),
                            ("Field Value and Additional Reference", "Only with Assert Field/Additional on."),
                            ("Error Text", "Only with Assert Error Text on."),
                        ]),
                    ]),
                    ("Assertion lines", [
                        text("Anything else in the Objective is read line by line. Every line must pass; an "
                             "unknown line fails the row."),
                        table(("Line", "Passes when"), [
                            ("ErrorCode - 0", "The response's result code equals the value."),
                            ("ErrorReport - RuleID=1001;Type=ERROR", "A report row matches every column=value "
                                                                    "pair."),
                            ("Response matches xml template - file.xml", "The raw response equals that file under "
                                                                         "`xml_templates/`."),
                            ("No Errors", "The response is success or warning only, and no report row is an "
                                          "ERROR."),
                            ("Error - <message>", "The response's errorMessage equals the message. `{{...}}` is "
                                                  "worked out first."),
                        ], weights=(2, 3)),
                        code("ErrorCode - 0\nNo Errors", label="Objective cell"),
                    ]),
                ]),
                link("Assertion lines for REST rows", "rest"),
            ],
        },
        {
            "title": "Settings that add checks",
            "lead": "Switches on the Batch tab. Off means that column is ignored, both for finding the row and for "
                    "the final check.",
            "blocks": [
                cards([
                    ("Assert Error Text", "The matching rows' Error Text must equal the Error Text column exactly. "
                                          "`{{CUSTOM...}}`, `{{TEMPLATE...}}` and `{{PRE_TEMPLATE...}}` in it are "
                                          "worked out first."),
                    ("Assert Object/Element", "Object Name and HAAD Field must equal the Object and Element "
                                              "columns."),
                    ("Assert Field/Additional", "Field Value and Additional Reference must equal those columns, "
                                                "worked out the same way as Error Text."),
                    ("Occurrences", "Not a switch: fill the column to require that many matching rows. Leave it "
                                    "empty to accept any number."),
                ]),
                note("The final checks are exact: a row that is only close to the expected text fails.", kind="warn"),
            ],
        },
        {
            "title": "How the Rule ID finds a row",
            "lead": "The Rule ID column is matched one of four ways. Three special values handle errors that have "
                    "no rule number.",
            "blocks": [
                table(("Rule ID", "Finds", "Use it for"), [
                    ("1001 (any rule number)", "Rows of the expected type with exactly that Rule ID.",
                     "The normal case."),
                    ("schema validation", "An ERROR row whose Object Name and Transaction are Schema Validation, "
                                          "with no HAAD Field.", "XSD or structure failures."),
                    ("common types", "The first ERROR row with no Rule ID, unless it is a schema validation "
                                     "row.", "Shared errors with no rule number, e.g. a lookup code."),
                    ("routine reporting", "Rows with Rule ID 82 whose Error Text is at least 99.8% the same as "
                                          "the expected text. Needs Assert Error Text on.",
                     "Messages that change slightly each run, e.g. with a timestamp."),
                ], weights=(2, 4, 3), code_cols=(0,)),
                text("When several rows share the Rule ID, the closest one to your Error Text, Field Value and "
                     "Additional Reference (only the switched-on ones count) is picked. Rows that equal it exactly "
                     "on those columns are the occurrences."),
                pairs([
                    ("Rule ID 1001 on 3 rows", "Three rows in the report, with slightly different Error Text."),
                    ("Assert Error Text on", "The row closest to your Error Text is picked."),
                    ("Occurrences = 1", "Only rows with exactly that Error Text count, so one row passes."),
                ], label="Example"),
            ],
        },
        {
            "title": "Both systems",
            "lead": "With System Dual, each system is checked as above, and these settings compare the two.",
            "blocks": [
                cards([
                    ("Full report comparison", "Response codes, error counts and every report row (type, Rule ID, "
                                               "transaction, object, field, values and Error Text) must be the "
                                               "same in both systems."),
                    ("Full row comparison", "Every column of the one matched row must be the same in both "
                                            "systems."),
                ]),
                link("What each failure tag means", "failure_reasons"),
            ],
        },
        {
            "title": "Assertion tab statements",
            "lead": "The Assertion tab runs search and download transactions, and its Objective is a script: one "
                    "statement per line. Only the 7 Assertion-tab transactions are allowed there.",
            "blocks": [
                table(("Statement", "Passes when"), [
                    ("Found  /  Retrieved  /  Transaction Found", "The earlier transaction's ID is in the returned "
                                                                  "list, and its file name, sender, receiver, "
                                                                  "record count and dates match, not downloaded."),
                    ("New Transaction Found  /  New Prior Auth Found", "The same, for Get New Transactions or Get "
                                                                       "New Prior Authorization Transactions."),
                    ("Retrieved Downloaded  /  Found Downloaded", "The same, but it must be downloaded."),
                    ("Not Found", "The transaction ID is not in the list."),
                    ("Report Generated", "Reconciliation succeeded and the upload and download counts are "
                                         "numbers."),
                    ("Downloaded", "The downloaded file equals the request that was sent."),
                    ("Set Downloaded", "SetTransactionDownloaded succeeded with no error message."),
                    ("ErrorCode - 0", "The request's result code equals the value."),
                    ("Error - <message>  /  Error - <none>", "The error message equals it, or there is none."),
                    ("Element - Tag = value", "An element in the response has the value. "
                                              "`Parent[key=val].child = value` picks one of many."),
                    ("File Found - key=val;key=val", "A file in the insurance history matches every filter "
                                                     "(`File Not Found`: none does)."),
                ], weights=(2, 3)),
                link("The 7 Assertion-tab transactions", "flows"),
                link("Batch or Assertion tab?", "batch_vs_assertion"),
            ],
        },
    ],
}
