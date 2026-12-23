# REST Transactions: Design

How the framework sends and asserts REST requests (MDM Users API, COC Reconciliation), next to the SOAP ones. The
history of how this design got here is in git; this document describes what the code does now.

## Overview

REST transactions are built exactly like SOAP ones. The only REST-specific parts are the service settings, the JSON
template pipeline, the sender base class and the JSON asserter.

| Part | SOAP | REST |
|---|---|---|
| Request name | `RequestsName` / `RequestPrefix` | same enums (`mdm useradd`, `MdmUserAdd`, ...) |
| Routing | `REQUEST_MAPPERS` in `request_mapper_context.py` | same |
| Mapper | `ChainMapper` subclass in `request_mapper.py`: `steps`, then `request` | same; SOAP and REST steps can be mixed in one chain |
| Template | `GetRequestTemplate` → XML decorator chain | `GetRequestTemplate` → `JSON_TEMPLATES` → JSON decorator chain (`JsonTemplateBuilder`) |
| Sender | `SoapUploadSender` / `SoapMethodSender` subclass in `send_request.py` | `SendRestRequest` subclass (service, method, path, response profile) in `send_mdm_request.py` / `send_coc_request.py` |
| Prerequisite check | `XMLAsserterContext(r).assert_no_errors()` | `JsonAsserterContext(r, profile).assert_no_errors()` |
| Asserter | `XMLAsserterContext` | `JsonAsserterContext`, chosen by `asserter_for(sender)` |

Code layout:

```
resources/rest/<service>.json          # service settings: base URLs, auth, headers, response profiles, variants
json_templates/<service>/*.json        # request templates
utils/rest/
    registry.py                        # loads and validates resources/rest/*.json
    base_url_resolver.py               # (system, environment) -> base URL / token URL
    rest_client.py                     # HTTP transport (sibling of APIClient), RawBody
    send_rest_request.py               # SendRestRequest(SendDualSystemRequest)
    auth/                              # AuthProvider, NoAuth, StaticHeadersAuth, OAuth2ClientCredentials, factory
    response/                          # json_path, ResponseInterpreter, NormalizedResponse
utils/template_generator/json_template/ # JsonTemplateBuilder and its decorators
utils/request_sender/send_mdm_request.py, send_coc_request.py   # the senders
utils/asserter/json_asserter.py        # JsonAsserterContext / JsonSingleAsserter
utils/asserter/rest_checks/            # profile-free assertion lines (HttpStatus, Header, Json, Body, ResponseTime)
utils/secret_store/                    # the Secrets tab's store and get_secret()
```

---

## Service settings

Each `resources/rest/<service>.json` describes one service; all files are loaded and checked at start-up
(`utils/rest/registry.py`). Adding a service means adding a file.

```jsonc
{
  "service": "mdm",
  "base_urls": {                       // system -> environment -> URL. A missing entry is a clear runtime error.
    "new_system": { "default": "https://.../api/mdm", "test": "...", "uat": "..." }
    // "old_system": { ... }  only if the service exists on the legacy system too
  },
  "auth": {
    "type": "oauth2_client_credentials",
    "token_urls": { "new_system": { "default": "https://.../oauth2/token" } },
    "client_id_env": "REST_MDM_CLIENT_ID",           // or "client_id": "<value>"; exactly one of the two
    "client_secret_env": "REST_MDM_CLIENT_SECRET",   // the secret itself is never stored in the repo
    "scope": "users.write"
  },
  "default_headers": { "Content-Type": "application/json" },
  "response_profiles": {
    "mdm_credentials": {
      "outcomes": "results",                 // array of per-item results
      "success_field": "status",
      "success_values": ["SUCCESS"],
      "code_field": "reasonCode",
      "message_field": "message",
      "context_fields": ["requestId", "username", "licenseNumber"]
    },
    "mdm_bulk": {
      "root_success_field": "status",        // top-level success flag
      "root_success_values": ["0"],
      "outcomes": "errors",                  // only failed items are listed
      "outcomes_are_failures": true,
      "message_field": "message",
      "context_fields": ["index", "username"]
    }
  }
}
```

