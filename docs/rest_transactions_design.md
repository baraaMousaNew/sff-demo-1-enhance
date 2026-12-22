# REST Transactions: Design

Status: **Implemented, then simplified.** First consumer: MDM Users API (Portal).

> **Current shape (supersedes §3, §4 "transactions"/"flows", §7 and the old §12).** REST transactions are built
> exactly like the SOAP ones, with no registry of transactions and no generic flow mapper:
>
> | Part | SOAP | REST |
> |---|---|---|
> | Request name | `RequestsName` / `RequestPrefix` | same enums (`mdm useradd`, `MdmUserAdd`, …) |
> | Routing | `REQUEST_MAPPERS` in `request_mapper_context.py` | same |
> | Mapper | `request_mapper.py` (`PersonRegister`, `PriorRequest`, …) | same file: `ChainMapper` subclasses (`request = Step.of(...)`, `steps` for the ones sent first) |
> | Template | `GetRequestTemplate` → XML decorator chain | `GetRequestTemplate` → `JSON_TEMPLATES` → JSON decorator chain (`JsonTemplateBuilder`) |
> | Sender | `SendX(template, live_data)` in `send_request.py` | `SendMdmX(template, live_data)` in `send_mdm_request.py`, base `SendRestRequest` (method, path, response profile) |
> | Prerequisite check | `XMLAsserterContext(r).assert_no_errors()` | `JsonAsserterContext(r, profile).assert_no_errors()` |
>
> `resources/rest/<service>.json` now holds only the service settings: base URLs, auth, default headers and response
> profiles. Variables pass from a prerequisite to the next step through `variables=`, as between SOAP steps.
> Captures, `chain`, `flows` and the SOAP step catalog were removed. Sections below that describe them are kept for
> history only.

---

## 1. Goal

Let the framework run **REST/JSON transactions** next to the existing SOAP transactions. They should use the same
Excel test-case format, the same Precondition chains, the same test-data (live data) syntax, the same Allure and
CSV/Azure reporting, and the same Batch tab.

The design has to be **generic**:

- Adding a new REST transaction to an existing service should need **no Python code**: one JSON template plus one
  registry entry.
- Adding a new REST service (another base URL, another auth scheme, another response shape) should need **no Python
  code** if it uses an existing auth type and response shape, and only a **new class** (no edits to existing
  classes) if it doesn't.
- The SOAP code paths keep working exactly as they do today.

### Non-goals

- Database verification of REST results.
- Refactoring the existing SOAP mappers or senders. This design only adds a seam next to them.
- Blocking execution modes or sequences that don't make sense for a given REST service. If the user picks one the
  service doesn't support, the run fails with a clear message (see §9).

---

## 2. Where the framework is SOAP-bound today

The pipeline is `Excel row → do_requests() → mapper.do_request() → template → sender → asserter → Allure`.
Only four parts assume SOAP or XML:

| Layer | Code | SOAP/XML assumption |
|---|---|---|
| Template | `utils/template_generator/decorators/*` | `ET.parse`, Element-tree walking, XML paths |
| Sending | `utils/request_sender/send_request.py`, `utils/api_client.py` | Base64 inside a SOAP envelope, `SOAPAction`, `text/xml` |
| Assertion | `utils/asserter/asserter.py` (`XMLAsserterContext`) | XML response codes, Base64 error report |
| Wiring | `utils/allure_wrapper.py` | Constructs `XMLAsserterContext` directly in the 4 execution functions |

Parts that are already format-agnostic and are **reused as-is**:

- `VariableProcessor.evaluate_variable()`: works on records `{tag_name, tag_functions, tag_values, tag_variables}`;
  only `tag_location` is XML-specific, and only the *replace* step reads it.
- `GenerateVariablesValuesDecorator` and `BaseDecorator` / `AbstractRequestTemplate`, the decorator chain contract.
- `LeafValueContext.get_leaf_value()`: the `<empty>`, `{{CUSTOM.fn(value)}}` and literal value semantics.
- `extract_step_live_data()`: per-step `Prefix.path=value` Precondition parsing.
- `SendRequestContext`: system dispatch plus the step delay.
- `do_requests()` routing, `template_flow`, `_record_template()`, and the `variables` threading between steps.
- Allure attachment IDs (`98efcb` request, `33a829`/`a4b5d4` responses, …), which the CSV and Azure reports
  key on.

---

## 3. Architecture overview

```
                       ┌────────────────────────────┐
 Excel row ──► do_requests(name) ──►│ RestTransactionRegistry   │◄── resources/rest/*.json
                       │   .has(name)?              │     (services, auth, response
                       └──────────┬─────────────────┘      profiles, transactions)
                                  │ yes
                                  ▼
                       FlowMapper (generic, one class for all REST transactions and mixed REST/SOAP flows)
                         │  for each step in resolved steps (chain + request under test):
                         │    StepExecutorFactory(step name) ─► RestStepExecutor | SoapStepExecutor
                         │    one shared `variables` list is threaded through every step
                         │
                         │  RestStepExecutor:
                         │    1. JsonTemplateBuilder  ──► dict body   (decorator chain, JSON flavour)
                         │    2. SendRequestContext   ──► SendRestRequest(definition, body)
                         │          │  BaseUrlResolver(system, env) ─► URL
                         │          │  AuthProviderFactory ─► OAuth2ClientCredentials / StaticHeaders / NoAuth
                         │          │  RestClient (requests) ─► response dict (same keys as APIClient)
                         │    3. ResponseCaptures ──► variables for later steps
                         │  SoapStepExecutor:
                         │    1. GetRequestTemplate (existing XML chain) ──► Element
                         │    2. SendRequestContext ──► existing SendX class (e.g. SendPersonRegister)
                         ▼
               (response, body, template_flow)
                                  │
     allure_wrapper: request.create_asserter(response, system_index)
                                  │
                                  ▼
               JsonAsserterContext ──► ResponseInterpreter(profile) ──► NormalizedResponse
                                        (http_status, outcomes[success, code, message, context])
```

