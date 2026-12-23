"""Help page: REST transactions."""
import json

from gui.help_render import cards, chips, choice, code, link, note, pairs, project_file, steps, table, text


def variant_rows():
    """One row per variant in resources/rest/*.json, with the service's own description."""
    rows = []
    folder = project_file("resources/rest")
    for path in sorted(folder.glob("*.json")) if folder else ():
        try:
            variants = json.loads(path.read_text(encoding="utf-8")).get("variants", {})
        except (OSError, ValueError):
            continue
        for name, spec in variants.items():
            rows.append((f"Rest.Variant={name}", f"{path.stem}: {spec.get('description', '')}"))
    return rows

PAGE = {
    "id": "rest",
    "title": "REST transactions",
    "group": "Writing test cases",
    "hint": "JSON data and checks",
    "intro": "REST (JSON) rows use the same Excel columns, Objectives and reports as SOAP rows, and run from the "
             "Batch tab. This page covers only what is different: settings, JSON Test Data, and how to check a "
             "JSON response.",
    "sections": [
        {
            "title": "Before you run",
            "lead": "Pick the system and environment on the Batch tab as usual. REST adds these settings.",
            "blocks": [
                cards([
                    ("Environment",
                     "The System and environment pick the URL from `base_urls` in "
                     "`resources/rest/<service>.json`. A missing entry fails the row and says which one. Legacy "
                     "and Both systems need an `old_system` entry."),
                    ("Custom environment",
                     "Uses the scheme and host of your custom URL with the service's own path: "
                     "`https://myhost/v3/webservices.asmx` becomes `https://myhost/api/mdm`. The token URL "
                     "moves to the same host unless `token_urls` has a `custom` entry."),
                    ("Secrets",
                     "Client IDs, secrets and API keys are saved once in the Secrets tab, never typed here. "
                     "\"Secret 'X' is not set\" means: add a secret named X. An environment variable with the "
                     "same name wins."),
                    ("Different credentials per environment",
                     "Save `X@uat`, `X@pte` and so on, e.g. `REST_COC_CLIENT_ID@uat`. A run on that environment "
                     "uses it; other environments use plain `X`. Names: test, dev, uat, stage, custom, pte, "
                     "production."),
                ]),
                note("Full scenario sends the steps that come first (e.g. `mdm useradd` before `mdm reset`); "
                     "Single API sends only the request under test. Every flow's steps are on the Request flows "
                     "page."),
                link("Open Request flows", "flows"),
            ],
        },
        {
            "title": "Write Test Data for JSON",
            "lead": "Paths use dots and 1-based list positions. Separate entries with `;`.",
            "blocks": [
                table(("You write", "What gets sent", "Use it to"), [
                    ("username=HCP.X", "\"username\": \"HCP.X\"", "Set a value. The key is created if needed."),
                    ("licenses[2].facilityNameEn=X", "the 2nd licence's facilityNameEn",
                     "Reach a list item. `licenses.facilityNameEn` means the first item."),
                    ("username=<empty>", "\"\"", "Send an empty string. `{EMPTY}`, `(empty)`… work too."),
                    ("isLocked=<null>", "null", "Send JSON null."),
                    ("count={json:5}", "5", "Keep a number, `true`, `[]` or `{}` as JSON instead of text."),
                    ("amount={json:{{VAR.x}}}", "the number in VAR.x", "Placeholders inside are worked out first."),
                    ("<licenses[1]>=3", "3 licence items", "Repeat a list item; the copies are regenerated."),
                    ("<licenses[2]>=0", "the 2nd item removed", "Remove one list item."),
                    ("<passwordHash>=0", "the key removed", "Test a missing field (a whole list too)."),
                ], weights=(4, 3, 5), code_cols=(0, 1)),
                text("Templates can use the usual placeholders in any string: `{{CUSTOM.fn()}}`, `{{VAR.x}}`, "
                     "`{{VAR(x).CUSTOM.fn()}}`, `{{DATE(...)}}`. Values written in the template keep their JSON "
                     "type; placeholder results are text. A top-level `$vars` object holds helper variables that "
                     "are generated but not sent."),
                code('"$vars": {"password": "{{VAR(password).CUSTOM.generate_random_digit_string(12)}}"},\n'
                     '"passwordHash": "{{CUSTOM.md5_base64(VAR.password)}}"', label="Template example"),
            ],
        },
        {
            "title": "Shape the steps that run first",
            "lead": "Precondition entries start with the step's prefix. Values for the request under test go in "
                    "Test Data, never in Precondition.",
            "blocks": [
                pairs([
                    ("MdmUserAdd.username=HCP.X", "The useradd step that runs first creates user HCP.X."),
                    ("MdmUserAdd.<licenses[2]>=0", "That user gets one licence instead of two."),
                    ("CocResubmitted[2].ApplicationStatus=X", "A step that repeats is numbered from its second run."),
                ], label="Precondition examples"),
                text("A step's variables carry on to the next step, as for SOAP: `{{VAR(username)...}}` in "
                     "useradd is `{{VAR.username}}` in reset. A prefix that isn't a step of the flow fails the "
                     "row."),
            ],
        },
        {
            "title": "Check the response",
            "lead": "Choose what the Objective cell says to see when the row passes.",
            "blocks": [
                choice("Objective", [
                    ("Pass", [
                        cards([("Passes when", "The HTTP status is 2xx and no item in the response failed."),
                               ("Objective cell", "`Pass`")]),
                    ]),
                    ("Fail", [
                        cards([("Passes when",
                                "An item failed whose code equals the Rule ID column (when the service's response "
                                "profile has a code field). With Error Text on, its message must equal Error Text "
                                "too. Occurrences works as usual."),
                               ("Objective cell", "`Fail`, with the expected code in the Rule ID column")]),
                        note("An HTTP error with no items counts as one failure whose message is the response "
                             "body. Error Text can use `{{TEMPLATE.path}}` and `{{PRE_TEMPLATE.Prefix.path}}`."),
                    ]),
                    ("Warning / Notification", [
                        note("Not supported for REST: the row fails with \"not supported by response profile\". "
                             "Use Fail or assertion lines instead.", kind="warn"),
                    ]),
                    ("Assertion lines", [
                        text("Write one check per line. Every line is checked; a failing row lists all the lines "
                             "that didn't pass."),
                        code("HttpStatus - 422\nJson - results[1].status = FAILED\nError - passwordHash is required",
                             label="Objective cell"),
                        table(("Line", "Checks"), [
                            ("HttpStatus - 422", "The status code. Also `2xx`, or a list: `400, 422`."),
                            ("Json - <path> <operator> [value]", "A value in the JSON body (see paths below)."),
                            ("Header - Content-Type contains json", "A response header."),
                            ("Body - contains <text>", "The raw body text, for responses that aren't JSON."),
                            ("ResponseTime - < 2000", "The response time in milliseconds."),
                            ("No errors", "No failed item, using the service's response profile."),
                            ("ReasonCode - LAST_SENDER", "A failed item with this code."),
                            ("Error - passwordHash is required", "A failed item with this message."),
                        ], weights=(2, 3)),
                        chips(["=", "!=", "contains", "!contains", "matches", "in a, b, c", ">", ">=", "<", "<=",
                               "exists", "!exists", "empty", "!empty", "type number", "count = 2"],
                              label="Operators for Json lines"),
                        table(("Path", "Reaches"), [
                            ("results[1].status", "The first result's status. Lists need a position."),
                            ("results[*].status", "Every result's status: passes if any value passes."),
                            ("results[*].status all = SUCCESS", "Every value must pass."),
                            ("results[?username=HCP.X].status", "Results whose username is HCP.X."),
                            ("$", "The whole body."),
                        ], weights=(2, 3)),
                        note("Values are compared as text, so `received = 1` matches 1 and \"1\". A quoted value "
                             "must also be a JSON string: `id = \"5\"`. `<empty>` means exactly \"\" (the "
                             "`empty` operator also accepts null, [] and {}); `<null>` means JSON null. Values "
                             "can use `{{TEMPLATE.path}}` and `{{RESPONSE.path}}`."),
                    ]),
                ]),
                note("Both systems: each system's response is checked on its own. The report and row comparison "
                     "options don't apply to REST."),
            ],
        },
        {
            "title": "MDM",
            "lead": "Users, licences and passwords in MDM. Every MDM flow and its prefixes are on the Request "
                    "flows page.",
            "blocks": [
                cards([
                    ("The user that useradd creates",
                     "`HCP.AUTO-<digits>` with licences T001_Malaffi and T002_Malaffi. Later steps use "
                     "`{{VAR.username}}` and `{{VAR.license_1}}`."),
                    ("Single API",
                     "No user is created first: give `username=<existing user>` in Test Data."),
                    ("MDM users as SOAP senders",
                     "`mdm person register`, `mdm prior request`… create the users over MDM, then send the SOAP "
                     "chain logged in as them. The payer user (T001_Malaffi) sends Person Register, Prior "
                     "Authorization and Remittance Advice; the provider user (TF001_Malaffi) sends Prior Request "
                     "and Claim Submission."),
                    ("Overrides and logins",
                     "Your own entries win, e.g. `Body.UploadTransaction.login=X` or `Header.SenderID=Y`. With "
                     "USE_SPECIFIC_LOGIN on, the specific login is used but the users are still created. Single "
                     "API creates no users."),
                ]),
                table(("Transaction type", "Test Data / Precondition", "Objective"), [
                    ("mdm useradd", "licenses[1].facilityNameEn=<empty>", "Fail, Rule ID MISSING_FIELD"),
                    ("mdm licenseremove", "Precondition MdmUserAdd.<licenses[2]>=0", "Fail, Rule ID LAST_SENDER"),
                    ("mdm reset removed user", "", "Fail, Rule ID USER_NOT_ACTIVE"),
                    ("mdm bulk users insert", "<users[1].passwordHash>=0",
                     "HttpStatus - 422\nError - passwordHash is required"),
                ], weights=(3, 4, 4), code_cols=(0, 1)),
                link("See every MDM flow", "flows"),
            ],
        },
        {
            "title": "COC reconciliation",
            "lead": "Accela via Kong. You write the chain in the transaction name: the request under test, then "
                    "the steps before it in brackets, in order.",
            "blocks": [
                pairs([
                    ("coc approved (submitted)", "Submit, then approve."),
                    ("coc rejected (submitted > returned incomplete > resubmitted)", "Three steps, then reject."),
                    ("coc paid (submitted > approved)", "A details enquiry is added before the paid step."),
                    ("coc details enquiry (submitted!)", "`!` sends a step without stopping the chain if it fails."),
                ], label="Transaction type examples"),
                steps([
                    ("Person Register and Request COC", "Always sent first in full scenario, with the default "
                                                        "templates. Shape the member with `PersonRegister.` "
                                                        "entries."),
                    ("Your bracketed steps", "Each must succeed unless marked with `!`. A step's response is "
                                             "kept as `{{PRE_TEMPLATE.CocSubmittedResponse.path}}`."),
                    ("Details enquiry before the first paid step", "Every paid step pays the last enquiry's "
                                                                    "PayablePenalty. A second paid step gets no "
                                                                    "enquiry, since an enquiry on a paid COC "
                                                                    "fails."),
                    ("The request under test", "Checked against the Objective."),
                ]),
                cards([
                    ("Variables", "`{{VAR.coc_ref}}` (from Request COC), `{{VAR.emirates_id}}`, "
                                  "`{{VAR.app_ref}}` (one HSREC application for the whole chain), "
                                  "`{{VAR.case_ref}}` (manual actions), `{{VAR.payable_penalty}}`."),
                    ("Single API", "Only the request under test is sent: give it the COC reference, e.g. "
                                   "`COCReferenceNumbers[1]=1234567` or `COCs[1].COCReferenceNumber=1234567`."),
                    ("Status and actions are test data", "Override them like any value: `ApplicationStatus=FOO`, "
                                                         "`COCs[1].Actions={json:[\"PAID\",\"FREEZE\"]}`."),
                    ("Credentials and failures", "Secrets `REST_COC_CLIENT_ID` and `REST_COC_CLIENT_SECRET`. A "
                                                 "failed item is a COCResult with COCResultCode not 0: the code is "
                                                 "matched to Rule ID, COCResultDescription to Error Text."),
                ]),
                table(("Transaction type", "Data", "Objective"), [
                    ("coc approved (submitted > returned incomplete)", "", "Fail, Rule ID -106"),
                    ("coc paid (submitted)", "", "HttpStatus - 422\nJson - ResultCode = -10\nReasonCode - -117"),
                    ("coc submitted (submitted > rejected)", "ApplicationReferenceNumber=HSREC-NEW-1",
                     "Pass: a rejected COC can be submitted under a new application"),
                ], weights=(4, 3, 4), code_cols=(0, 1)),
                link("Open the COC builder in Request flows", "flows"),
            ],
        },
        {
            "title": "DB queries in a COC chain",
            "lead": "Some cases need the database changed between two requests, e.g. a validity date moved back. "
                    "Write `db <query>` as a bracketed step. The query is a file in `sql_templates/`, and its "
                    "values come from the chain so far. Full scenario only.",
            "blocks": [
                steps([
                    ("Connect first", "Connect on the Database tab before you start the run. The run uses the same "
                                      "server and login. A row with a DB step and no connection fails and says so. "
                                      "In CI the `IRIS_DB_*` pipeline variables give the connection."),
                    ("Name the query in the chain", "`coc details enquiry (submitted > details enquiry > db shift "
                                                    "validity date)` runs `sql_templates/**/shift_validity_date.sql` "
                                                    "after the enquiry."),
                    ("Its params are filled", "From the file's `-- param` lines, or from the Precondition "
                                              "(`DbShiftValidityDate.validity_date=2026-01-01`), then sent as bound "
                                              "parameters."),
                    ("Its row count is checked", "`-- expect_rows` (default `>=1`): a query that matches no row "
                                                 "fails the step. `db <query>!` may fail without stopping the "
                                                 "chain."),
                ]),
                code("-- param coc_ref       = {{VAR.coc_ref}}\n"
                     "-- param days          = -2\n"
                     "-- param validity_date = {{CUSTOM.shift_date(PRE_TEMPLATE.CocDetailsEnquiryResponse."
                     "COCResults[1].ValidityDate, PARAM.days)}}\n"
                     "-- expect_rows 1\n"
                     "UPDATE <Schema>.<Table> SET ValidityDate = :validity_date WHERE COCReferenceNumber = :coc_ref"),
                cards([
                    ("Param values", "Text, `{{VAR.<name>}}`, `{{PRE_TEMPLATE.<Step>.<path>}}` (a request, or a "
                                     "response as `<Step>Response`), `{{PARAM.<name>}}` (another param, so a row can "
                                     "change only `DbShiftValidityDate.days=-3`) or `{{CUSTOM.<function>(...)}}`, "
                                     "whose arguments can be `VAR.`, `PRE_TEMPLATE.` and `PARAM.` values. A param "
                                     "with an empty value must be given in the Precondition."),
                    ("Results", "Kept as `{{PRE_TEMPLATE.DbShiftValidityDateResponse.row_count}}` and, for a "
                                "SELECT, `rows[1].<COLUMN>`, for later queries and the Objective. The report shows "
                                "the SQL, the params and the result."),
                    ("Writing a query file", "One query per file, unique file names across folders. See "
                                             "`sql_templates/README.md`."),
                ]),
            ],
        },
        {
            "title": "Test Data options for any REST request",
            "lead": "These entries change how the request under test is sent and are not put in the body. A SOAP "
                    "request refuses them.",
            "blocks": [
                table(("Write", "Does"), [
                    ("Rest.RawBody=<text>", "Sends the text as the body, exactly as written (no `;` in it)."),
                    *variant_rows(),
                ], weights=(2, 4)),
                text("Each service's variants and their descriptions come from its "
                     "`resources/rest/<service>.json`, so this list is always current."),
            ],
        },
        {
            "title": "Add a REST transaction",
            "lead": "The same steps as a SOAP transaction.",
            "blocks": [
                steps([
                    ("JSON template", "Add `json_templates/<service>/<name>.json` and its line in `JSON_TEMPLATES` "
                                      "(`utils/template_generator/template_generator.py`)."),
                    ("Name and prefix", "Add the name to `RequestsName`, and a prefix to `RequestPrefix` if it can "
                                        "be a step."),
                    ("Sender", "A Send class (name, path, method, response_profile) in "
                               "`utils/request_sender/send_mdm_request.py` or `send_coc_request.py`."),
                    ("Mapper", "In `request_mapper.py`: `request = Step.of(name, sender)`, plus `steps = (...)` "
                               "for what runs first (see `MdmLicenseAddRemovedUser`), and its line in "
                               "`REQUEST_MAPPERS`."),
                    ("Help and docs", "Run `python tools/flow_table.py` and `python tools/flow_catalog.py`."),
                ]),
                note("A new service is a new `resources/rest/<service>.json` with base_urls, auth (none, "
                     "static_headers or oauth2_client_credentials) and response_profiles, plus a Send base class "
                     "with `service = \"<service>\"`. The secrets it names appear in the Secrets tab by "
                     "themselves. For a SOAP sender see \"Adding a transaction\" in "
                     "`docs/request_mapper_transaction_flows.md`."),
            ],
        },
    ],
}
