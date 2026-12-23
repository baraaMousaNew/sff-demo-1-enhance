"""Help page: CI/CD integration (run_tests.py)."""
from gui.help_render import cards, chips, code, note, table

# Every run_tests.py option; tests/test_help_pages.py checks this list against the script.
OPTIONS = (
    ("--excel PATH", "The Excel test file. Required.", "SOAP_EXCEL_FILE"),
    ("--sheets \"Sheet1, Sheet2\"", "Sheet names, comma-separated. Required.", "EXCEL_FILE_TEST_SHEETS"),
    ("--mode MODE", "system1_only, system2_only, both_systems or system1_both_envs. Default system2_only.",
     "SOAP_EXECUTION_MODE"),
    ("--sequence SEQ", "single_api or full_scenario. Default full_scenario.", "SOAP_EXECUTION_SEQUENCE"),
    ("--step-delay SECONDS", "Wait between the transactions of a full scenario. Default 0.", "SOAP_STEP_DELAY"),
    ("--env ENV", "Legacy system: pte or production. Default pte.", "TARGET_ENVIRONMENT"),
    ("--new-env ENV", "New system: test, dev, uat, stage or custom. Default test.", "NEW_TARGET_ENVIRONMENT"),
    ("--new-env-url URL", "The full URL to use with --new-env custom.", "NEW_TARGET_URL"),
    ("--assert-error-text", "Check Error Text.", "ASSERT_ERROR_TEXT"),
    ("--assert-object-element", "Check Object and Element.", "ASSERT_OBJECT_ELEMENT"),
    ("--assert-field-additional", "Check Field Value and Additional Reference.", "ASSERT_FIELD_ADDITIONAL"),
    ("--tc-ids \"TC001,TC002\"", "Run only these test case IDs.", "SPECIFIC_TEST_CASES"),
    ("--rule-ids \"R001,R002\"", "Run only rows with these Rule IDs.", "SPECIFIC_RULE_IDS"),
    ("--parallel", "Run in parallel with pytest-xdist.", ""),
    ("--workers auto|N", "Number of parallel workers. Default auto.", ""),
    ("--allure-dir DIR", "Where the Allure results go. Default allure-results.", ""),
    ("--generate-report", "Also build the HTML report (needs the Allure CLI).", ""),
    ("--report-dir DIR", "Where the HTML report goes. Default allure-report.", ""),
)

PAGE = {
    "id": "cicd",
    "title": "CI/CD integration",
    "group": "Reports & automation",
    "hint": "Run from the command line",
    "intro": "`run_tests.py` runs the same tests as the Batch tab without the app: it sets the same environment "
             "variables and starts pytest. Use it on your machine or in a pipeline.",
    "sections": [
        {
            "title": "Quick start",
            "blocks": [
                code("pip install -r requirements-ci.txt\n"
                     "python run_tests.py --excel path/to/tests.xlsx --sheets \"Sheet1\"",
                     label="Install, then run"),
                note("`requirements-ci.txt` leaves out the app's window packages, so it installs on a build "
                     "server."),
            ],
        },
        {
            "title": "Options",
            "lead": "Each option sets the environment variable the app sets, so you can also set those yourself "
                    "and call pytest directly: `python -m pytest utils/allure_wrapper.py --alluredir "
                    "allure-results`.",
            "blocks": [
                table(("Option", "Does", "Sets"), OPTIONS, weights=(3, 5, 3), code_cols=(0, 2)),
            ],
        },
        {
            "title": "Examples",
            "blocks": [
                code("python run_tests.py --excel tests/rules.xlsx --sheets \"Sheet1\" "
                     "--mode system2_only --new-env test --assert-error-text", label="System 2.0, test environment"),
                code("python run_tests.py --excel tests/rules.xlsx --sheets \"Sheet1, Sheet2, Sheet3\" "
                     "--parallel --workers 4", label="Several sheets in parallel"),
                code("python run_tests.py --excel tests/rules.xlsx --sheets \"Sheet1\" --rule-ids \"R001,R002\"",
                     label="Only some rules"),
                code("python run_tests.py --excel tests/rules.xlsx --sheets \"Sheet1\" --generate-report",
                     label="Run and build the HTML report"),
            ],
        },
        {
            "title": "The HTML report",
            "lead": "pytest writes Allure results (JSON) by itself. Turning them into a web page needs the Allure "
                    "command-line tool.",
            "blocks": [
                chips(["npm install -g allure-commandline", "brew install allure", "scoop install allure"],
                      label="Install the Allure CLI with one of"),
                code("allure generate allure-results -o allure-report --clean", label="Then build the report"),
                note("In a pipeline, build the report in its own step, so it is made even when tests fail."),
            ],
        },
        {
            "title": "Pipelines",
            "lead": "Two ready pipelines are in the repository. Both install `requirements-ci.txt`, run "
                    "`run_tests.py`, and upload the results and the HTML report even when tests fail.",
            "blocks": [
                cards([
                    ("GitHub Actions", "`.github/workflows/soap-tests.yml`. Secrets: Settings → Secrets and "
                                       "variables → Actions."),
                    ("Azure Pipelines", "`azure-pipelines.yml`. Secrets: Pipelines → Library → Variable Groups "
                                        "→ soap-test-secrets."),
                ]),
                table(("Name", "Holds", "Kind"), [
                    ("SOAP_ENDPOINT_URL", "The legacy (1.0) system's endpoint.", "secret"),
                    ("SOAP_ENDPOINT_URL_NEW", "The new (2.0) system's endpoint.", "secret"),
                    ("TEST_EXCEL_FILE", "The Excel test file's path.", "variable"),
                    ("TEST_SHEETS", "The default sheet names.", "variable"),
                ], weights=(3, 4, 2)),
                note("Never commit credentials: keep them as pipeline secrets.", kind="warn"),
            ],
        },
        {
            "title": "Exit codes",
            "lead": "pytest's codes, which pipelines read to pass or fail the step.",
            "blocks": [
                table(("Code", "Means"), [
                    ("0", "Every test passed."),
                    ("1", "One or more tests failed: the step fails."),
                    ("2", "The run was interrupted."),
                    ("4", "pytest was called wrongly."),
                    ("5", "No tests were found, e.g. a wrong sheet name or filter."),
                ], weights=(1, 6)),
            ],
        },
    ],
}