New code lives in its own packages and does not touch the SOAP classes:

```
utils/rest/
    registry.py                 # dataclasses + loader + validation for resources/rest/*.json
    rest_client.py              # HTTP transport (sibling of APIClient)
    base_url_resolver.py        # (system, NEW_TARGET_ENVIRONMENT) -> base URL / token URL
    send_rest_request.py        # SendRestRequest(SendDualSystemRequest)
    auth/
        auth_provider.py        # AuthProvider ABC
        no_auth.py
        static_headers_auth.py
        oauth2_client_credentials.py   # with per-process token cache
        auth_provider_factory.py       # type string -> class (registration map)
    response/
        normalized_response.py  # NormalizedResponse, Outcome
        response_interpreter.py # profile-driven JSON -> NormalizedResponse
        json_path.py            # tiny path engine shared by templates, captures, assertions
utils/template_generator/json_template/
    json_template_builder.py    # composes the JSON decorator chain
    decorators/                 # Load / CollectVariables / ReplaceVariables / ApplyLiveData / LiveDataConsumed
utils/flow/
    step_executor.py            # StepExecutor ABC (build / send / assert_ok / captures / create_asserter)
    rest_step_executor.py       # REST steps from the registry
    soap_step_executor.py       # adapter over the existing SOAP template + sender classes
    soap_step_catalog.py        # SOAP name -> (template name, prefix, sender class); one line per SOAP step
    step_executor_factory.py    # name -> executor (REST registry first, then SOAP catalog)
    flow_mapper.py              # FlowMapper (generic AbstractRequestMapper)
utils/asserter/asserter_context.py              # AbstractAsserterContext (interface)
utils/asserter/json_asserter.py                 # JsonAsserterContext
resources/rest/mdm.json                         # first service definition
json_templates/mdm/*.json                       # MDM request templates
```

---

## 4. REST transaction registry (configuration)

Each file `resources/rest/<service>.json` describes one service. All files are loaded and merged at start-up.
**Adding a service means adding a file**, so no existing file has to be edited.

```jsonc
{
  "service": "mdm",
  "base_urls": {                       // system -> environment -> URL. A missing entry is a clear runtime error.
    "new_system": {
      "default": "https://afthibisvr001.internal.npsff.ae/api/mdm"
      // "dev": "...", "uat": "...", "stage": "..."  (add when known)
    }
    // "old_system": { ... }  only if the service exists on the legacy system too
  },
  "auth": {
    "type": "oauth2_client_credentials",
    "token_urls": { "new_system": { "default": "https://afthibisvr001.internal.npsff.ae/oauth2/token" } },
    "client_id_env": "REST_MDM_CLIENT_ID",           // or "client_id": "<value>"; exactly one of the two
    "client_secret_env": "REST_MDM_CLIENT_SECRET",   // the secret itself is NEVER stored in the repo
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
  },
  "transactions": {
    "mdm useradd": {
      "method": "POST",
      "path": "/users/credentials/useradd",
      "template": "json_templates/mdm/useradd.json",
      "prefix": "MdmUserAdd",
      "response_profile": "mdm_credentials"
    },
    "mdm licenseadd": {
      "method": "POST",
      "path": "/users/credentials/senders/licenseadd",
      "template": "json_templates/mdm/licenseadd.json",
      "prefix": "MdmLicenseAdd",
      "response_profile": "mdm_credentials",
      "chain": ["mdm useradd"]               // full-scenario prerequisites, in order
    }
    // ...
  },
  "flows": {                                 // optional: named sequences whose LAST step is a SOAP transaction
    "mdm user person register": {
      "steps": ["mdm useradd", "person register"]   // REST -> SOAP; the last step is the request under test
    }
  }
}
```

**Transaction fields**

| Field | Required | Meaning |
|---|---|---|
| `method` | yes | HTTP method. Any of `GET`/`POST`/`PUT`/`PATCH`/`DELETE`. |
| `path` | yes | Appended to the resolved base URL. May contain `{{VAR.x}}` placeholders (e.g. `/users/{{VAR.user_id}}`). |
| `template` | no | JSON body template. Omit it for body-less calls (`GET`/`DELETE`). |
| `prefix` | yes | Step label in `template_flow`, and the Precondition prefix (`MdmUserAdd.username=X`). |
| `response_profile` | yes | Name of a profile in the same file. |
| `chain` | no | Names of prerequisite steps, run in order in full-scenario mode. Each one is a REST transaction from any service **or a SOAP step from the SOAP step catalog** (§7.2), e.g. `["person register", "mdm useradd"]`. |
| `headers` | no | Extra headers for this transaction, merged over `default_headers`. Placeholders allowed. |
| `query` | no | Query-string parameters. Placeholders allowed. |
| `captures` | no | `{"var_name": "json.path"}`: values read from **this step's response** into variables that later steps can use (`{{VAR.var_name}}`). This works whether the later step is REST or SOAP. |

