"""Help page: the Dependency and Dependency Variables columns, which no sheet uses."""
from gui.help_render import cards, note, table

PAGE = {
    "id": "dependency",
    "title": "Dependency columns",
    "group": "Not in use",
    "hint": "Code that never runs today",
    "intro": "The Assertion tab has code for two columns, Dependency and Dependency Variables, that no sheet in "
             "this project has. Create Template doesn't add them and nothing requires them, so this code never "
             "runs. This page only explains what it would do, in case you come across it.",
    "sections": [
        {
            "title": "Not in use",
            "blocks": [
                note("Don't add these columns to your sheets: nothing in this project relies on them, and "
                     "`{{EXTRACT.name}}` resolves to nothing today.", kind="warn"),
                cards([
                    ("Where the code is", "`utils/dependency_tracker.py` and `utils/assertion_allure_wrapper.py` "
                                          "(Assertion tab only). The Batch tab never reads these columns."),
                    ("Why it never runs", "Every row reads an empty Dependency cell, so the dependency check "
                                          "does nothing."),
                ]),
            ],
        },
        {
            "title": "What it would do",
            "blocks": [
                cards([
                    ("Dependency", "Holds the TC ID of a test that must run first. Tests would be ordered so it "
                                   "does; a dependent test waits up to 300 s for its result and is skipped (and "
                                   "its own dependents too) if that test didn't pass. A cycle prints a warning "
                                   "and keeps the sheet order."),
                    ("Dependency Variables", "One rule per entry, `name = spec`, reading a value from the "
                                             "dependency's response so the dependent test can use "
                                             "`{{EXTRACT.name}}` in Test Data or Objective."),
                ]),
                table(("Spec", "Reads"), [
                    ("name = ElementTag", "The first element with that tag in the response."),
                    ("name = Parent[child=val].extractChild", "From the Parent whose child matches."),
                    ("name = TEMPLATE.dot.path", "From the request that was sent, not the response."),
                ], weights=(2, 3)),
                note("A missing element only prints a warning; it never fails the test."),
            ],
        },
    ],
}