| Key | Meaning |
|---|---|
| `service` | The name senders refer to (`service = "mdm"`). Must be unique across files. |
| `base_urls` | `old_system` / `new_system` → environment → URL. See [environment selection](#sending). |
| `auth` | `type`: `none`, `static_headers` or `oauth2_client_credentials`, plus that type's settings. |
| `default_headers` | Sent with every request. |
| `response_profiles` | How to read success, codes and messages out of a response ([assertion](#assertion)). Fields: `outcomes`, `outcomes_are_failures`, `success_field` + `success_values`, `code_field`, `message_field`, `context_fields`, `root_success_field` + `root_success_values`, optional `interpreter`. |
| `variants` | Other auth settings or headers for one test case ([below](#service-variants)). |
| `verify_tls`, `timeout` | Optional: TLS verification (default `false`) and timeout in seconds (default `30`). |

Loading fails with a clear message on invalid JSON, a missing required field, empty `base_urls`, a duplicate
service name, a profile with a success field but no success values, and an unknown variant key.

### Service variants

A service can list `variants`: the same service (same URLs and response profiles) with other auth settings or extra
headers. A test case picks one for its request under test with the Test Data entry `Rest.Variant=<name>`; the steps
sent before it keep the normal settings. `Rest.Variant` works on any REST request under test (`ChainMapper`). It is
refused on a SOAP request under test. `RestService.variant(name)` builds it, and `required_secrets()` lists the
secrets variants read too, so the Secrets tab shows them.

```jsonc
"variants": {
  "read_only":    { "auth": { "scope": "coc.reconciliation.read" } },          // merged over "auth"
  "no_token":     { "auth": { "type": "none" } },                              // another type replaces "auth"
  "sff_headers":  { "auth": { "scope": "coc.reconciliation.read" },
                    "headers": { "X-SFF-Scopes": "coc.reconciliation.write" } }, // added to default_headers
  "wrong_secret": { "auth": { "client_secret_env": null, "client_secret": "wrong" }, // null removes a setting
                    "token_errors_as_response": true }
}
```

| Key | Meaning |
|---|---|
| `auth` | Settings merged over the service's `auth` (`null` removes one). With a different `type`, it replaces `auth`. |
| `headers` | Headers added to `default_headers`. |
| `token_errors_as_response` | A failed token request does not fail the row: the token endpoint's response (e.g. `401 {"error": "invalid_client"}`) becomes the response under test, and the request itself is not sent. |
| `description` | Free text. |

The variants shipped in `resources/rest/coc.json` and what they test: `read_only` / `write_only` (one scope, 403 / -8),
`no_token`, `malformed_token`, `invalid_signature` (a well-formed JWT that is not expired, signed by no Shafafiya key),
`expired_token` (secret `REST_COC_EXPIRED_TOKEN[@env]` holding `Bearer <token>` of a real token whose `expires_in` has
passed; it stops being a valid "expired" test only if the signing key is rotated) — all 401 / -1 — `form_credentials`
(client credentials as form fields), `correlation_id` (a fixed `X-Correlation-ID` to check it is echoed),
`sff_headers` (spoofed gateway headers must not grant a scope), `wrong_secret` and `unknown_client` (token endpoint
`invalid_client`).

---

## JSON templates

`JsonTemplateBuilder` composes a decorator chain with the **same contract** as the XML one
(`create_template(request_name, template, …) -> (template, results, live_data)`), so it slots into the existing model:

```
LoadJsonTemplate → CollectJsonVariables → GenerateVariablesValues (reused) →
ReplaceJsonVariables → ApplyJsonLiveData → (mapper checks that all live data was consumed, as SOAP does)
```

- **Placeholders** are unchanged: any string value can hold `{{CUSTOM.fn()}}`, `{{VAR.x}}`, `{{VAR(x).CUSTOM.fn()}}`
  or built-ins. Variable records are the same dicts `VariableProcessor` already handles. `tag_location` is a JSON
  path instead of an Element.
- **Paths** (shared `json_path.py`) use dot notation with **1-based** indices, matching the existing XML convention
  (`claim[2].ID`): `licenses[2].facilityNameEn`. A bare `licenses.x` means `licenses[1].x`. The root is the body
  itself; there is no root-tag prefix.

**Test-data (live data) syntax for JSON.** The existing syntax works, plus JSON-only literals:

| Test data | Effect |
|---|---|
| `username=HCP.X` | Set a string value (creates the key if its parent exists) |
| `username=<empty>` | `""` (any bracket style and case: `{empty}`, `(EMPTY)`, `[empty]`) |
| `username={{CUSTOM.fn(value)}}` | Same semantics as XML (`value` = current value) |
| `isLocked=<null>` | JSON `null` (any bracket style and case, like `<empty>`) |
| `isLocked={json:true}` / `count={json:5}` / `licenses={json:[]}` | Raw JSON literal (type-changing negative tests) |
| `<licenses[1]>=3` | Repeat the 1st licence object so there are 3. Each copy is regenerated from the template, as XML does. |
| `<passwordHash>=0` | **Remove** the key. Without an index this removes the whole key, even a list (`<licenses>=0`). With an index (`<licenses[2]>=0`) it removes one item. |
| `<licenses>=3` | With N > 0, a bare list key means its 1st item. `=1` only checks the item exists. |

Anything that doesn't match a path is left over and reported with the existing "Live data not fully consumed" error.

**Typing.** Template literals keep their JSON types. Placeholder results are strings. To send another type, use a
`{json:…}` literal in the test data.

**Helper variables (`$vars`).** A top-level `"$vars"` object holds placeholders that are evaluated like any other
(in document order, so put it first) but removed before the body is sent. Use it for values that later placeholders
or steps need but the API must not receive, e.g. a plain password:
`"$vars": {"password": "{{VAR(password).CUSTOM.generate_random_digit_string(12)}}"}` with
`"passwordHash": "{{CUSTOM.md5_base64(VAR.password)}}"`. Test data can't target `$vars` paths.

---

## Sending

### `SendRestRequest`

The base class of every REST sender (`utils/rest/send_rest_request.py`). A sender is a few lines:

```python
class SendMdmUserAdd(SendMdmRequest):          # SendMdmRequest: service = "mdm", method = "POST",
    name = "MDM User Add"                      #                 response_profile = "mdm_credentials"
    path = "/users/credentials/useradd"
```

It is built as `Sender(template, live_data)` like a SOAP sender and implements the same four system methods, so
`SendRequestContext` dispatch, the step delay and every execution mode work unchanged:

| Method | Behaviour |
|---|---|
| `send_request_new_system()` | Resolve `base_urls.new_system[env]`, auth, send |
| `send_request_old_system()` | Same with `old_system`. If the service has none, raise `"<service> has no legacy (old_system) endpoint"` |
| `send_request_dual_systems()` | Send to both and return `[old, new]`, the same shape SOAP uses |
| `send_request_dual_old_system()` | Legacy production, then PTE. Raises unless the service defines `old_system` |

Live data left over after the template is built fails the row with "Live data not fully consumed", as for SOAP.

**Environment selection** (`utils/rest/base_url_resolver.py`):

- **`new_system`:** the environment comes from `NEW_TARGET_ENVIRONMENT` (default/dev/uat/stage/custom). Unset means
  `default`. A missing entry is an error that names the file and key to add. For `custom`, REST shares the SOAP
  custom URL (`NEW_TARGET_URL`): its scheme and host replace those of `base_urls.new_system.default`, keeping that
  entry's path (e.g. `https://myhost/v3/webservices.asmx` -> `https://myhost/api/mdm`).
- **`old_system`:** uses `production` when `TARGET_ENVIRONMENT` is production, otherwise `pte`, which is the SOAP
  senders' rule. A single `default` entry serves both. The legacy env pair (dual old) sends to `production` and then
  `pte`.
- **OAuth token URL:** resolved the same way. With `custom`, it uses a `custom` entry in `token_urls` if there is one,
  otherwise the `default` token URL moved to the custom URL's scheme and host, keeping its path
  (`https://myhost/v3/webservices.asmx` -> `https://myhost/oauth2/token`). The token request still uses the
  service's client ID and secret.
- **Optional per-service keys:** `verify_tls` (default `false`) and `timeout` in seconds (default `30`).

### `RestClient`

A thin `requests` wrapper, the sibling of `APIClient`. It returns **the same dict keys** as `APIClient`
(`status_code`, `content`, `response_time`, `timestamp`, `success`, `request_headers`, `response_headers`) plus
`request_body` and `url`. Code that consumes responses generically keeps working. Header values for
`Authorization` are masked in the returned `request_headers`.

### Auth (Strategy + Factory)

```python
class AuthProvider(ABC):
    def apply(self, headers: dict, system: str) -> None: ...   # mutate outgoing headers
    def on_unauthorized(self, system: str) -> bool: return False   # optional hook: True = refreshed, retry once
```

- `NoAuth`, `StaticHeadersAuth` (headers from config or env, e.g. `X-SFF-*` for direct calls), and
  `OAuth2ClientCredentials`.
- `OAuth2ClientCredentials` sends `client_credentials` with HTTP Basic (`client_id:secret`), or as form fields with
  `"client_auth": "form"`. It caches the token **per worker process** keyed by `(token_url, client_id, scope,
  client_auth, secret source)`, so a variant with another scope or secret never reuses another variant's token, and
  refreshes it 60 s before `expires_in` runs out. On a `401`, it refreshes once and retries once.
- A token endpoint error raises `TokenRequestError` (an `AuthError`) carrying the response in `RestClient`'s shape;
  `SendRestRequest` returns it as the response under test when the service variant says `token_errors_as_response`.
- A body can be a `RawBody` (a `str` subclass, `utils/rest/rest_client.py`): it is sent exactly as written, e.g. a
  body that is not valid JSON (Test Data `Rest.RawBody=...` on any REST request under test).
- `AuthProviderFactory` maps `auth.type` to a class through a registration dict. **A new scheme means a new class plus
  one line in that dict.**
- The client ID comes from either `client_id` (the value, in the file) or `client_id_env` (a secret name, see
  ([Secrets](#secrets))); a service gives exactly one. MDM uses `client_id_env: REST_MDM_CLIENT_ID`, so no MDM credential is in the
  repo.
- The secret is read by the name in `client_secret_env` ([Secrets](#secrets)). If it's missing, the error names it. A literal
  `client_secret` is accepted too, only for a deliberately wrong secret in a test variant.

### Allure attachments

These reuse the existing IDs, so `csv_custom_report.py` and `azure_reporting.py` pick REST steps up with no changes:

| Attachment | Old system | New system | Type |
|---|---|---|---|
| URL + method | `502a68` | `1dac54` | TEXT (`URL: …\nMethod: POST`) |
| Request body | `98efcb` | `98efcb` | JSON |
| Response | `33a829` | `a4b5d4` | JSON (falls back to TEXT if the body isn't JSON) |

---

## Mappers and chains

A REST transaction is a `ChainMapper` like any other ([flows doc](request_mapper_transaction_flows.md)):

```python
MDM_USERADD = Step.of("mdm_useradd", SendMdmUserAdd)      # template name and prefix from RequestsName / RequestPrefix

class MdmLicenseAddRemovedUser(MdmLicenseAdd):
    steps = (MDM_USERADD, MDM_USERREMOVE)                  # sent first in a full scenario; each must succeed
```

- **Variables carry over between steps, REST or SOAP.** Every step's template is built with the `variables` list the
  steps before it produced. JSON placeholders produce the same records as XML ones (only `tag_location` differs: a
  JSON path instead of an Element), so `{{VAR.username}}` in a SOAP template or test data finds a value a REST step
  generated, and the other way round. Names are global for the chain and the latest definition wins, so name
  variables so they don't shadow each other unintentionally (`mdm_username`, not `eid`). A value reaching XML is
  text.
- **Values read from responses** go through the `after_step(step, response, variables)` hook (COC reads `coc_ref`
  and `payable_penalty` this way). `initial_variables()` and `live_data_for(step, live_data)` are the other hooks.
- **Precondition entries** take the step's prefix (`MdmUserAdd.licenses[1].facilityNameEn=X`); a repeated step takes
  `[n]`. An entry for no step of the flow fails the row, in both execution sequences.
- **A failing step stops the chain** before the request under test (unless the step is `may_fail`).
- **The asserter follows the request under test**: `ChainMapper.create_asserter` calls `asserter_for(request.sender)`,
  JSON with the sender's response profile for REST, XML for SOAP. A chain ending in a SOAP request is asserted like
  any SOAP row.
- **Each REST step's response** is recorded in `template_flow` as `<prefix>Response` (numbered like the templates),
  so Objective lines can read it (`{{PRE_TEMPLATE.MdmUserAddResponse.results[1].username}}`).
- **`Rest.RawBody=<text>`** in Test Data sends `<text>` as the body as is (e.g. invalid JSON; it cannot contain `;`).

---

## Assertion

### Asserter interface

`AbstractAsserterContext` (`utils/asserter/abstract_asserter_context.py`) has the three methods the runner calls:
`assert_error_exists`, `assert_error_doesnt_exist` and `custom_assert`. `XMLAsserterContext` and
`JsonAsserterContext` both implement it, and `allure_wrapper.py` only calls `request.create_asserter(response)`, so
the runner does not know which protocol it is asserting.

### `ResponseInterpreter`: making assertions service-agnostic

A response profile ([service settings](#service-settings)) turns any JSON response into one normalized model. The asserter only ever sees this model:

```python
@dataclass
class Outcome:  success: bool; code: str | None; message: str | None; context: dict
@dataclass
class NormalizedResponse:  http_status: int; root_success: bool | None; outcomes: list[Outcome]; body: Any
```

A new response shape needs a new profile in JSON, not new code. If a service ever needs logic a profile can't
express, it gets a new `ResponseInterpreter` subclass, chosen by an optional `"interpreter"` key.

### Objective mapping

| Objective | REST rule |
|---|---|
| `Pass` | HTTP 2xx, `root_success` not `False`, and **no** failed outcome |
| `Fail` | At least one failed outcome (or a non-2xx HTTP status) that matches the test case: **Rule ID** is compared to `code` (when the profile has `code_field`) and **Error Text** to `message` (when `ASSERT_ERROR_TEXT` is on; uses the same comparison as SOAP, `ErrorTextProcessor`/`text_similarity`). Empty columns aren't checked. |
| `Warning` / `Notification` | No REST equivalent by default, so the asserter fails with *"Objective X is not supported by response profile Y"*. (A profile can map extra `success_values` to these later.) |
| anything else | `custom_assert`, see below |

`assert_object_element` and `assert_field_additional` are accepted and ignored. That keeps the interface
substitutable (LSP) without inventing meanings for them.

### Profile-based `custom_assert` lines

| Line | Check |
|---|---|
| `HttpStatus - 422` | HTTP status code |
| `No errors` | Same as `Pass` |
| `ReasonCode - LAST_SENDER` | Some failed outcome has this code |
| `Error - <text>` | Some failed outcome's message matches the text |
| `Response - path=value;path2=value` | JSON path assertions on the raw body (`results[1].status=SUCCESS`, `received=1`). Kept for existing rows; new rows should use `Json` lines |

**Dual-system responses** (`[old, new]`) are checked per system with the existing `system_index` labelling, the
same way `XMLAsserterContext` dispatches.

### Profile-free assertion lines

**Why.** The profile-based lines are tied to MDM's response shape. `ReasonCode` and `Error` only read what a response
profile extracts, and `Response - path=value` is the only generic check: equality only, compared as text, no
wildcards, and it breaks when a value contains `;` or `=`. A tester can't say "some item has this username", "this
key is absent", "the header is JSON" or "the response is under 2 s" for an API with a different shape.

**Goal.** A set of custom-assert lines that work on the **raw response** (status, headers, body, timing) of any REST
API, with no response profile involved. The profile-based lines (`No errors`, `ReasonCode`, `Error`) and the
`Pass`/`Fail` objectives are unchanged.

#### Lines

One check per line in the Objective cell, keeping the existing `Keyword - arguments` convention. Keywords are
matched case-insensitively, ignoring spaces.

| Line | Checks |
|---|---|
| `HttpStatus - 201` | Exact status (unchanged) |
| `HttpStatus - 2xx` / `HttpStatus - 400, 422` | Status class, or one of a list |
| `Header - <name> <op> <value>` | A response header (name matched case-insensitively) |
| `Json - <path> <op> [<value>]` | A value in the JSON body ([paths](#paths), [operators](#operators)) |
| `Body - <op> <value>` | The raw body text, for non-JSON responses (`contains`, `matches`, `=`) |
| `ResponseTime - < 2000` | Milliseconds, from `response_time` that `RestClient` already records |
| `Response - path=value;path2=value` | Kept as is for existing rows; new rows should use `Json` |

Example Objective cell:

```
HttpStatus - 200
Header - Content-Type contains application/json
Json - results count = 2
Json - results[*].status all = SUCCESS
Json - results[?username={{TEMPLATE.username}}].reasonCode = LAST_SENDER
Json - results[1].password !exists
ResponseTime - < 3000
```

Values in a line may use placeholders, resolved before the check runs: `{{TEMPLATE.path}}` (the request sent),
`{{PRE_TEMPLATE.<Prefix>.path}}` (an earlier step's request), `{{PRE_TEMPLATE.<Prefix>Response.path}}` (an earlier REST
step's response: `_send_step` records each REST step's JSON response as `<Prefix>Response`, numbered like the
templates, e.g. `CocSubmittedResponse[2]`), `{{RESPONSE.path}}` (this response, to compare two of its fields) and
`{{CUSTOM.fn(...)}}`, whose arguments may be `TEMPLATE.` / `PRE_TEMPLATE.` / `RESPONSE.` paths:

```
Json - COCResults[1].PayablePenalty = {{CUSTOM.apply_discount(RESPONSE.COCResults[1].FullPenalty, RESPONSE.COCResults[1].ReconciliationDiscountRate)}}
Json - COCResults[1].FullPenaltyBeforeAdjustment = {{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].FullPenalty}}
```

#### Paths

The same `json_path` syntax as test data (dot notation, 1-based indices), plus two selectors that are **only valid in
assertions**:

| Selector | Meaning | Example |
|---|---|---|
| `[*]` | Every item of the list | `results[*].status` |
| `[?key=value]` | Items whose `key` equals `value` (compared as text) | `users[?username=HCP.AUTO-1].licenses` |

- A selector path resolves to **zero or more** values. A path without selectors resolves to exactly one value or is
  missing.
- **Strict traversal:** going through a list without an index or selector is an error
  (`'results' is a list; use results[n], results[*] or results[?key=value]`). This replaces the template engine's
  "a bare list key means item 1" for `Json` lines, which can make an assertion pass against the wrong item. The
  legacy `Response` line keeps its old behaviour.
- The empty path `$` means the whole body (`Json - $ type array`).

#### Operators

| Operator | Passes when | Value |
|---|---|---|
| `=` / `!=` | Equal / not equal | required |
| `contains` / `!contains` | Text contains the value; for an array, an element equals it | required |
| `matches` | Full regex match (Python `re.fullmatch`) on the text | required |
| `in` | Equal to one of a comma-separated list | required |
| `>` `>=` `<` `<=` | Numeric comparison (fails clearly if either side isn't a number) | required |
| `exists` / `!exists` | The path resolves / doesn't resolve | none |
| `empty` / `!empty` | `null`, `""`, `[]` or `{}` / anything else | none |
| `type` | One of `string`, `number`, `integer`, `boolean`, `null`, `array`, `object` | required |
| `count <op>` | Applied to the number of values: the list length for a plain path, the number of matches for a selector path | required |

**Value comparison.**

- The actual value is rendered as text the way `Response` does today (`true`, `null`, `5`, strings as-is), and an
  unquoted expected value is compared with that text. `received = 1` passes for `1` and `"1"`.
- A value in double quotes must also be a JSON **string**: `id = "5"` fails on the number `5`. Use `= ""` for an
  empty string.
- `<empty>` and `<null>` mean the same as in Test Data (any bracket style and case, via
  `common_variables.enclosed_keyword`): `= <empty>` is exactly `""` and `= <null>` is exactly JSON `null`, never
  the text `"null"`. They also work with `!=` and `in`, and in the legacy `Response - path=<empty>` line. Other
  bracketed text (`<other>`) stays a literal.
- Everything after the operator is the value, untouched: spaces, `;`, `=` and `-` are all allowed.
- Values go through `ErrorTextProcessor` first, so `{{TEMPLATE.x}}`, `{{PRE_TEMPLATE.<Step>.x}}` and
  `{{CUSTOM.fn()}}` work as they do in `Error -` lines.

**Quantifiers for selector paths.** By default a selector path passes when **any** value passes (`!exists` passes
when there are none). Write `all` before the operator to require every value to pass; an empty match then fails
rather than passing vacuously (`results[*].status all = SUCCESS`).

**Parsing.** `<path>` is the first whitespace-delimited token. Then an optional `all`, then the operator (the
longest match from the table), then the value (the rest of the line, trimmed). A malformed line fails the test with
the expected format, as the SOAP lines do.

#### Reporting

- Each line is its own Allure step, `Assert <line> in system N`. It attaches the expected value, the actual value(s)
  with their concrete paths (`results[2].status = FAILED`) and the pretty response.
- **All lines are evaluated before failing**, and the failure lists every line that didn't pass. A REST response is
  cheap to check again, and seeing every mismatch in one run saves reruns. (SOAP `custom_assert` stops at the first
  failure; this deliberately differs.)
- Failures carry the usual `System N Failure` tag, so CSV/Azure reporting and ADO dedup are unaffected.
- New attachment IDs: `b81d4c` (HTTP status), `c41e07` (header), `7a9d52` (JSON path), `e2f610` (body), `5b83cd`
  (response time). The legacy `Response` line keeps `a3f8b1`. HTTP status no longer shares `f3a1c9` with the SOAP
  "Check error code" attachment, so ADO bugs label it correctly.
- Every line is parsed before any runs, so a malformed line fails the row straight away
  (`Invalid assertion '<line>': ...`) with nothing half-reported.
- The final failure reads `N of M assertion line(s) failed in system S`, then `[line]` + reason / expected / actual
  for each failed line. Profile-based lines (`No errors`, `ReasonCode`, `Error`, `Response`) take part in the same
  collection; they're only tagged once, at the end.

#### Code layout

```
utils/rest/response/json_path.py        # + select(doc, path) -> list[(concrete_path, value)] for [*] / [?k=v];
                                        #   get/set/remove/repeat unchanged (templates keep their semantics)
utils/asserter/rest_checks/
    __init__.py                         # Check, CheckResult, LineFormatError, ResponseView, parse_line
    response_view.py                    # ResponseView: status, headers (case-insensitive), body, is_json, time_ms;
                                        #   built from the raw response dict only (no profile)
    operators.py                        # name -> Operator(compare(actual, expected) -> bool, needs_value)
    checks.py                           # Check ABC: evaluate(view) -> CheckResult(passed, expected, actuals, detail)
                                        #   HttpStatusCheck, HeaderCheck, JsonPathCheck, BodyCheck, ResponseTimeCheck
    line_parser.py                      # keyword registry: "header" -> HeaderCheck.parse, ...
```

`HttpStatus` moved from `JsonSingleAsserter` into `HttpStatusCheck`; its message (`HTTP status is incorrect`) and
attachment ID are unchanged.

- `JsonSingleAsserter.custom_assert` keeps `No errors`, `ReasonCode` and `Error` (profile-based) and hands every
  other line to `line_parser.parse(line)`. It runs the resulting checks and reports them as described under [Reporting](#reporting).
- A new keyword is a new `Check` class plus one registry line. A new operator is one entry in `operators.py`. The
  asserter and the parser don't change.
- `ResponseView` is built from the response dict `RestClient` already returns (`status_code`, `response_headers`,
  `content`, `response_time`), so no change to sending.

#### Not supported (yet)

- JSON Schema validation (`Schema - <file>`): needs the `jsonschema` package, which isn't in `requirements.txt` or
  the bundled runtime. It fits as one more `Check` later.
- Full JSONPath/JMESPath syntax: `[*]` and `[?key=value]` cover the common cases without a new dependency or a
  second path syntax next to the one testers already use in test data.


---

## Execution modes

| Mode (Batch tab) | REST behaviour |
|---|---|
| 2.0 only | Sends to `base_urls.new_system` |
| Legacy only | Sends to `old_system`, or fails clearly if the service doesn't define it |
| Both systems | Sends to both if both are defined, otherwise fails clearly |
| Legacy · both envs | Same, using the legacy env pair |
| Full scenario | Sends the mapper's `steps` first (REST and SOAP alike) |
| Single API | Sends only the request under test |

---

## Adding a REST transaction

The same steps as for a SOAP request:

1. Add `json_templates/<service>/<name>.json` with placeholders, and its line in `JSON_TEMPLATES`
   (`utils/template_generator/template_generator.py`).
2. Add the name to `RequestsName` and the Precondition prefix to `RequestPrefix`.
3. Add a sender: a `SendRestRequest` subclass with `name` and `path` (and `method` / `response_profile` if they
   differ from its service base class).
4. Add a mapper in `request_mapper.py`: a `ChainMapper` subclass with `request = Step.of(<name>, <sender>)` and, for
   one with prerequisites, `steps = (...)`; then its line in `REQUEST_MAPPERS` (`request_mapper_context.py`).
5. `python tools/flow_table.py` (flows doc table), `python tools/flow_catalog.py` (Help tab's Request Flows page) and
   `UPDATE_MAPPER_SNAPSHOT=1 python -m pytest tests/test_mapper_flows_snapshot.py` (records its flow).

A new service also needs `resources/rest/<service>.json` and a sender base class with `service = "<service>"`. A new
auth scheme is a new `AuthProvider` class plus one line in `auth_provider_factory.py`; a response shape a profile
can't express is a new `ResponseInterpreter` class, chosen by the profile's `interpreter` key.

---

## MDM

### Transactions

| Request Name | Path | Profile | Full-scenario prerequisite |
|---|---|---|---|
| `mdm bulk users insert` | `/users` | `mdm_bulk` | — |
| `mdm useradd` | `/users/credentials/useradd` | `mdm_credentials` | — |
| `mdm useradd batch` | `/users/credentials/useradd` | `mdm_credentials` | — |
| `mdm licenseadd` | `/users/credentials/senders/licenseadd` | `mdm_credentials` | useradd |
| `mdm licenseremove` | `/users/credentials/senders/licenseremove` | `mdm_credentials` | useradd |
| `mdm licenserevoke` | `/users/credentials/senders/licenserevoke` | `mdm_credentials` | useradd |
| `mdm reset` | `/users/credentials/reset` | `mdm_credentials` | useradd |
| `mdm userremove` | `/users/credentials/revoke/userremove` | `mdm_credentials` | useradd |
| `mdm userrevoke` | `/users/credentials/revoke/userrevoke` | `mdm_credentials` | useradd |
| `mdm useradd payer` / `mdm useradd provider` | `/users/credentials/useradd` | `mdm_credentials` | — |
| `mdm licenseadd removed user` / `revoked user` | `/users/credentials/senders/licenseadd` | `mdm_credentials` | useradd → userremove / userrevoke |
| `mdm reset removed user` / `revoked user` | `/users/credentials/reset` | `mdm_credentials` | useradd → userremove / userrevoke |
| `mdm licenseremove removed license` | `/users/credentials/senders/licenseremove` | `mdm_credentials` | useradd → licenseremove (license_1) |

Mappers: `MdmBulkUsersInsert`, `MdmUserAdd`, ... in `request_mapper.py`; senders in `send_mdm_request.py`. The chained
ones cover `USER_NOT_ACTIVE` and `SENDER_NOT_ACTIVE`. The `mdm person register` ... `mdm remittance advice`
transactions create MDM users and send the SOAP chain as them (see the
[flows doc](request_mapper_transaction_flows.md#mdm-users-as-soap-senders)).

### Templates and variables

- `useradd.json` declares `VAR(username)` (`HCP.AUTO-<8 digits>`), a fresh `requestId`, a generated password in
  `$vars` as `VAR(password)`, `passwordHash = {{CUSTOM.md5_base64(VAR.password)}}`, and **two licences**
  (`VAR(license_1)` = `T001_Malaffi`, `VAR(license_2)` = `T002_Malaffi`, the TEST values from the curl file). Two
  licences mean `licenseremove` doesn't hit `LAST_SENDER` by default.
- The dependent templates reference `{{VAR.username}}` / `{{VAR.license_1}}`, so the chain targets the user it just
  created. `licenseadd` adds `VAR(license_3)` = `TF001_Malaffi`. In **single API** mode there is no useradd step, so
  give `username=<existing user>` in Test Data.
- `reset.json` generates a **new** password (same variable name, latest wins), so it doesn't hit `PASSWORD_REUSED`.
- Every template generates a unique `requestId` (`AUTO-<OPERATION>-<10 digits>`). A reused ID would replay the first
  result (idempotency) and hide failures.
- No `X-SFF-*` headers are sent: on TEST the API Manager adds them from the bearer token.

New custom functions in `functions/custom_functions.py`:

- `md5_base64(text)`: Base64 of the MD5 digest
- `utc_now_iso(offset_days=0)`: ISO-8601 with `Z`, for `sentAt` and `passwordExpiryDate`
- `literal(text)`: returns `text`; lets a template declare a fixed value as a variable
  (`{{VAR(license_1).CUSTOM.literal(T001_Malaffi)}}`)

Existing generators (`generate_numbers_id`, `generate_random_digit_string`) cover usernames and IDs.

### Example Excel rows

| Request Name | Precondition | Test Data | Objective | Rule ID | Error Text |
|---|---|---|---|---|---|
| `mdm useradd` | | | Pass | | |
| `mdm useradd` | | `licenses[1].facilityNameEn=<empty>` | Fail | `MISSING_FIELD` | `licenses[0].facilityNameEn is required for useradd` |
| `mdm reset` | `MdmUserAdd.passwordHash=UrGdY46OuYcuPBR6+fsOuA==` | `passwordHash=UrGdY46OuYcuPBR6+fsOuA==` | Fail | `PASSWORD_REUSED` | |
| `mdm licenseremove` | `MdmUserAdd.<licenses[2]>=0` | | Fail | `LAST_SENDER` | |
| `mdm bulk users insert` | | `<users[1].passwordHash>=0` | Custom: `HttpStatus - 422` / `Error - passwordHash is required` | | |

(The MDM API's own messages use 0-based indices, e.g. `licenses[0]`. Our test-data paths are 1-based, like the
rest of the framework.)

---

## COC Reconciliation

The COC services (`resources/rest/coc.json`, `send_coc_request.py`) and their chain syntax are described in the
[flows doc](request_mapper_transaction_flows.md#coc-reconciliation). The service variants for token and header tests
are listed under [Service variants](#service-variants).

---

## Security

- Secrets come only from an environment variable or the Secrets tab's store ([Secrets](#secrets)). They are never
  committed and never written to Allure (the `Authorization` header is masked).
- **The shared curl file embeds the TEST client secret inside its `Authorization: Basic` header.** Don't copy that
  header into the repo. Consider rotating the secret if the file has been circulated.
- TLS: `verify=False` by default, matching `APIClient`, because the internal hosts use internal certificates. A
  service can turn it on with `"verify_tls": true`.

### Secrets

Secrets are saved once per machine and looked up by the test process itself, so every tab, pytest from a terminal
and CI see them.

**Secrets have names.** A service's registry file names each secret it needs; the name is also the environment
variable name. Today that's `client_id_env` and `client_secret_env` (OAuth) and the values of `headers_env` (static headers). Each auth
provider lists its own names (`AuthProvider.secret_names(settings)`), so a new auth type adds its own without
touching the GUI.

**Lookup** (`utils/secret_store.get_secret(name, env=...)`), at request time, first hit wins:

1. An environment variable named `NAME@<env>`.
2. `NAME@<env>` in the saved secrets store.
3. An environment variable named `NAME` (CI, terminal runs, one-off overrides).
4. `NAME` in the saved secrets store.

**Per environment.** `<env>` is the environment the request goes to, the same one that picks its URL
(`base_url_resolver.secret_env`): `test`, `dev`, `uat`, `stage` or `custom` for the 2.0 system (the command line's
unset/`default` counts as `test`), `pte` or `production` for the legacy one. A plain `NAME` serves every
environment; `NAME@uat` overrides it for uat only, so environments with different OAuth clients need no switch
anywhere: the Batch/Assertion tab's environment choice decides. In a Dual run, the legacy request reads
`NAME@pte` and the 2.0 request `NAME@<2.0 env>`, and Production vs PTE reads `@production` and `@pte`. OAuth
tokens are cached per token URL and client ID, so environments never share a token.

When neither has it, the error names the secret and where to add it, for example:
`Secret 'REST_MDM_CLIENT_SECRET' is not set. Add it in the Secrets tab (Name: REST_MDM_CLIENT_SECRET) or set an
environment variable with that name.`

**Store.** `%APPDATA%\sff-demo\secrets.json` (path can be overridden with `SFF_SECRETS_FILE`).

- Outside the repo and `dist`: never committed, and survives rebuilds and robocopy.
- Values are encrypted with Windows DPAPI, so only the same Windows user on the same machine can read them. Off
  Windows they're stored unencrypted and the file says so (`"protection": "plain"`).
- Written atomically (temp file + rename); test workers only read it.

**Secrets tab.**

- Rows of **Name** + masked **Value** (Show toggle, Remove), **Add secret**, and **Save**.
- **Needed by REST services:** generated from the registry. Each secret name with its service and status (Saved /
  From environment / Missing), and an **Add** button that creates a row with the name filled in. Under it, each
  environment the service can run against (from its `base_urls`) with its source: **own** (`NAME@env` is set),
  **shared** (falls back to `NAME`) or **missing**, plus an environment menu and **Add for env** to create a
  `NAME@env` row.
- Any name can be saved. Nothing in the tab is specific to MDM or REST.

**SOLID.** `SecretStore` (file persistence) uses a `SecretProtector` strategy (`DpapiProtector`, `PlainProtector`).
`get_secret` chains the sources. Auth providers depend only on `get_secret`.

---

## Tests

Offline, in `tests/`: `test_rest_registry.py`, `test_json_path.py`, `test_json_template_builder.py`,
`test_response_interpreter.py`, `test_json_asserter.py`, `test_rest_checks.py`, `test_oauth2_provider.py`,
`test_send_rest_request.py`, `test_secret_store.py`, `test_rest_gui_settings.py`, `test_mdm_transactions.py`,
`test_mdm_request_mapper.py`, `test_coc_transactions.py`, and the two snapshots that pin every mapper flow and every
SOAP sender (`test_mapper_flows_snapshot.py`, `test_soap_senders_snapshot.py`). `tools/mdm_smoke.py` sends a live MDM
request outside Excel and the GUI.

## Decisions

1. **1-based** indices in JSON paths, as in the XML syntax.
2. **Service settings are JSON files** under `resources/rest/`, one per service; transactions are Python, like SOAP.
3. **A failing prerequisite stops the chain** instead of running the request under test against a broken state.
4. **Rule ID ↔ `code`, Error Text ↔ `message`** for REST `Fail` objectives.
5. **REST custom-assert lines evaluate every line before failing**; SOAP keeps stopping at the first failure.
6. **`Json` lines use strict list traversal** (no implicit `[1]`); the legacy `Response` line and templates keep the
   implicit first item.
7. **Unquoted values compare as text**; quoted values also require a JSON string.
