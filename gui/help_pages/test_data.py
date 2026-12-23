"""Help page: Test Data rules."""
from gui.help_render import cards, link, note, pairs, steps, table, text

PAGE = {
    "id": "testdata",
    "title": "Test Data rules",
    "group": "Writing test cases",
    "hint": "Change values in the request",
    "intro": "The Test Data column changes values in the request template before it is sent. Write `key=value` "
             "entries separated by `;`. Leave it empty to send the template as it is. The Precondition column "
             "uses the same rules, with the step's prefix in front.",
    "sections": [
        {
            "title": "The three rules",
            "blocks": [
                cards([
                    ("1 · Replace a value",
                     "`firstName=John` finds the element by name and sets its text. Use a dotted path when the "
                     "name appears more than once: `Body.Request.PersonInfo.firstName=John`."),
                    ("2 · Repeat or remove an element",
                     "`<claim>=3` makes three copies, `<claim>=1` keeps one, `<diagnosis>=0` removes it. Then set "
                     "each copy by position: `claim[2].diagnosisCode=B01`."),
                    ("3 · Generate a value",
                     "Anything in `{{ }}` is worked out when the row runs: "
                     "`serviceDate={{DATE(YYYY-MM-DD)}}`. See the table below and Custom functions."),
                ], cols=3),
                table(("Write", "Gives"), [
                    ("notes=<empty>", "An empty element. Any case and bracket style works: `{EMPTY}`, `(empty)`, "
                                      "`[empty]`."),
                    ("<claim>=0", "No <claim> element at all."),
                    ("claim[1].diagnosisCode=A00", "The value in the first claim only (positions start at 1)."),
                ], weights=(2, 3)),
                note("`{valid}` and `{invalid}` are not implemented: they put an error text in the element "
                     "instead of a value. Write the value you want.", kind="warn"),
            ],
        },
        {
            "title": "Values you can generate",
            "lead": "All of these work in Test Data, Precondition and Variable_Definitions. The check columns "
                    "(Error Text, Field Value, Additional Reference, Objective) take only the ones with brackets, "
                    "and not VAR: see Placeholders in other columns.",
            "blocks": [
                table(("Write", "Gives", "Default"), [
                    ("{{DATE(YYYY-MM-DD)}}", "Today in the format you give.", "YYYY-MM-DD"),
                    ("{{DATETIME(format)}}", "Now, with the time. `{{NOW(format)}}` is the same.",
                     "YYYY-MM-DD HH:mm:ss"),
                    ("{{DATE_ADD(5,YYYY-MM-DD)}}", "Today plus 5 days.", "1 day"),
                    ("{{DATE_SUB(5,YYYY-MM-DD)}}", "Today minus 5 days.", "1 day"),
                    ("{{RANDOM(1,100)}}", "A whole number from 1 to 100.", "1 to 100"),
                    ("{{RANDOM_DECIMAL(1.0,9.9,2)}}", "A decimal in the range, with 2 decimals.", "1 to 100, 2"),
                    ("{{RANDOM_STRING(8,LETTERS)}}", "8 random characters. Types: ALPHANUMERIC, LETTERS, "
                                                     "UPPERCASE, LOWERCASE, DIGITS.", "8, ALPHANUMERIC"),
                    ("{{UUID()}}", "A new UUID. `{{UUID(short)}}` gives only its first part.", "full"),
                    ("{{SEQUENCE(key,start,prefix)}}", "A counter that goes up by one each time the same key is "
                                                       "used in the run.", "starts at 1"),
                    ("{{RUN_ID}}  {{TEST_INDEX}}", "The batch run's ID, and the row's number in the run.", ""),
                    ("{{TIMESTAMP}}", "Seconds since 1970 (Unix time).", ""),
                    ("{{VAR.name}}", "A variable set earlier in the row or chain.", ""),
                    ("{{VAR(name).CUSTOM.fn()}}", "Runs the function and saves the result as variable name.", ""),
                    ("{{CUSTOM.fn(args)}}", "A custom function. Over 80 of them: see Custom functions.", ""),
                    ("{{ENCODED_XML_Suffix}}", "The Raw_XML_Suffix column's content, base64-encoded.", ""),
                ], weights=(3, 5, 2), code_cols=(0,)),
                link("Browse the custom functions", "functions"),
            ],
        },
        {
            "title": "A worked example",
            "lead": "One Test Data cell, taken apart.",
            "blocks": [
                pairs([
                    ("<claim>=2", "Two <claim> elements."),
                    ("claim[1].diagnosisCode=A00.0", "The first claim gets A00.0."),
                    ("claim[2].diagnosisCode=B01", "The second claim gets B01."),
                    ("serviceDate={{DATE(YYYY-MM-DD)}}", "Today's date."),
                    ("requestId={{UUID()}}", "A fresh UUID."),
                    ("notes=<empty>", "notes is sent empty."),
                ], label="Test Data cell"),
            ],
        },
        {
            "title": "Placeholders in other columns",
            "lead": "Two engines read `{{...}}`, and each column uses one of them. A placeholder in a column that "
                    "doesn't take it is left as it is or fails the check.",
            "blocks": [
                table(("Column", "CUSTOM", "TEMPLATE, PRE_TEMPLATE", "VAR", "DATE(), RANDOM(), UUID()…",
                       "RUN_ID, TEST_INDEX, TIMESTAMP"), [
                    ("Test Data, Precondition, Variable_Definitions", "yes", "no", "yes", "yes", "yes"),
                    ("Error Text, Field Value, Additional Reference", "yes", "yes", "no", "yes", "no"),
                    ("Objective", "yes", "yes", "no", "yes", "no"),
                ], weights=(4, 2, 3, 2, 3, 3), code_cols=()),
                note("In the check columns a function must give text: the few custom functions that give a number "
                     "(marked on the Custom functions page) fail there. `RESPONSE.path` also works in Objective "
                     "lines of REST rows.", kind="warn"),
                cards([
                    ("Test Data columns",
                     "A placeholder that can't be worked out leaves `{ERROR: ...}` in the request, and the rest "
                     "of the cell is still applied."),
                    ("Check columns",
                     "A placeholder that can't be worked out stops that check with an error, so the row fails."),
                ]),
                table(("Write", "Reads"), [
                    ("{{TEMPLATE.Body.Request.PersonInfo.firstName}}", "A value from the request under test. "
                                                                      "Dotted names from the root."),
                    ("{{TEMPLATE.Body.Claims[2].claimID}}", "The 2nd <Claims>' claimID (positions start at 1)."),
                    ("{{PRE_TEMPLATE.PersonRegister.MemberID}}", "A value from a step that ran first, by its "
                                                                 "prefix."),
                    ("{{PRE_TEMPLATE.CocSubmittedResponse.path}}", "A REST step's response: its prefix plus "
                                                                   "Response (repeats: `CocSubmittedResponse[2]`)."),
                    ("{{RESPONSE.COCResults[1].FullPenalty}}", "The REST response under test, in Objective lines "
                                                               "only."),
                ], weights=(3, 2)),
                note("A wrong path stops the check with \"Cannot find the element in the template using variable "
                     "path\"; a wrong step name lists the steps the flow has. Each flow's step names are on the "
                     "Request flows page."),
                link("Open Request flows", "flows"),
            ],
        },
        {
            "title": "How a cell is applied",
            "blocks": [
                steps([
                    ("Split on `;`", "Only `;` separates entries. Commas and new lines are part of the value, and "
                                     "a value may contain `=`."),
                    ("Counts first", "`<element>=N` entries run before values, longest path first, so copies "
                                     "exist before you fill them."),
                    ("Then values", "Each `key=value` is applied, and `{{...}}` in it is worked out."),
                ]),
                note("A path that isn't in the template is skipped without an error. If a value didn't change, "
                     "check the spelling against the request in the report. A `{{...}}` that can't be worked out "
                     "leaves `{ERROR: ...}` in the request.", kind="warn"),
            ],
        },
    ],
}
