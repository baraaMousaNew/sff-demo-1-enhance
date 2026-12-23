"""Help page: Update QA bugs."""
from gui.help_render import cards, choice, link, note, pairs, steps, table, text

PAGE = {
    "id": "qa_bugs",
    "title": "Update QA bugs",
    "group": "Reports & automation",
    "hint": "Sync results with ADO bugs",
    "intro": "Matches the run's results to Azure DevOps bugs in Ready for QA, then moves each matched bug to "
             "Ready for Release or Reopened and adds a comment with the result. Use the Update QA Bugs button on "
             "the Batch, Assertion or E2E Flows tab.",
    "sections": [
        {
            "title": "How it works",
            "blocks": [
                steps([
                    ("Pick the match fields", "A bug matches a test case only when every field you pick agrees."),
                    ("Sign in", "Your Azure DevOps URL, project and personal access token."),
                    ("Match", "Each Ready for QA bug is compared with the run's test cases."),
                    ("Update the state", "Passed: Ready for Release. Failed with the bug's own failure tag: "
                                         "Reopened. Other failures: see Failure tag rules."),
                    ("Comment", "The test result is added to the bug."),
                ]),
            ],
        },
        {
            "title": "Match fields",
            "blocks": [
                table(("Field", "Matches when"), [
                    ("Transaction Type", "The test's `Transaction Type - X` tag is one of the bug's tags."),
                    ("Rule ID", "The test's `RuleId - X` tag is one of the bug's tags."),
                    ("Scenario Type", "The test's `Scenario Type - X` tag is one of the bug's tags."),
                    ("Object", "The test's `Object - X` tag is one of the bug's tags."),
                    ("Element", "The test's `Element - X` tag is one of the bug's tags."),
                    ("Failure Tag", "Special rules: see below."),
                    ("Bug Title", "The bug's title equals the test case name, ignoring case. Format: "
                                  "`Test Case: {Transaction Type} - {Description}`."),
                ], weights=(2, 5), code_cols=()),
                note("A field you pick that the test case has no tag for rejects the test case. Fields you don't "
                     "pick are ignored.", kind="warn"),
            ],
        },
        {
            "title": "Failure tag rules",
            "lead": "A failed test with a different tag than the bug can still prove the bug is fixed, but only "
                    "when its check could only run after the bug's check passed. When nothing is proven, the bug "
                    "is left alone.",
            "blocks": [
                choice("The test case", [
                    ("Passed", [cards([("Outcome", "The failure tag isn't compared; the test can still match on "
                                                   "the other fields and close the bug.")], cols=1)]),
                    ("Failed, no tag", [cards([("Outcome", "Skipped: nothing to compare.")], cols=1)]),
                    ("Failed, same tag", [cards([("Outcome", "Reopened: the bug still happens.")], cols=1)]),
                    ("Failed, other tag", [
                        text("Closed only when reaching the test's check proves the bug's check passed:"),
                        table(("Bug's tag", "Test's tag", "Outcome"), [
                            ("System N Failure", "a text, object or field tag", "Closed: the soft checks only run "
                                                                                "after the hard one passes."),
                            ("a text, object or field tag", "System N Failure", "Skipped: the soft check never "
                                                                                "ran."),
                            ("a text, object or field tag", "another of those", "Closed: they all run together, "
                                                                                "so the bug's one passed."),
                            ("Dual System Failure → Error Text → Row", "a later one in that chain", "Closed"),
                            ("Dual System …", "an earlier one, or Dual System Mismatch Failure", "Skipped"),
                        ], weights=(3, 3, 4), code_cols=()),
                    ]),
                ]),
                note("When several test cases match one bug, Reopened wins: the bug is closed only if none of "
                     "them says Reopen."),
                link("What each failure tag means", "failure_reasons"),
            ],
        },
        {
            "title": "Example",
            "lead": "Bug tags: Object - Payment, Element - Name, System 2 Failure. Match fields: Object, Element, "
                    "Failure Tag.",
            "blocks": [
                table(("Test", "Object", "Element", "Status and tag", "Outcome"), [
                    ("TC-1", "Payment", "Name", "Failed, no tag", "Skipped"),
                    ("TC-2", "Payment", "Different", "Failed", "No match: Element differs"),
                    ("TC-3", "Payment", "Name", "Failed, System 2 Failure", "Reopened"),
                    ("TC-4", "Payment", "Name", "Failed, System 2 Object/Element Failure", "Closed on its own"),
                    ("TC-5", "Payment", "Name", "Passed", "Closed on its own"),
                ], weights=(1, 2, 2, 4, 3), code_cols=()),
                pairs([
                    ("With TC-3", "Reopened: TC-3 still reproduces the bug, and Reopen wins."),
                    ("Without TC-3", "Ready for Release: TC-4 and TC-5 both close it."),
                ], label="Result for the bug"),
            ],
        },
    ],
}
