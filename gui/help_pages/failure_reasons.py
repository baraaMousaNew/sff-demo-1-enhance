"""Help page: Failure reasons."""
from gui.help_render import cards, link, note, table

PAGE = {
    "id": "failure_reasons",
    "title": "Failure reasons",
    "group": "Checking results",
    "hint": "What each failure tag means",
    "intro": "Every failed row gets a tag in the Allure report, such as System 2 Failure, and a matching "
             "failure_reason label. Custom reports and the ADO bug tools filter and match bugs on these tags.",
    "sections": [
        {
            "title": "Batch tab tags",
            "lead": "{N} is the system: 1 or 2.",
            "blocks": [
                table(("Tag", "The row failed because", "Label"), [
                    ("System {N} Failure", "Something about that system's response is wrong: response code not "
                                           "allowed, empty report, Rule ID not found, wrong number of "
                                           "occurrences, or an assertion line failed.", "system_{N}_issue"),
                    ("System {N} Object/Element Failure", "Object Name or HAAD Field differs on a matching row. "
                                                          "Only with Assert Object/Element on.",
                     "system_{N}_object_element_issue"),
                    ("System {N} Field/Additional Failure", "Field Value or Additional Reference differs. Only "
                                                            "with Assert Field/Additional on.",
                     "system_{N}_field_additional_issue"),
                    ("System {N} Error Text Failure", "The Error Text differs. Only with Assert Error Text on.",
                     "system_{N}_error_text_issue"),
                    ("Dual System Failure", "The two systems differ: response codes, error counts, a row only one "
                                            "of them has, or a value other than the text.", "dual_system_failure"),
                    ("Dual System Error Text Failure", "A row matches in both systems except for its Error Text.",
                     "dual_system_error_text_failure"),
                    ("Dual System Row Failure", "Full row comparison: a column of the matched row differs.",
                     "dual_system_row_failure"),
                ], weights=(3, 5, 3), code_cols=(0, 2)),
                note("The No Errors checks fail without a tag (their tag lines are commented out in the code), so "
                     "those failures don't show a tag in Allure and don't match ADO bugs by tag.", kind="warn"),
            ],
        },
        {
            "title": "Assertion tab tag",
            "blocks": [
                cards([("System 1 Failure",
                        "Every failed statement (found, not found, element, downloaded, report generated, file "
                        "found, error code, error) gets this tag, whichever system ran. Label `system_1_issue`.")],
                      cols=1),
            ],
        },
        {
            "title": "Where the tags are used",
            "blocks": [
                cards([
                    ("Custom report", "Its failure criteria filter on these tags."),
                    ("Report failures to ADO", "Groups failures into bugs by these tags."),
                    ("Update QA bugs", "Matches ADO bugs by their Failure Tag, with special rules for passed "
                                       "rows."),
                ], cols=3),
                link("Update QA bugs", "qa_bugs"),
            ],
        },
    ],
}
