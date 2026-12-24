"""Help page: global variables ({{GLOBAL.name}}, the Variables tab, utils/global_variables.py)."""
from gui.help_render import cards, code, note, pairs, steps, table, text

PAGE = {
    "id": "variables",
    "title": "Global variables",
    "group": "Writing test cases",
    "hint": "Values many cases share",
    "intro": "A value many test cases use, such as a payer code, a license or a number of days, goes in the "
             "Variables tab once. Cases read it as `{{GLOBAL.name}}`. When it changes, change it there and every "
             "case uses the new value on its next run.",
    "sections": [
        {
            "title": "Add one",
            "blocks": [
                steps([
                    ("Open the Variables tab", "Click Add variable and type a name: letters, digits and `_`, not "
                                               "starting with a digit. Names ignore case."),
                    ("Give it values", "The first value serves every environment. Click + Environment value to "
                                       "give an environment a value of its own, which wins there."),
                    ("Save", "Runs started after saving use the new values. The values are saved in "
                             "`resources/global_variables.json`. Commit that file so teammates and CI use them too."),
                ]),
                text("To check what a run will read, pick an environment next to \"Show the values a run against\". "
                     "The line under each variable shows that environment's value, and whether it is the "
                     "environment's own value or the one for every environment."),
            ],
        },
        {
            "title": "Every environment, or one environment",
            "lead": "A run uses its environment's own value when there is one, and the value for every environment "
                    "otherwise.",
            "blocks": [
                table(("Variable", "For every environment", "Own values", "Run against uat reads",
                       "Run against test reads"), [
                    ("payer_code", "A001", "uat: B002", "B002", "A001"),
                    ("license", "T001", "none", "T001", "T001"),
                    ("stage_only_id", "(empty)", "stage: 77", "fails: no value", "fails: no value"),
                ], weights=(3, 3, 3, 3, 3), code_cols=(0,)),
                pairs([
                    ("Batch, Assertion, CI", "The 2.0 environment picked in the tab, or `run_tests.py --new-env`: "
                                             "test, dev, uat, stage, custom."),
                    ("Manual, E2E", "The environment of the URL picked from the list: test, dev, uat, stage for "
                                    "2.0 URLs, pte and production for 1.0 URLs. A URL typed by hand has no "
                                    "environment, so only the values for every environment are used."),
                ], label="Which environment a run uses"),
            ],
        },
        {
            "title": "Where to write it",
            "blocks": [
                table(("Where", "Example"), [
                    ("XML or JSON template", "<PayerID>{{GLOBAL.payer_code}}</PayerID>"),
                    ("Test Data", "Header.ReceiverID={{GLOBAL.payer_code}}"),
                    ("Variable_Definitions", "payer={{GLOBAL.payer_code}}   or   {{VAR(payer).GLOBAL.payer_code}}"),
                    ("Objective, Error Text, Field Value", "Claim.PayerID={{GLOBAL.payer_code}}"),
                    ("SQL file param", "-- param days = {{GLOBAL.validity_shift_days}}"),
                    ("Function argument", "{{CUSTOM.shift_date(PRE_TEMPLATE.X.ValidityDate, GLOBAL.days)}}"),
                ], weights=(2, 5), code_cols=(1,)),
                cards([
                    ("Not set", "A `{{GLOBAL.x}}` with no variable of that name, or no value for the run's "
                                "environment, fails the row with \"Global variable 'x' is not set\" or \"... has "
                                "no value for environment 'uat'\"."),
                    ("Not secret", "Global variables are saved as plain text in the project. Put passwords and "
                                   "API keys in the Secrets tab instead."),
                ]),
                note("A value used as a function argument cannot contain a comma: the function would read it as "
                     "two arguments.", kind="warn"),
                code('{\n  "version": 1,\n  "variables": {\n    "payer_code": {"value": "A001", '
                     '"environments": {"uat": "B002"}}\n  }\n}', label="resources/global_variables.json"),
            ],
        },
    ],
}