**Flow fields** (`flows` section, optional). A flow is used when the request under test is a SOAP transaction
that needs REST steps before it. A flow whose last step is REST is the same as a REST transaction with a `chain`.

| Field | Required | Meaning |
|---|---|---|
| `steps` | yes | Ordered step names (REST transactions or SOAP catalog steps). The **last** step is the request under test, so its response is asserted and its protocol picks the asserter. |

**Load-time validation** fails fast with a clear message on any of these:

- duplicate transaction or flow names across files
- a transaction or flow name that collides with a SOAP `RequestsName` value
- an unknown profile or auth type
- a chain or flow step that is neither a REST transaction nor a SOAP catalog step
- a chain cycle
- a missing template file

### 4.1 Service variants (one test case, another token or headers)

A service can list `variants`: the same service (same URLs and response profiles) with other auth settings or extra
headers. A test case picks one for its request under test with the Test Data entry `Rest.Variant=<name>` (any REST
request under test: `ChainMapper` in `request_mapper.py`; COC in `docs/request_mapper_transaction_flows.md`); the chain steps before it keep the normal token.
`RestService.variant(name)` builds it, and `required_secrets()` lists the secrets variants read too, so the Secrets tab
shows them.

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

## 5. JSON template pipeline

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

## 6. Sending

### 6.1 `SendRestRequest(SendDualSystemRequest)`

**One class for every REST transaction**, built from its `RestTransactionDefinition`. That keeps the 3,700-line
per-transaction copy-paste in `send_request.py` from growing. It implements the existing four system methods, so
`SendRequestContext` dispatch, step delay and execution modes work unchanged:

| Method | Behaviour |
|---|---|
| `send_request_new_system()` | Resolve `base_urls.new_system[env]`, auth, send |
| `send_request_old_system()` | Same with `old_system`. If the service has no `old_system` entry, raise `"<service> has no legacy (old_system) endpoint"` |
| `send_request_dual_systems()` | Send to both and return `[old, new]`, the same shape SOAP uses |
| `send_request_dual_old_system()` | Legacy env pair. Raises unless the service defines it |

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

### 6.2 `RestClient`

A thin `requests` wrapper, the sibling of `APIClient`. It returns **the same dict keys** as `APIClient`
(`status_code`, `content`, `response_time`, `timestamp`, `success`, `request_headers`, `response_headers`) plus
`request_body` and `url`. Code that consumes responses generically keeps working. Header values for
`Authorization` are masked in the returned `request_headers`.

### 6.3 Auth (Strategy + Factory)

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
  §14.1); a service gives exactly one. MDM uses `client_id_env: REST_MDM_CLIENT_ID`, so no MDM credential is in the
  repo.
- The secret is read by the name in `client_secret_env` (§14.1). If it's missing, the error names it. A literal
  `client_secret` is accepted too, only for a deliberately wrong secret in a test variant.

### 6.4 Allure attachments

These reuse the existing IDs, so `csv_custom_report.py` and `azure_reporting.py` pick REST steps up with no changes:

