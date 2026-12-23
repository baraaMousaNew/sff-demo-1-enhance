"""Help page: Batch tab or Assertion tab."""
from gui.help_render import cards, link, note, table

PAGE = {
    "id": "batch_vs_assertion",
    "title": "Batch or Assertion tab?",
    "group": "Checking results",
    "hint": "Which tab to use",
    "intro": "The two tabs check different things. The Batch tab checks a transaction's error and warning report; "
             "the Assertion tab checks what a search or download transaction returns.",
    "sections": [
        {
            "title": "Which tab do I need?",
            "blocks": [
                cards([
                    ("Use the Batch tab when…",
                     "you expect a rule to fire or not fire: Pass, Fail, Warning or Notification with a Rule ID. "
                     "Works for any transaction, SOAP or REST, and can compare two systems."),
                    ("Use the Assertion tab when…",
                     "you check what a search, download or reconciliation returns: was the transaction found, "
                     "downloaded, does an element have a value. Only for the 7 Assertion-tab transactions."),
                ]),
            ],
        },
        {
            "title": "Side by side",
            "blocks": [
                table(("", "Batch tab", "Assertion tab"), [
                    ("Transactions", "Any transaction type.",
                     "Only Search Transactions, Get New Prior Authorization Transactions, Get New Transactions, "
                     "Download Transaction, Set Transaction Downloaded, Claim Count Reconciliation and Get Person "
                     "Insurance History. Others fail with \"doesn't qualify for assertion run\"."),
                    ("Objective", "First word Pass / Fail / Warning / Notification, or assertion lines.",
                     "A script: one statement per line, such as Found or Element - Tag = value."),
                    ("Checks", "The error and warning report: Rule ID, Object, Element, Error Text, Field Value, "
                               "Additional Reference, Occurrences.",
                     "The response body only; the error report is never read."),
                    ("Two systems", "Yes: one system, both, row-by-row report comparison.",
                     "One system at a time: System 1 baseline or System 2 regression."),
                    ("Failure tags", "Per system and per column, e.g. System 2 Error Text Failure.",
                     "Always System 1 Failure."),
                ], weights=(2, 4, 4), code_cols=()),
                note("Click-by-click steps for both tabs are in `docs/batch-and-assertion-tabs-guide.md`."),
                link("Every statement of both tabs", "assertion_engine"),
            ],
        },
    ],
}