| Attachment | Old system | New system | Type |
|---|---|---|---|
| URL + method | `502a68` | `1dac54` | TEXT (`URL: …\nMethod: POST`) |
| Request body | `98efcb` | `98efcb` | JSON |
| Response | `33a829` | `a4b5d4` | JSON (falls back to TEXT if the body isn't JSON) |

---

## 7. Request mapper: `FlowMapper`

**One generic class for all REST transactions and mixed REST/SOAP flows.** It extends `AbstractRequestMapper`, so it
returns the usual `(response, template, template_flow)`. It knows nothing about protocols. Each step is handled by a
`StepExecutor` (Strategy):

```python
class StepExecutor(ABC):
    prefix: str                                                    # Precondition prefix + template_flow label
    def build(self, live_data, variables) -> tuple[payload, variables, remaining_live_data]: ...
    def send_request_object(self, payload) -> SendDualSystemRequest: ...   # handed to SendRequestContext
    def assert_ok(self, response) -> None: ...                     # used for prerequisite steps only
    def captures(self, response) -> list[dict]: ...                # variable records; [] by default
    def create_asserter(self, response, system_index) -> AbstractAsserterContext: ...
```

| Executor | build | send | assert_ok | create_asserter |
|---|---|---|---|---|
| `RestStepExecutor` | `JsonTemplateBuilder` | `SendRestRequest` | profile-based "no failed outcome" | `JsonAsserterContext` |
| `SoapStepExecutor` | existing `GetRequestTemplate().get_template_request(name, variables=…, live_data=…)` | existing `SendX` class from the catalog | `XMLAsserterContext.assert_no_errors()` (what SOAP chains do today) | `XMLAsserterContext` |

```
do_request(system, live_data):
    executors = [factory.create(n) for n in registry.resolve_steps(name)]   # chain/flow + request under test
    prereqs, under_test = executors[:-1], executors[-1]
    if single-request mode: prereqs = []
    remaining = self.prerequisites
    variables = None                                  # ONE list shared by every step, REST or SOAP
    for step in prereqs:
        step_live, remaining = extract_step_live_data(remaining, step.prefix)   # reused
        payload, variables, _ = step.build(step_live, variables)
        _record_template(step.prefix, payload)
        resp = SendRequestContext().send_request(system, step.send_request_object(payload))
        step.assert_ok(resp)                          # a failing prerequisite stops the flow
        variables += step.captures(resp)
    if remaining: raise "Unconsumed precondition entries ..."               # same rule as SOAP chains
    payload, variables, live_data = under_test.build(live_data, variables)
    _record_template(under_test.prefix, payload)
    resp = SendRequestContext().send_request(system, under_test.send_request_object(payload))
    return resp, payload, list(self.template_flow)

create_asserter(response, system_index) -> under_test.create_asserter(response, system_index)
```

- **Execution sequence:** in `full_scenario` mode the chain runs. In `single_api` mode only the request under test is
  sent. As agreed, if a transaction really needs its chain, single mode will just fail on the server's response.
  (The SOAP executor uses the normal template in both modes. The `_isolated` template variants stay with the existing
  SOAP mappers.)
- Repeated steps get the usual `[n]` labels and prefixes (`MdmUserAdd[2].`).
- Results are cached on the instance (the `else` resend branch) in the same way as the SOAP mappers.
- A **prerequisite step that fails** (for example useradd rejected) stops the chain right away. It doesn't run the
  request under test against a broken state.

### 7.1 Wiring into routing (small change to existing code)

```python
# request_mapper_context.do_requests(), just before the final else:
elif rest_registry().has(under_test_request):          # REST transaction or flow name
    return FlowMapper(under_test_request, prerequisites)
```

`do_precondition_requests()` already falls back to `do_requests()`, so REST transactions and flows can also appear as
Precondition lines of assertion-tab requests without further changes.

### 7.2 Mixed REST ↔ SOAP flows and shared variables

Example: a new request **X** = `mdm useradd` (REST) → `person register` (SOAP), where Person Register uses values
created or returned by the REST step. It works like a SOAP full scenario today.

**Why the variables carry over.** SOAP full scenarios already pass one `variables` list from step to step
(`get_template_request(..., variables=variables)`). The design keeps that list format for REST, so both protocols
read and write the same list:

- REST template placeholders produce the same records as XML ones (`tag_name`, `tag_functions`, `tag_values`,
  `tag_variables`). Only `tag_location` differs: a JSON path instead of an XML Element.
- REST `captures` append records of the same shape:
  `{"tag_location": None, "tag_name": "capture:MdmUserAdd.results[1].username", "tag_functions": [], "tag_values": [v], "tag_variables": ["mdm_username"]}`.
- On the SOAP side nothing changes:
  - `GetVariablesDecorator` appends after the existing records and sets `results_index = len(results)`.
  - `ReplaceTemplateVariablesValuesDecorator` only processes `results[results_index:]`, so earlier REST records are
    never touched as XML.
  - `VariableProcessor.evaluate_variable` skips records that already have values.
  - `get_from_variables` searches **all** records in reverse, so `{{VAR.username}}` finds the REST value.
- The same holds in the other direction (SOAP → REST): the JSON pipeline reuses `GenerateVariablesValuesDecorator`
  over the same list.

**Two ways to use REST values in the SOAP step**, both already supported by the SOAP pipeline:

1. **From the Excel row, no template change.** `ReplaceLiveValueDecorator` resolves `{{VAR.x}}` inside live data
   against the shared list. Where the entry goes depends on the SOAP step's role, as in SOAP full scenarios:
   - **The SOAP step is the request under test** (last step, as in flow X): Test Data holds
     `Person.FirstNameEn={{VAR.username}}`.
   - **The SOAP step is a prerequisite:** Precondition holds `PersonRegister.Person.FirstNameEn={{VAR.username}}`.
     Putting a `PersonRegister.` entry in Precondition when Person Register is the request under test raises
     "Unconsumed precondition entries".
2. **A dedicated SOAP template** that references `{{VAR.username}}`, registered in the SOAP step catalog under its
   own name. Use this when every run of the flow needs the mapping.

**SOAP step catalog** (`utils/flow/soap_step_catalog.py`). SOAP steps are defined in code, so this is a small Python
map that reuses the existing enums and sender classes:

```python
SOAP_STEPS = {step.name.lower(): step for step in [
    SoapStep(RequestsName.person_register.value,      # step name used in chains/flows
             RequestsName.person_register.value,      # GetRequestTemplate name
             RequestPrefix.person_register.value,     # "PersonRegister"
             "SendPersonRegister"),                   # sender class in send_request.py, imported lazily
    # one entry per SOAP transaction that should be usable in flows
]}
```

The sender class is named rather than imported, so the registry can validate step names without importing the
heavy `send_request` module.

Making another SOAP transaction usable in flows takes one line, and no existing mapper changes. The existing
hand-written SOAP mappers (`PriorRequest` and the rest) stay as they are. A new mixed sequence is declared as a
`flow`; nobody edits those mappers to add REST steps.

**Rules and caveats**

- Variable names are global for the flow, and the **latest definition wins**, because the search runs in reverse.
  Name REST variables so they don't shadow SOAP ones unintentionally (e.g. `mdm_username`, not `eid`).
- A value is a string once it reaches XML. A JSON-typed capture (number or boolean) is written as its string form.
- Per-step Precondition prefixes work as today: `MdmUserAdd.` for the REST step and `PersonRegister.` for the SOAP
  step. Repeated steps get `[n]`.
- Assertion follows the **last** step. In the example, Person Register is the request under test, so the existing
  `XMLAsserterContext` asserts it, and all SOAP objectives and Rule IDs work unchanged.
- Allure shows each step under its own `allure.step`. REST attachments are JSON and SOAP attachments are XML, both
  with the existing IDs.

**Example Excel row**

| Request Name | Precondition | Test Data | Objective |
|---|---|---|---|
| `mdm user person register` | `MdmUserAdd.licenses[1].facilityNameEn=Clinic A` | `Person.FirstNameEn={{VAR.username}}` | Pass |

---

## 8. Assertion

### 8.1 Asserter interface (Dependency Inversion)

```python
class AbstractAsserterContext(ABC):
    def assert_error_exists(self, test_case, assert_text, request_template, ..., template_flow=None): ...
    def assert_error_doesnt_exist(self, test_case, request_template, ..., template_flow=None): ...
    def custom_assert(self, test_case, request_template, template_flow=None): ...
```

- `XMLAsserterContext` is declared as implementing it. Its body and signatures are unchanged.
- `AbstractRequestMapper.create_asserter(response, system_index)` returns `XMLAsserterContext` by default, and
  `FlowMapper` overrides it and delegates to the executor of the request under test (JSON for REST, XML for SOAP).
- In `allure_wrapper.py`, the four `XMLAsserterContext(...)` constructions become `request.create_asserter(...)`.
  **That is the only edit to the test runner.** SOAP behaviour is identical.

### 8.2 `ResponseInterpreter`: making assertions service-agnostic

A response profile (§4) turns any JSON response into one normalized model. The asserter only ever sees this model:

```python
@dataclass
class Outcome:  success: bool; code: str | None; message: str | None; context: dict
@dataclass
class NormalizedResponse:  http_status: int; root_success: bool | None; outcomes: list[Outcome]; body: Any
```

A new response shape needs a new profile in JSON, not new code. If a service ever needs logic a profile can't
express, it gets a new `ResponseInterpreter` subclass, chosen by an optional `"interpreter"` key.

### 8.3 Objective mapping

| Objective | REST rule |
|---|---|
| `Pass` | HTTP 2xx, `root_success` not `False`, and **no** failed outcome |
| `Fail` | At least one failed outcome (or a non-2xx HTTP status) that matches the test case: **Rule ID** is compared to `code` (when the profile has `code_field`) and **Error Text** to `message` (when `ASSERT_ERROR_TEXT` is on; uses the same comparison as SOAP, `ErrorTextProcessor`/`text_similarity`). Empty columns aren't checked. |
| `Warning` / `Notification` | No REST equivalent by default, so the asserter fails with *"Objective X is not supported by response profile Y"*. (A profile can map extra `success_values` to these later.) |
| anything else | `custom_assert`, see below |

`assert_object_element` and `assert_field_additional` are accepted and ignored. That keeps the interface
substitutable (LSP) without inventing meanings for them.

### 8.4 `custom_assert` lines (generic)

| Line | Check |
|---|---|
| `HttpStatus - 422` | HTTP status code |
| `No errors` | Same as `Pass` |
| `ReasonCode - LAST_SENDER` | Some failed outcome has this code |
| `Error - <text>` | Some failed outcome's message matches the text |
| `Response - path=value;path2=value` | JSON path assertions on the raw body (`results[1].status=SUCCESS`, `received=1`). Superseded by `Json` lines (§8.5) |

**Dual-system responses** (`[old, new]`) are checked per system with the existing `system_index` labelling, the
same way `XMLAsserterContext` dispatches.

### 8.5 Profile-free assertions

**Problem.** The §8.4 lines are tied to MDM's response shape. `ReasonCode` and `Error` only read what a response
profile extracts, and `Response - path=value` is the only generic check: equality only, compared as text, no
wildcards, and it breaks when a value contains `;` or `=`. A tester can't say "some item has this username", "this
key is absent", "the header is JSON" or "the response is under 2 s" for an API with a different shape.

**Goal.** A set of custom-assert lines that work on the **raw response** (status, headers, body, timing) of any REST
API, with no response profile involved. The profile-based lines (`No errors`, `ReasonCode`, `Error`) and the
`Pass`/`Fail` objectives are unchanged.

#### 8.5.1 Lines

One check per line in the Objective cell, keeping the existing `Keyword - arguments` convention. Keywords are
matched case-insensitively, ignoring spaces.

| Line | Checks |
|---|---|
| `HttpStatus - 201` | Exact status (unchanged) |
| `HttpStatus - 2xx` / `HttpStatus - 400, 422` | Status class, or one of a list |
| `Header - <name> <op> <value>` | A response header (name matched case-insensitively) |
| `Json - <path> <op> [<value>]` | A value in the JSON body (§8.5.2, §8.5.3) |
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

#### 8.5.2 Paths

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

#### 8.5.3 Operators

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

#### 8.5.4 Reporting

- Each line is its own Allure step, `Assert <line> in system N`. It attaches the expected value, the actual value(s)
  with their concrete paths (`results[2].status = FAILED`) and the pretty response.
- **All lines are evaluated before failing**, and the failure lists every line that didn't pass. A REST response is
  cheap to check again, and seeing every mismatch in one run saves reruns. (SOAP `custom_assert` stops at the first
  failure; this deliberately differs. See §17.)
- Failures carry the usual `System N Failure` tag, so CSV/Azure reporting and ADO dedup are unaffected.
- New attachment IDs: `b81d4c` (HTTP status), `c41e07` (header), `7a9d52` (JSON path), `e2f610` (body), `5b83cd`
  (response time). The legacy `Response` line keeps `a3f8b1`. HTTP status no longer shares `f3a1c9` with the SOAP
  "Check error code" attachment, so ADO bugs label it correctly.
- Every line is parsed before any runs, so a malformed line fails the row straight away
  (`Invalid assertion '<line>': ...`) with nothing half-reported.
- The final failure reads `N of M assertion line(s) failed in system S`, then `[line]` + reason / expected / actual
  for each failed line. Profile-based lines (`No errors`, `ReasonCode`, `Error`, `Response`) take part in the same
  collection; they're only tagged once, at the end.

#### 8.5.5 Code layout (Open/Closed)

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
  other line to `line_parser.parse(line)`. It runs the resulting checks and reports them as in §8.5.4.
- A new keyword is a new `Check` class plus one registry line. A new operator is one entry in `operators.py`. The
  asserter and the parser don't change.
- `ResponseView` is built from the response dict `RestClient` already returns (`status_code`, `response_headers`,
  `content`, `response_time`), so no change to sending.

#### 8.5.6 Out of scope for this step

- JSON Schema validation (`Schema - <file>`): needs the `jsonschema` package, which isn't in `requirements.txt` or
  the bundled runtime. It fits as one more `Check` later.
- Full JSONPath/JMESPath syntax: `[*]` and `[?key=value]` cover the common cases without a new dependency or a
  second path syntax next to the one testers already use in test data.
- Response profiles (§8.2): unchanged.

---

## 9. Execution modes: behaviour matrix (left open, as agreed)

| Mode (Batch tab) | REST behaviour |
|---|---|
| 2.0 only | Sends to `base_urls.new_system` |
| Legacy only | Sends to `old_system`, or fails clearly if the service doesn't define it |
| Both systems | Sends to both if both are defined, otherwise fails clearly |
| Legacy · both envs | Same, using the legacy env pair |
| Full scenario | Runs `chain` / flow steps first (REST and SOAP alike) |
| Single API | Sends only the request under test |

---

## 10. GUI changes (only what the generic layer needs)

1. **Secrets tab** (replaces the first version's per-service secret fields on the Batch tab). Secrets are saved once
   per machine and used by every tab and run mode. See §14.1.
2. **No separate REST custom URL.** With the 2.0 environment `custom`, REST uses the host of the existing custom
   URL (see §6, environment selection).
3. **Response/request viewers** (Batch results and any XML pretty-printer on Allure attachments): detect JSON
   (`content-type` or first non-blank char `{`/`[`) and pretty-print it instead of running the XML formatter.
4. **Help tab:** a "REST transactions" section covering the test-data syntax, custom-assert lines and how to add a
   transaction.

REST rows live in the same Excel sheets as SOAP rows. The only new tab is Secrets.

---

## 11. SOLID mapping

| Principle | How it is met |
|---|---|
| **S**ingle responsibility | Separate classes for registry loading, URL resolution, auth, transport, template building, response normalization, assertion and orchestration (mapper) |
| **O**pen/closed | New transactions, services and mixed flows are config plus templates. New auth types and interpreters are new classes registered in a factory map. A SOAP step becomes usable in flows through one catalog line. No existing class is edited to add any of these. |
| **L**iskov | `SendRestRequest` is a full `SendDualSystemRequest`. `JsonAsserterContext` honours the `AbstractAsserterContext` signatures. `FlowMapper` returns the same tuple as every mapper. `RestStepExecutor` and `SoapStepExecutor` are interchangeable behind `StepExecutor`. |
| **I**nterface segregation | `AuthProvider` has one required method (`on_unauthorized` is an optional hook with a default). The response interpreter exposes only `interpret()`. The asserter interface is the three methods the runner actually calls. |
| **D**ependency inversion | The runner depends on `create_asserter()` and the asserter interface, not on `XMLAsserterContext`. The sender depends on `AuthProvider` and `BaseUrlResolver` abstractions injected via the factory. |

---

## 12. Recipe: adding a new REST transaction

The same steps as for a SOAP request:

1. Add `json_templates/<service>/<name>.json` with placeholders, and its line in `JSON_TEMPLATES`
   (`utils/template_generator/template_generator.py`).
2. Add the name to `RequestsName` and the Precondition prefix to `RequestPrefix`.
3. Add a sender: a `SendRestRequest` subclass with `name`, `path`, `method` and `response_profile`
   (`utils/request_sender/send_mdm_request.py` for MDM).
4. Add a mapper in `request_mapper.py`: a `ChainMapper` subclass with `request = Step.of(<name>, <sender>)` and, for
   one with prerequisites, `steps = (...)`; then its line in `REQUEST_MAPPERS` (`request_mapper_context.py`).

A new service also needs `resources/rest/<service>.json` (`base_urls`, `auth`, `response_profiles`) and a sender
base class with `service = "<service>"`.

---

## 13. MDM as the first consumer

### 13.1 Transactions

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

The chained mappers set `steps` (`MDM_USERADD`, `MDM_USERREMOVE`, ...; `ChainMapper` in `request_mapper.py`). Each step must
succeed, passes its variables on, and takes Precondition entries with its own prefix (`MdmUserAdd.`,
`MdmUserRemove.`, `MdmUserRevoke.`, `MdmLicenseRemove.`). They cover `USER_NOT_ACTIVE` and `SENDER_NOT_ACTIVE`.

Mappers: `MdmBulkUsersInsert`, `MdmUserAdd`, … in `request_mapper.py`; senders in `send_mdm_request.py`.

### 13.2 Templates and variables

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

### 13.3 Example Excel rows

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

### 13.4 MDM users as SOAP senders

Each base SOAP transaction has an `mdm ...` request that creates its senders over MDM first, then runs the
existing SOAP chain logged in as them. They are ordinary request mappers in
`utils/request_mapper/request_mapper.py`, registered in `do_requests` like the other SOAP requests. A user holds
payer **or** provider licences, so a chain with both roles creates two users:

| Request Name | Mapper | Runs |
|---|---|---|
| `mdm person register` | `MdmPersonRegister(MdmSoapRequest, PersonRegister)` | payer user → Person Register |
| `mdm prior request` | `MdmPriorRequest(..., PriorRequest)` | payer + provider users → PR → Prior Request |
| `mdm prior authorization` | `MdmPriorAuthorization(..., PriorAuthorization)` | … → PR → Prior Request → Prior Authorization |
| `mdm claim submission` | `MdmClaimSubmission(..., ClaimSubmission)` | … → PR → Prior Request → Claim Submission |
| `mdm remittance advice` | `MdmRemittanceAdvice(..., RemittanceAdvice)` | … → PR → Prior Request → Claim Submission → Remittance Advice |

- **How it works.** `MdmSoapRequest.do_request` builds `mdm useradd payer` / `mdm useradd provider` with
  `GetRequestTemplate` (templates `useradd_payer.json` / `useradd_provider.json`) and sends them with
  `SendMdmUserAdd`, then calls the base mapper unchanged. Each SOAP step gets `Body.UploadTransaction.login/pwd` and `Header.SenderID/ReceiverID` as
  plain live data: prefixed entries (`PersonRegister.…`) added to the Precondition for the prerequisite steps,
  unprefixed entries added to Test Data for the request under test. The senders already build the envelope from
  leftover live data, so no SOAP code changed.
- **Who sends what.** Each mapper's `steps` tuple lists (step prefix, sender, receiver): Person Register, Prior
  Authorization and Remittance Advice are sent by the payer (`T001_Malaffi`), Prior Request and Claim Submission by
  the provider (`TF001_Malaffi`).
- **Overrides.** The mapper's entries go before the row's, so the row's own `Body.UploadTransaction.login`,
  `Header.SenderID`, ... win. `MdmUserAddPayer.` / `MdmUserAddProvider.` Precondition entries go to the user
  creation; the username and licence are read back from the body that was sent, so overriding them carries through
  to the SOAP login and SenderID.
- **`USE_SPECIFIC_LOGIN`** on: login/pwd are not added; the sender swaps in the specific login and the template
  password that goes with it is kept. The MDM users are still created.
- **Single request mode** creates no users and runs the base mapper's single request (isolated template, template
  credentials).
- **Environments:** if users can't be created on an environment, the first `useradd` fails the row.

## 14. Security

- Secrets come only from an environment variable or the Secrets tab's store (§14.1). They are never committed and
  never written to Allure (the `Authorization` header is masked).
- **The shared curl file embeds the TEST client secret inside its `Authorization: Basic` header.** Don't copy that
  header into the repo. Consider rotating the secret if the file has been circulated.
- TLS: `verify=False`, matching `APIClient`, because the internal hosts use internal certificates. This can be
  overridden per service later (`"verify_tls": true`).

### 14.1 Secrets tab and secret store

**Why.** The first version had a masked field per service on the Batch tab, filled in every session. Other tabs,
pytest from a terminal, and CI never saw it. Secrets are now saved once and looked up by the test process itself.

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

## 15. Testing plan (unit, `tests/`)

- `test_rest_registry.py`: loading, merging, every validation error (duplicates, SOAP name collision, cycle, unknown
  profile or auth).
- `test_json_path.py`: get, set, remove and repeat with 1-based indices; error on missing paths.
- `test_json_template_builder.py`: placeholder substitution, `<null>`/`{json:…}`/`<empty>` (all bracket styles), `<path>=N`, unconsumed
  live data.
- `test_response_interpreter.py`: both MDM profiles against the sample responses in the curl doc.
- `test_json_asserter.py`: every objective and custom-assert line, plus dual-response dispatch.
- `test_oauth2_provider.py`: token caching, expiry refresh, retry once on 401, missing-secret error (mocked HTTP).
- `test_flow_mapper.py`: chain order, step prefixes, unconsumed-precondition error, prerequisite-failure stop,
  captures, single-request mode (fake executors).
- `test_mixed_flow_variables.py`: REST → SOAP and SOAP → REST through the real template pipelines with fake senders.
  A REST-generated and a captured variable must resolve in the SOAP template and in SOAP live data
  (`{{VAR.x}}`). REST records must be left untouched by the XML decorators. The asserter must follow the last step.

---

## 16. Implementation phases

1. **Core:** registry, `json_path`, JSON template builder, `RestClient`, auth (OAuth plus no-auth),
   `SendRestRequest`, step executors (REST + SOAP adapter + catalog with `person register`), `FlowMapper`, routing
   hook, unit tests.
   **Status: done.** The response interpreter (§8.2) was pulled into this phase because prerequisite steps need it
   for `assert_ok`.
2. **Assertion:** asserter interface, `create_asserter` hook in the four `allure_wrapper` functions, response
   interpreter, `JsonAsserterContext`, unit tests.
   **Status: done.** Notes from the implementation:
   - `utils/asserter/abstract_asserter_context.py` holds the interface; `XMLAsserterContext` now subclasses it with
     no other change. `utils/asserter/json_asserter.py` holds `JsonAsserterContext` / `JsonSingleAsserter`.
   - `ErrorTextProcessor` resolves `TEMPLATE.x` / `PRE_TEMPLATE.<Step>.x` against JSON bodies too (same 1-based
     path syntax as test data), so error texts can reference REST request values.
   - A failed response with no items (e.g. HTTP 500 with a text body) counts as one failure whose message is the
     profile's root `message_field`, or the raw body. Error Text can match it; a Rule ID can't (it has no code).
   - A Rule ID on a profile without `code_field` is not checked; the asserter says so in the "found" attachment.
   - `Occurrences` works as for SOAP (counted over failed items that match Rule ID and Error Text).
   - Attachments reuse the SOAP IDs (`35b0bf`, `418d8f`, `392130`, `3b4195`, `7efb21`, `9c2d47`) and failures
     carry the same `System N Failure` / `System N Error Text Failure` tags, so CSV/Azure reporting and ADO dedup
     handle REST rows unchanged.
   - `FULL_REPORT_COMPARISON` / `FULL_ROW_COMPARISON` (old vs new report diff) are not applied to JSON responses;
     each system is asserted on its own.
3. **MDM:** `resources/rest/mdm.json`, 9 templates, 2 custom functions. Verify end to end against TEST with
   `mdm useradd`, then `mdm licenseadd`.
   **Status: built and unit-tested offline (`tests/test_mdm_transactions.py`); live TEST run pending** (needs the
   client secret). Added on the way: `$vars` helper variables (§5), the `literal` function, `json_templates` in
   `main.spec`, and `tools/mdm_smoke.py` for a quick live check outside Excel/GUI.
4. **GUI and docs:** credentials and custom-URL fields, JSON pretty-printing, Help tab section, and a pointer from
   `request_mapper_transaction_flows.md`.
   **Status: done.** Notes:
   - The REST custom URL field was later removed: REST takes the host of the shared 2.0 custom URL.
   - **Follow-up: Secrets tab (§14.1).** Replaced the Batch tab's per-service secret fields, which only reached
     Batch runs and had to be typed every session.
   - The GUI's 2.0 environments are `test`/`dev`/`uat`/`stage`/`custom`, so `mdm.json` has a `test` entry (the
     TEST URLs) next to `default` (used when no environment is set, e.g. `tools/mdm_smoke.py`).
   - JSON pretty-printing: REST Allure attachments were already pretty JSON, so the Batch results views needed no
     change; `utils.xml_utils.format_xml` (Manual/Encoder "Format XML" buttons) now also formats JSON.
   - Help tab: new "REST Transactions" section; the three new functions are listed under Custom Functions.
5. **Profile-free assertions (§8.5).** `json_path.select`, `rest_checks` package, `custom_assert` hand-off, Help tab
   update, unit tests (`test_json_path.py` selectors and strict traversal, `test_rest_checks.py` per operator, check
   and parse error, `test_json_asserter.py` hand-off and collect-all reporting).
   **Status: done.** 130 new cases in `tests/test_rest_checks.py`, 4 in `tests/test_json_asserter.py`; existing
   tests unchanged.

---

## 17. Decisions taken (flag any you disagree with)

1. **1-based** indices in JSON test-data paths, for consistency with the existing XML syntax.
2. **The registry is JSON files** under `resources/rest/`, one per service, rather than Python classes per
   transaction.
3. **A failing prerequisite stops the chain** instead of continuing to the request under test.
4. **Rule ID ↔ `reasonCode`, Error Text ↔ `message`** for REST `Fail` objectives.
5. The **DEV MDM URL is not used.** Only TEST is configured as `default`. Other environments get added to
   `base_urls` when known.
6. **Mixed REST/SOAP sequences are declared as `flows`** in the registry and run by the generic `FlowMapper`. The
   existing hand-written SOAP mappers are not modified to call REST steps.
7. **One shared variables list per flow, latest name wins**, which is the same behaviour SOAP full scenarios have
   today.
8. *(§8.5)* REST custom-assert lines **evaluate every line before failing**; SOAP keeps stopping at the
   first failure.
9. *(§8.5)* `Json` lines use **strict list traversal** (no implicit `[1]`); the legacy `Response` line and
   templates keep the implicit first item.
10. *(§8.5)* Unquoted values compare as **text**; quoted values also require a JSON string.
