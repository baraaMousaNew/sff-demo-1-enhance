"""Request mappers: what a test case's request name sends, in which order, and which response it asserts.

Most mappers are declared as data on ChainMapper: `steps` (sent first in a full scenario) and `request` (the request
under test), each a Step (template, Precondition prefix, sender, Allure title). Routing from request names is in
request_mapper_context.py. Sections, in order:
  - AbstractRequestMapper, Step, ChainMapper and the Test Data options shared by every chain
  - SOAP transactions (PersonRegister ... PayForQuality), PreconditionClaimSubmission
  - Assertion-tab transactions (SearchTransactions ... GetPersonInsuranceHistory), not chains
  - MDM REST transactions, SOAP chains sent as MDM users (MdmSoapRequest)
  - COC Reconciliation (CocRequest, coc_request)
DB steps (DbStep: a query of sql_templates/ run between two requests) are run by ChainMapper; COC chains name them.
"""
import json
import os
import re
from abc import abstractmethod, ABC
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Callable, NamedTuple, Optional, Tuple

import allure

from functions.custom_functions import get_login_from_id, get_password_from_id, generate_numbers_id
from utils.asserter.asserter import XMLAsserterContext
from utils.asserter.json_asserter import JsonAsserterContext
from utils.db.connection import db_client, describe_connection
from utils.db.params import resolve_params
from utils.db.sql_templates import inline_values, sql_template
from utils.env_vars import EnvVar
from utils.request_sender.send_coc_request import SendCocDetailsEnquiry, SendCocReconciliationStatus, SendCocActions, \
    SendCocPenaltyAdjustment
from utils.request_sender.send_mdm_request import SendMdmBulkUsersInsert, SendMdmUserAdd, SendMdmLicenseAdd, \
    SendMdmLicenseRemove, SendMdmLicenseRevoke, SendMdmReset, SendMdmUserRemove, SendMdmUserRevoke
from utils.request_sender.send_request import SendClaimChecker, SendClaimCheckerZipped, SendClaimCountConciliation, \
    SendClaimSubmission, SendClaimSubmissionZipped, SendCostSubmission, SendCostSubmissionZipped, \
    SendDownloadTransaction, SendGetNewPriorAuthorizationTransactions, SendGetNewTransaction, \
    SendGetPersonInsuranceHistory, SendPayForQuality, SendPersonRegister, SendPersonRegisterProvider, \
    SendPersonRegisterTPA, SendPriorAuthorization, SendPriorAuthorizationTPA, SendPriorRequest, \
    SendPriorRequestMultipleXmls, SendPriorRequestZipped, SendRemittanceAdvice, SendRemittanceAdviceTPA, \
    SendRequestCoc, SendSearchTransactions, SendSetTransactionDownloaded
from utils.request_sender.send_request_context import SendRequestContext
from utils.request_sender.system_enums import Systems
from utils.rest.registry import rest_registry
from utils.rest.rest_client import RawBody
from utils.rest.send_rest_request import SendRestRequest
from utils.template_generator.request_transaction_mapper import get_transaction_from_request
from utils.template_generator.requests_name_enums import RequestsName, RequestPrefix
from utils.template_generator.template_generator import GetRequestTemplate

N, P = RequestsName, RequestPrefix


def extract_step_live_data(prerequisites, step_prefix):
    """Pull the 'StepPrefix.path=value' entries for one chain step out of the Precondition string.

    Returns (step_live_data, remaining_prerequisites). remaining_prerequisites has this step's entries
    removed and is meant to be threaded into the next step's extract_step_live_data call, so that whatever
    is left after the last step in a chain didn't match any known step prefix — the caller should raise on
    a non-empty remainder at that point.

    For the bare (1st-occurrence) prefix, 'StepPrefix[1].path=value' is also accepted as an alias.
    """
    if not prerequisites:
        return None, prerequisites
    prefixes = [f"{step_prefix}."]
    if "[" not in step_prefix:
        prefixes.append(f"{step_prefix}[1].")
    matches = []
    remaining = []
    for pair in prerequisites.split(';'):
        stripped = pair.strip()
        if not stripped:
            continue
        for prefix in prefixes:
            if stripped.lower().startswith(prefix.lower()):
                matches.append(stripped[len(prefix):])
                break
        else:
            remaining.append(stripped)
    step_live_data = ';'.join(matches) if matches else None
    remaining_prerequisites = ';'.join(remaining) if remaining else None
    return step_live_data, remaining_prerequisites


def _upload_response(prerequisite_response, upstream):
    """Upload mappers return template_flow (a list) as the 3rd element; assertion mappers return the
    upload's response dict. Only a dict means an upstream assertion step already resolved it."""
    return upstream if isinstance(upstream, dict) else prerequisite_response


class AbstractRequestMapper(ABC):

    def __init__(self, prerequisites):
        self.prerequisites = prerequisites
        self.template_flow = []

    def _should_use_single_request(self):
        """Check if execution sequence is not 'full_scenario'"""
        execution_sequence = os.environ.get(EnvVar.SOAP_EXECUTION_SEQUENCE)
        return execution_sequence != "full_scenario"

    def _record_template(self, base_label, template):
        """Record under <base_label>, or <base_label>[n] for its n-th occurrence. A step skipped by Chain.Skip still
        counts, so the steps after it keep the labels they have without the skip."""
        skipped = getattr(self, "skipped_labels", {}).get(base_label, 0)
        occurrence = 1 + skipped + sum(1 for label, _ in self.template_flow
                                        if label == base_label or label.startswith(f"{base_label}["))
        label = base_label if occurrence == 1 else f"{base_label}[{occurrence}]"
        self.template_flow.append((label, template))

    @abstractmethod
    def do_request(self, live_data, system: Systems):
        pass

    def create_asserter(self, response, system_index=1):
        """Asserter for this mapper's response: XML here; ChainMapper picks it from the sender of its request."""
        return XMLAsserterContext(response, system_index=system_index)

    def _split_step_live_data(self, prefixes):
        """The Precondition entries of each chain step, in step order. A prefix that repeats takes its occurrence
        number, as _record_template labels it (CocResubmitted, CocResubmitted[2]). Raises on entries no step takes."""
        step_live_data, remaining = self._take_step_live_data(prefixes)
        if remaining:
            raise Exception(f"Unconsumed precondition entries (no matching step in this flow): {remaining}")
        return step_live_data

    def _take_step_live_data(self, prefixes):
        """(the entries of each step, the entries no step takes)."""
        remaining = self.prerequisites
        step_live_data = []
        for position, prefix in enumerate(prefixes):
            occurrence = prefixes[:position].count(prefix) + 1
            label = prefix if occurrence == 1 else f"{prefix}[{occurrence}]"
            step_data, remaining = extract_step_live_data(remaining, label)
            step_live_data.append(step_data)
        return step_live_data, remaining

    def _send_step(self, system: Systems, request_name, prefix, sender, live_data=None, variables=None, check=True,
                   title=None):
        """Build one chain step from its template, send it and check it succeeded (unless check is False). Returns
        (response, template, variables); the variables carry on to the next step. A REST step's JSON response is
        recorded too, as '<prefix>Response', so Objective lines can read it: {{PRE_TEMPLATE.<prefix>Response.path}}."""
        with allure.step(title or f"Get {request_name} request"):
            template, variables, live_data = GetRequestTemplate().get_template_request(
                request_name=request_name, variables=variables, live_data=live_data)
            self._record_template(prefix, template)
        response = SendRequestContext().send_request(system, sender(template, live_data))
        self._record_rest_response(sender, prefix, response)
        if check:
            asserter_for(sender, response).assert_no_errors()
        return response, template, variables

    def _record_rest_response(self, sender, prefix, response):
        if not _is_rest(sender):
            return
        last = response[-1] if isinstance(response, list) else response
        try:
            body = json.loads((last or {}).get('content') or "")
        except (TypeError, ValueError):
            return
        if isinstance(body, (dict, list)):
            self._record_template(f"{prefix}Response", body)


def asserter_for(sender, response, system_index=1):
    """The asserter of a sender's responses: JSON (with the sender's response profile) for REST, XML for SOAP."""
    if _is_rest(sender):
        return JsonAsserterContext(response, sender.profile(), system_index=system_index)
    return XMLAsserterContext(response, system_index=system_index)


class AbstractAssertionRequestMapper(AbstractRequestMapper):
    """Assertion-tab-only transactions (ASSERTION_MAPPERS, run by utils/assertion_allure_wrapper.py)."""


def _join_live_data(*parts):
    return ";".join(p.strip(";") for p in parts if p and p.strip(";")) or None


@dataclass(frozen=True)
class Step:
    """One transaction of a chain: the template it is built from (request name), its Precondition prefix, its Send
    class, and the live data it always gets. That live data goes before the test case's, so a test case can still
    override it."""
    request_name: str
    prefix: str
    sender: type
    defaults: str = None
    may_fail: bool = False          # sent, but its result does not stop the chain
    title: str = None               # the Allure step its template is built in; default 'Get <request name> request'

    @property
    def step_title(self):
        return self.title or f"Get {self.request_name} request"

    @classmethod
    def of(cls, name, sender, defaults=None):
        """The step of a name that RequestsName and RequestPrefix share, e.g. Step.of("mdm_useradd", SendMdmUserAdd)."""
        return cls(RequestsName[name].value, RequestPrefix[name].value, sender, defaults)


@dataclass(frozen=True)
class DbStep(Step):
    """A query of sql_templates/ (request_name is its name, e.g. 'shift validity date'), run in a full scenario
    between two requests. Its Precondition prefix is Db<QueryName> (DbShiftValidityDate.<param>=<value> overrides a
    param). What it ran is recorded as <prefix> ({"sql", "params"}) and its result as <prefix>Response
    ({"row_count", "rows"}), so later params and Objective lines can read them with PRE_TEMPLATE."""
    sender: type = None


def db_step(name):
    template = sql_template(name)
    return DbStep(template.name, template.prefix, None, title=f"Run DB query: {template.name}")


def _db_overrides(template, live_data, prefix):
    """The params a test case gives a DB step: its 'name=value' Precondition entries."""
    overrides = {}
    declared = {name.lower(): name for name in template.params}
    for entry in (live_data or "").split(";"):
        if not entry.strip():
            continue
        name, separator, value = entry.partition("=")
        name = name.strip()
        if not separator or name.lower() not in declared:
            known = ", ".join(template.params) or "none"
            raise Exception(f"{prefix}.{entry.strip()}: '{name}' is not a param of DB query '{template.name}' "
                            f"({template.path}). Its params: {known}")
        overrides[declared[name.lower()]] = value.strip()
    return overrides


def _plain(value):
    """A DB value as the report and PRE_TEMPLATE paths can hold it (JDBC dates, decimals... become text)."""
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


def _db_result(result):
    """A statement's result as Db<Query>Response records it."""
    return {"row_count": result["row_count"], "columns": list(result.get("columns") or []),
            "rows": [{k: _plain(v) for k, v in row.items()} for row in result["rows"]],
            **({"error": result["error"]} if "error" in result else {})}


def _soap(name: RequestsName, prefix: RequestPrefix, sender, title):
    return Step(name.value, prefix.value if prefix else None, sender, title=title)


def _with_defaults(step: Step, live_data):
    return _join_live_data(step.defaults, live_data) if step.defaults else live_data


REST_VARIANT = "variant"
REST_RAW_BODY = "rawbody"
_REST_OPTION = re.compile(r'^\s*rest\.(\w+)\s*=(.*)$', re.IGNORECASE | re.DOTALL)


def _pop_rest_options(live_data):
    """Take the 'Rest.<option>=value' entries (Variant, RawBody) out of the request under test's Test Data. They
    change how it is sent, not its body. Returns ({option: value}, the remaining live data); with no option the
    live data is returned as it is."""
    if not live_data:
        return {}, live_data
    options, remaining = {}, []
    for entry in live_data.split(';'):
        match = _REST_OPTION.match(entry)
        if not match:
            remaining.append(entry)
            continue
        option, value = match.group(1).lower(), match.group(2).strip()
        if option not in (REST_VARIANT, REST_RAW_BODY):
            raise Exception(f"Unknown Test Data option 'Rest.{match.group(1)}'. Known: Rest.Variant, Rest.RawBody")
        options[option] = value
    if not options:
        return options, live_data
    return options, _join_live_data(*remaining)


_CHAIN_OPTION = re.compile(r'^\s*chain\.(\w+)\s*=(.*)$', re.IGNORECASE | re.DOTALL)


def _pop_chain_skip(live_data):
    """Take the 'Chain.Skip=<label>, <label>...' entries out of the Test Data. Returns ({label in lower case, without
    a [1]: the label as written}, the remaining live data); with no entry the live data is returned as it is."""
    if not live_data:
        return {}, live_data
    skip, remaining, found = {}, [], False
    for entry in live_data.split(';'):
        match = _CHAIN_OPTION.match(entry)
        if not match:
            remaining.append(entry)
            continue
        if match.group(1).lower() != "skip":
            raise Exception(f"Unknown Test Data option 'Chain.{match.group(1)}'. Known: Chain.Skip")
        labels = [label.strip() for label in match.group(2).split(",") if label.strip()]
        if not labels:
            raise Exception("Chain.Skip names no step. Give the step labels, e.g. Chain.Skip=CocDetailsEnquiry[2]")
        skip.update({re.sub(r"\[1\]$", "", label.lower()): label for label in labels})
        found = True
    return (skip, _join_live_data(*remaining)) if found else (skip, live_data)


def _step_labels(prefixes):
    """Each step's label: its prefix, or <prefix>[n] for its n-th occurrence (as Precondition entries name it)."""
    return [prefix if prefixes[:i].count(prefix) == 0 else f"{prefix}[{prefixes[:i].count(prefix) + 1}]"
            for i, prefix in enumerate(prefixes)]


def _is_rest(sender):
    return isinstance(sender, type) and issubclass(sender, SendRestRequest)


class ChainMapper(AbstractRequestMapper):
    """A request mapper declared as data: `request` is the request under test and `steps` the transactions sent
    before it, in order, in a full scenario. Each step must succeed (unless may_fail), takes the Precondition entries
    with its own prefix (a repeated prefix takes its occurrence: CocResubmitted[2].) and passes its variables on to
    the next step and to the request under test. Single API sends the request under test only, built from
    `single_request` when it has its own template (the '... isolated' ones); a `full_scenario_only` mapper refuses it.

    A Precondition entry whose prefix is not a step of the chain is an error, in both execution sequences (in single
    API the steps' entries are accepted but not sent).

    Test Data entries for a REST request under test only (not sent in the body):
      Rest.Variant=<name>   send it as a variant of its resources/rest/<service>.json (another token scope, no token)
      Rest.RawBody=<text>   send <text> as the body, as is (e.g. invalid JSON); the template is not used

    Test Data entry for any chain (not sent in the body):
      Chain.Skip=<label>, <label>...   do not send these steps of the chain, named as Precondition entries name them
                                       (PersonRegister, CocDetailsEnquiry[3]). The others keep their labels: skipping
                                       CocDetailsEnquiry leaves CocDetailsEnquiry[2]. A label that is no step of the
                                       chain, the request under test, or a Precondition entry for a skipped step is
                                       an error. A variable the skipped step would set must then come from Test Data.

    Hooks for chains that need more than data: chain() for steps that depend on the request (COC),
    initial_variables() for values every step can read, live_data_for(step, live_data) for live data computed during
    the chain, after_step(step, response, variables) to read a step's response into the variables."""
    request: Step = None
    steps = ()
    single_request: str = None
    full_scenario_only = False

    def chain(self):
        return self.steps

    def initial_variables(self):
        return None

    def live_data_for(self, step: Step, live_data):
        return _with_defaults(step, live_data)

    def after_step(self, step: Step, response, variables):
        return variables

    def do_request(self, system: Systems, live_data=None):
        single = self._should_use_single_request()
        if single and self.full_scenario_only:
            raise Exception("Please use full scenario for this transaction type")
        chain = self.chain()
        step_live_data = self._split_step_live_data([step.prefix for step in chain])
        skip, live_data = _pop_chain_skip(live_data)
        skipped = self._skipped_steps(chain, step_live_data, skip)
        if single:
            chain, step_live_data = (), []
        variables = self.initial_variables()
        self.skipped_labels = {}
        for position, (step, step_data) in enumerate(zip(chain, step_live_data)):
            if position in skipped:
                with allure.step(f"Skipped (Chain.Skip): {step.step_title}"):
                    pass
                for label in (step.prefix, f"{step.prefix}Response"):
                    self.skipped_labels[label] = self.skipped_labels.get(label, 0) + 1
                continue
            if isinstance(step, DbStep):
                self._run_db_step(step, step_data, variables)
                continue
            response, _, variables = self._send_step(system, step.request_name, step.prefix, step.sender,
                                                     self.live_data_for(step, step_data), variables,
                                                     check=not step.may_fail, title=step.title)
            variables = self.after_step(step, response, variables)
        options, live_data = _pop_rest_options(live_data)
        if options and not _is_rest(self.request.sender):
            raise Exception(f"Rest.Variant and Rest.RawBody apply to REST requests only, not to "
                            f"{self.request.request_name}")
        request_name = (self.single_request if single else None) or self.request.request_name
        with allure.step(self.request.step_title):
            template, variables, live_data = GetRequestTemplate().get_template_request(
                request_name=request_name, variables=variables,
                live_data=self.live_data_for(self.request, live_data))
            if REST_RAW_BODY in options:
                template, live_data = RawBody(options[REST_RAW_BODY]), None   # the template is not sent
            self._record_template(self.request.prefix, template)
        return SendRequestContext().send_request(system, self._sender(template, live_data, options.get(REST_VARIANT))), \
            template, list(self.template_flow)

    def _run_db_step(self, step: DbStep, live_data, variables):
        """Fill the query's params from the chain so far (the test case's Precondition entries first, then the
        file's defaults), run it on the run's connection and check its row count (unless may_fail)."""
        template = sql_template(step.request_name)
        with allure.step(step.step_title):
            overrides = _db_overrides(template, live_data, step.prefix)
            params = resolve_params(
                {name: overrides.get(name, default) for name, default in template.params.items()},
                variables, self.template_flow, where=f"DB query '{template.name}'",
                missing=lambda name: f"DB query '{template.name}' needs param '{name}': its file gives no value, "
                                     f"so give it in the Precondition: {step.prefix}.{name}=<value>")
            statements = [(sql, [params[name] for name in names]) for sql, names in template.statements]
            allure.attach(f"-- {template.path} on {describe_connection()}\n{template.sql}\n\n" +
                          "\n".join(f"{name} = {value!r}" for name, value in params.items()),
                          name="SQL", attachment_type=allure.attachment_type.TEXT)
            ready = ";\n\n".join(inline_values(sql, values) for sql, values in statements)
            allure.attach(f"-- To read or to run on the Database tab. The run sent these values as bound "
                          f"parameters, as text.\n{ready}",
                          name="SQL (ready to run)", attachment_type=allure.attachment_type.TEXT)
            self._record_template(step.prefix, {"sql": template.sql, "params": dict(params)})

            def check_rows(number, result):
                if not template.rows_ok(result["row_count"]):
                    which = f" (statement {number} of {len(statements)})" if len(statements) > 1 else ""
                    raise AssertionError(f"DB query '{template.name}'{which} affected or returned "
                                         f"{result['row_count']} row(s); expected {template.expect_rows} "
                                         f"({template.path}). Nothing was committed. Params: {params}")

            client = db_client()     # no connection stops the chain, also for a step that may fail
            try:
                results = client.run_all(statements, check=None if step.may_fail else check_rows)
            except AssertionError:
                raise
            except Exception as e:
                if not step.may_fail:
                    raise Exception(f"DB query '{template.name}' failed: {e}") from e
                results = [{"columns": [], "rows": [], "row_count": 0, "error": str(e)}]
            results = [_db_result(result) for result in results]
            result = dict(results[-1])          # the last statement's result, so a final SELECT feeds later steps
            if len(template.statements) > 1:
                result["statements"] = results
            self._record_template(f"{step.prefix}Response", result)
            allure.attach(json.dumps(result, indent=2, ensure_ascii=False, default=str), name="DB result",
                          attachment_type=allure.attachment_type.JSON)

    def _sender(self, template, live_data, variant=None):
        if not variant:
            return self.request.sender(template, live_data)
        service = rest_registry().get_service(self.request.sender.service).variant(variant)
        allure.attach(f"{service.name} variant '{service.variant_name}'", name="REST service variant",
                      attachment_type=allure.attachment_type.TEXT)
        return self.request.sender(template, live_data, service=service)

    def unknown_preconditions(self):
        """The Precondition entries that no step of this flow takes (None if all are taken): what do_request rejects,
        in either execution sequence. Sends nothing; tools/check_preconditions.py uses it to scan test cases."""
        return self._take_step_live_data([step.prefix for step in self.chain()])[1]

    def precondition_prefixes(self):
        """The Precondition prefixes this flow takes, in step order (a repeated step takes [n])."""
        return _step_labels([step.prefix for step in self.chain()])

    def _skipped_steps(self, chain, step_live_data, skip):
        """The positions in the chain of the steps Chain.Skip names (checked in single API too, where none is sent)."""
        if not skip:
            return set()
        *labels, under_test = _step_labels([step.prefix for step in chain] + [self.request.prefix])
        positions = {label.lower(): i for i, label in enumerate(labels)}
        for key, written in skip.items():
            if key in positions:
                continue
            if key == re.sub(r"\[1\]$", "", (under_test or "").lower()):
                raise Exception(f"Chain.Skip: '{written}' is the request under test, which is always sent. "
                                f"Steps of this chain: {', '.join(labels) or 'none'}")
            raise Exception(f"Chain.Skip: '{written}' is no step of this chain. Its steps: {', '.join(labels) or 'none'}")
        skipped = {positions[key] for key in skip}
        for i in sorted(skipped):
            if step_live_data[i]:
                raise Exception(f"Chain.Skip skips {labels[i]}, but the Precondition gives it entries: "
                                f"{step_live_data[i]}. Remove them, or do not skip the step.")
        return skipped

    def create_asserter(self, response, system_index=1):
        return asserter_for(self.request.sender, response, system_index=system_index)


# The SOAP transactions, as chain steps. title is the Allure step the template is built in.
PERSON_REGISTER = _soap(N.person_register, P.person_register, SendPersonRegister, 'Get person register request')
PERSON_REGISTER_TPA = _soap(N.person_register_tpa, P.person_register,
                            SendPersonRegisterTPA, 'Get person register request')
PERSON_REGISTER_SELF_PAY = _soap(N.person_register_self_pay, P.person_register,
                                 SendPersonRegisterProvider, 'Get person register request')
PERSON_REGISTER_RESUBMISSION = _soap(N.person_register_resubmission, P.person_register,
                                     SendPersonRegister, 'Get person register request')
PRIOR_REQUEST = _soap(N.prior_request, P.prior_request, SendPriorRequest, 'Get prior request')
PRIOR_REQUEST_TO_TPA = _soap(N.prior_request_to_tpa, P.prior_request, SendPriorRequest, 'Get prior request')
PRIOR_REQUEST_CONSULTATION = _soap(N.prior_request_consultation, P.prior_request, SendPriorRequest, 'Get prior request')
PRIOR_REQUEST_MULTIPLE_ACTIVITIES = _soap(N.prior_request_multiple_activities, P.prior_request,
                                          SendPriorRequest, 'Get prior request')
PRIOR_REQUEST_PRESCRIPTION = _soap(N.prior_request_prescription, P.prior_request,
                                   SendPriorRequest, 'Get prior request - prescription')
PRIOR_REQUEST_CANCELLATION = _soap(N.prior_request_cancellation, P.prior_request,
                                   SendPriorRequest, 'Get prior request - cancellation')
PRIOR_REQUEST_EXTENSION = _soap(N.prior_request_extension, P.prior_request,
                                SendPriorRequest, 'Get prior request - extension')
PRIOR_REQUEST_ELIGIBILITY = _soap(N.prior_request_eligibility, P.prior_request,
                                  SendPriorRequest, 'Get prior request - eligibility')
PRIOR_REQUEST_RESUBMISSION = _soap(N.prior_request_resubmission, P.prior_request,
                                   SendPriorRequest, 'Get prior request resubmission')
PRIOR_REQUEST_GREATER_THAN_6MB = _soap(N.prior_request_greater_than_6MB, P.prior_request,
                                       SendPriorRequest, 'Get prior request resubmission')
PRIOR_AUTHORIZATION = _soap(N.prior_authorization, P.prior_authorization,
                            SendPriorAuthorization, 'Get prior authorization request')
PRIOR_AUTHORIZATION_TPA = _soap(N.prior_authorization_tpa, P.prior_authorization,
                                SendPriorAuthorizationTPA, 'Get prior authorization request')
PRIOR_AUTHORIZATION_PRESCRIPTION = _soap(N.prior_authorization_prescription, P.prior_authorization,
                                         SendPriorAuthorization, 'Get prior authorization request')
PRIOR_AUTHORIZATION_CANCELLATION = _soap(N.prior_authorization_cancellation, P.prior_authorization,
                                         SendPriorAuthorization, 'Get prior authorization request')
PRIOR_AUTHORIZATION_EXTENSION = _soap(N.prior_authorization_extension, P.prior_authorization,
                                      SendPriorAuthorization, 'Get prior authorization request')
PRIOR_AUTHORIZATION_ELIGIBILITY = _soap(N.prior_authorization_eligibility, P.prior_authorization,
                                        SendPriorAuthorization, 'Get prior authorization request')
PRIOR_AUTHORIZATION_LARGE = _soap(N.prior_authorization_large, P.prior_authorization,
                                  SendPriorAuthorization, 'Get prior authorization request - large')
CLAIM_SUBMISSION = _soap(N.claim_submission, P.claim_submission, SendClaimSubmission, 'Get claim submission request')
CLAIM_SUBMISSION_SELF_PAY = _soap(N.claim_submission_self_pay, P.claim_submission,
                                  SendClaimSubmission, 'Get claim submission request')
CLAIM_SUBMISSION_TO_TPA = _soap(N.claim_submission_to_tpa, P.claim_submission,
                                SendClaimSubmission, 'Get claim submission request')
CLAIM_SUBMISSION_MULTIPLE_ACTIVITIES = _soap(N.claim_submission_multiple_activities, P.claim_submission,
                                             SendClaimSubmission, 'Get claim submission request')
CLAIM_SUBMISSION_MULTIPLE_CLAIMS = _soap(N.claim_submission_multiple_claims, P.claim_submission,
                                         SendClaimSubmission, 'Get claim submission request')
CLAIM_SUBMISSION_HAAD = _soap(N.claim_submission_haad, P.claim_submission,
                              SendClaimSubmission, 'Get claim submission request')
CLAIM_SUBMISSION_RESUBMISSION = _soap(N.claim_submission_resubmission, P.claim_submission,
                                      SendClaimSubmission, 'Get claim resubmission request')
CLAIM_SUBMISSION_SECOND_RESUBMISSION = _soap(N.claim_submission_second_resubmission, P.claim_submission,
                                             SendClaimSubmission, 'Get second claim resubmission request')
CLAIM_RESUBMISSION_CORRECTION = _soap(N.claim_resubmission_correction, P.claim_submission,
                                      SendClaimSubmission, 'Get claim resubmission request')
CLAIM_RESUBMISSION_NO_REMITTANCE = _soap(N.claim_resubmission_no_remittance, P.claim_submission,
                                         SendClaimSubmission, 'Get claim resubmission request')
CLAIM_CHECKER = _soap(N.claim_checker, P.claim_checker, SendClaimChecker, 'Get claim checker request')
CLAIM_CHECKER_NO_PRIOR_AUTHORIZATION = _soap(N.claim_checker_no_prior_authorization, P.claim_checker,
                                             SendClaimChecker, 'Get claim checker request')
CLAIM_CHECKER_MULTIPLE_CLAIMS = _soap(N.claim_checker_multiple_claims, P.claim_checker,
                                      SendClaimCheckerZipped, 'Get claim checker request')
CLAIM_CHECKER_RESUBMISSION = _soap(N.claim_checker_resubmission, P.claim_checker,
                                   SendClaimChecker, 'Get claim checker resubmission request')
CLAIM_CHECKER_SECOND_RESUBMISSION = _soap(N.claim_checker_second_resubmission, P.claim_checker,
                                          SendClaimChecker, 'Get second claim checker resubmission request')
CLAIM_CHECKER_NO_REMITTANCE = _soap(N.claim_checker_no_remittance, P.claim_checker_no_remittance,
                                    SendClaimChecker, 'Get claim checker no remittance request')
CLAIM_CHECKER_SELF_PAY = _soap(N.claim_checker_self_pay, P.claim_checker_self_pay,
                               SendClaimChecker, 'Get claim checker self pay request')
REMITTANCE_ADVICE = _soap(N.remittance_advice, P.remittance_advice,
                          SendRemittanceAdvice, 'Get remittance advice request')
REMITTANCE_ADVICE_TPA = _soap(N.remittance_advice_tpa, P.remittance_advice,
                              SendRemittanceAdviceTPA, 'Get remittance advice request')
REMITTANCE_ADVICE_MULTIPLE_ACTIVITIES = _soap(N.remittance_advice_multiple_activities, P.remittance_advice,
                                              SendRemittanceAdvice, 'Get remittance advice request')
REMITTANCE_ADVICE_MULTIPLE_CLAIMS = _soap(N.remittance_advice_multiple_claims, P.remittance_advice,
                                          SendRemittanceAdvice, 'Get remittance advice request')
REMITTANCE_ADVICE_TKBK = _soap(N.remittance_advice_tkbk, P.remittance_advice,
                               SendRemittanceAdvice, 'Get remittance advice request')
REMITTANCE_ADVICE_SECOND_TKBK = _soap(N.remittance_advice_second_tkbk, P.remittance_advice_tkbk,
                                      SendRemittanceAdvice, 'Get remittance advice request')
SECOND_REMITTANCE_ADVICE = _soap(N.second_remittance_advice, P.remittance_advice,
                                 SendRemittanceAdvice, 'Get remittance advice request')
COST_SUBMISSION = _soap(N.cost_submission, P.cost_submission, SendCostSubmission, 'Get cost submission request')
COST_SUBMISSION_MULTIPLE_CLAIMS = _soap(N.cost_submission_multiple_claims, P.cost_submission,
                                        SendCostSubmission, 'Get cost submission multiple claims request')
COST_RESUBMISSION = _soap(N.cost_resubmission, P.cost_submission, SendCostSubmission, 'Get cost resubmission request')
PAY_FOR_QUALITY = _soap(N.pay_for_quality, P.pay_for_quality, SendPayForQuality, 'Get pay for quality request')


class PersonRegister(ChainMapper):
    request = PERSON_REGISTER


class PersonRegisterTPA(ChainMapper):
    request = PERSON_REGISTER_TPA


class PersonRegisterResubmission(ChainMapper):
    steps = (PERSON_REGISTER,)
    request = PERSON_REGISTER_RESUBMISSION
    single_request = N.person_register.value


class PriorRequest(ChainMapper):
    steps = (PERSON_REGISTER,)
    request = PRIOR_REQUEST
    single_request = N.prior_request_isolated.value


class PriorRequestToTPA(ChainMapper):
    steps = (PERSON_REGISTER,)
    request = PRIOR_REQUEST_TO_TPA
    single_request = N.prior_request_to_tpa_isolated.value


class PriorRequestGreaterThan6MB(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, replace(PRIOR_AUTHORIZATION, title='Get prior authorization'),)
    request = PRIOR_REQUEST_GREATER_THAN_6MB
    single_request = N.prior_request_greater_than_6MB_isolated.value


class ClaimResubmissionConsultation(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_CONSULTATION, CLAIM_SUBMISSION, REMITTANCE_ADVICE)
    request = CLAIM_SUBMISSION_RESUBMISSION
    full_scenario_only = True


class ClaimResubmissionConsultationNoRemittance(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_CONSULTATION, CLAIM_SUBMISSION)
    request = CLAIM_RESUBMISSION_NO_REMITTANCE
    full_scenario_only = True


class PriorRequestResubmission(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, replace(PRIOR_AUTHORIZATION, title='Get prior authorization'),)
    request = PRIOR_REQUEST_RESUBMISSION
    single_request = N.prior_request_resubmission_isolated.value


class PriorRequestMultipleXmls(ChainMapper):
    steps = (PERSON_REGISTER,)
    request = replace(PRIOR_REQUEST, sender=SendPriorRequestMultipleXmls)


class PriorAuthorization(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST)
    request = PRIOR_AUTHORIZATION
    single_request = N.prior_authorization_isolated.value


class PriorAuthorizationTPA(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_TO_TPA)
    request = PRIOR_AUTHORIZATION_TPA
    single_request = N.prior_authorization_tpa_isolated.value


class ClaimSubmission(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST)
    request = CLAIM_SUBMISSION
    single_request = N.claim_submission_isolated.value


class ClaimSubmissionSelfPay(ChainMapper):
    steps = (PERSON_REGISTER_SELF_PAY,)
    request = CLAIM_SUBMISSION_SELF_PAY
    single_request = N.claim_submission_isolated.value


class ClaimSubmissionMultipleActivities(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_MULTIPLE_ACTIVITIES)
    request = CLAIM_SUBMISSION_MULTIPLE_ACTIVITIES
    single_request = N.claim_submission_multiple_activities_isolated.value


class RemittanceAdviceMultipleActivities(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_MULTIPLE_ACTIVITIES, CLAIM_SUBMISSION_MULTIPLE_ACTIVITIES)
    request = REMITTANCE_ADVICE_MULTIPLE_ACTIVITIES
    single_request = N.remittance_advice_multiple_activities_isolated.value


class ClaimSubmissionToTPA(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_TO_TPA)
    request = CLAIM_SUBMISSION_TO_TPA
    single_request = N.claim_submission_to_tpa_isolated.value


class ClaimSubmissionMultipleClaims(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, replace(PRIOR_AUTHORIZATION, title='Get prior authorization'),)
    request = CLAIM_SUBMISSION_MULTIPLE_CLAIMS
    single_request = N.claim_submission_multiple_claims_isolated.value


class ClaimSubmissionMultipleClaimsZipped(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, replace(PRIOR_AUTHORIZATION, title='Get prior authorization'),)
    request = replace(CLAIM_SUBMISSION_MULTIPLE_CLAIMS, sender=SendClaimSubmissionZipped)
    single_request = N.claim_submission_multiple_claims_isolated.value


class ClaimChecker(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, PRIOR_AUTHORIZATION)
    request = CLAIM_CHECKER
    single_request = N.claim_checker_isolated.value


class ClaimCheckerNoPriorAuthorization(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST)
    request = CLAIM_CHECKER_NO_PRIOR_AUTHORIZATION
    single_request = N.claim_checker_no_prior_authorization_isolated.value


class ClaimCheckerResubmission(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION, REMITTANCE_ADVICE)
    request = CLAIM_CHECKER_RESUBMISSION
    single_request = N.claim_checker_resubmission_isolated.value


class ClaimCheckerNoRemittance(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION)
    request = CLAIM_CHECKER_NO_REMITTANCE
    single_request = N.claim_checker_no_remittance_isolated.value


class ClaimCheckerConsultationNoRemittance(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_CONSULTATION, CLAIM_SUBMISSION)
    request = CLAIM_CHECKER_NO_REMITTANCE
    single_request = N.claim_checker_no_remittance_isolated.value


class ClaimCheckerSelfPay(ChainMapper):
    steps = (PERSON_REGISTER_SELF_PAY,)
    request = CLAIM_CHECKER_SELF_PAY
    single_request = N.claim_checker_self_pay_isolated.value


class ClaimCheckerMultipleClaimsZipped(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, PRIOR_AUTHORIZATION)
    request = CLAIM_CHECKER_MULTIPLE_CLAIMS
    single_request = N.claim_checker_multiple_claims_isolated.value


class ClaimCheckerSecondResubmission(ChainMapper):
    steps = (PERSON_REGISTER,
             PRIOR_REQUEST,
             CLAIM_SUBMISSION,
             REMITTANCE_ADVICE,
             replace(CLAIM_SUBMISSION_RESUBMISSION, title='Get first claim resubmission request'),
             replace(SECOND_REMITTANCE_ADVICE, title='Get second remittance advice request'))
    request = CLAIM_CHECKER_SECOND_RESUBMISSION
    full_scenario_only = True


class PersonCorrectedClaimChecker(ChainMapper):
    steps = (PERSON_REGISTER,
             replace(PERSON_REGISTER_RESUBMISSION, title='Get second person register request'),
             PRIOR_REQUEST,
             PRIOR_AUTHORIZATION)
    request = CLAIM_CHECKER
    full_scenario_only = True


class ClaimResubmission(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION, REMITTANCE_ADVICE)
    request = CLAIM_SUBMISSION_RESUBMISSION
    single_request = N.claim_submission_resubmission_isolated.value


class ClaimSecondResubmission(ChainMapper):
    steps = (PERSON_REGISTER,
             PRIOR_REQUEST,
             CLAIM_SUBMISSION,
             replace(CLAIM_SUBMISSION_RESUBMISSION, title='Get first claim resubmission request'))
    request = CLAIM_SUBMISSION_SECOND_RESUBMISSION
    full_scenario_only = True


class ClaimResubmissionToTakeBack(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION, REMITTANCE_ADVICE_TKBK)
    request = CLAIM_RESUBMISSION_CORRECTION
    full_scenario_only = True


class SecondClaimNoRemittance(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION)
    request = CLAIM_RESUBMISSION_NO_REMITTANCE
    full_scenario_only = True


class RemittanceAdvice(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION)
    request = REMITTANCE_ADVICE
    single_request = N.remittance_advice_isolated.value


class RemittanceAdviceTPA(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_TO_TPA, CLAIM_SUBMISSION_TO_TPA)
    request = REMITTANCE_ADVICE_TPA
    single_request = N.remittance_advice_tpa_isolated.value


class SecondRemittanceAdvice(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION, REMITTANCE_ADVICE_TKBK, CLAIM_RESUBMISSION_CORRECTION)
    request = SECOND_REMITTANCE_ADVICE
    full_scenario_only = True


class ThirdRemittanceAdvice(ChainMapper):
    steps = (PERSON_REGISTER,
             PRIOR_REQUEST,
             CLAIM_SUBMISSION,
             replace(REMITTANCE_ADVICE_TKBK, prefix=P.remittance_advice_tkbk.value),
             CLAIM_RESUBMISSION_CORRECTION,
             REMITTANCE_ADVICE_SECOND_TKBK,
             CLAIM_RESUBMISSION_CORRECTION)
    request = SECOND_REMITTANCE_ADVICE
    full_scenario_only = True


class SecondRemittanceAdviceAfterTKBK(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION, REMITTANCE_ADVICE_TKBK)
    request = SECOND_REMITTANCE_ADVICE
    full_scenario_only = True


class SecondRemittanceNoClaimResubmission(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION, REMITTANCE_ADVICE)
    request = replace(SECOND_REMITTANCE_ADVICE, title='Get second remittance advice request')
    full_scenario_only = True


class RemittanceAdviceMultipleClaims(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION_MULTIPLE_CLAIMS)
    request = REMITTANCE_ADVICE_MULTIPLE_CLAIMS
    single_request = N.remittance_advice_multiple_claims_isolated.value


class RemittanceAdviceHAADClaim(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION_HAAD)
    request = REMITTANCE_ADVICE
    full_scenario_only = True


class PriorRequestZipped(ChainMapper):
    steps = (PERSON_REGISTER,)
    request = replace(PRIOR_REQUEST, sender=SendPriorRequestZipped)
    single_request = N.prior_request_isolated.value


class PriorAuthorizationPrescription(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_PRESCRIPTION)
    request = PRIOR_AUTHORIZATION_PRESCRIPTION
    single_request = N.prior_authorization_prescription_isolated.value


class PriorAuthorizationCancellation(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_CANCELLATION)
    request = PRIOR_AUTHORIZATION_CANCELLATION
    single_request = N.prior_authorization_isolated.value


class PriorAuthorizationExtension(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_EXTENSION)
    request = PRIOR_AUTHORIZATION_EXTENSION
    single_request = N.prior_authorization_isolated.value


class PriorAuthorizationEligibility(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST_ELIGIBILITY)
    request = PRIOR_AUTHORIZATION_ELIGIBILITY
    single_request = N.prior_authorization_eligibility_isolated.value


class PriorAuthorizationLarge(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST)
    request = PRIOR_AUTHORIZATION_LARGE


class CostSubmission(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION)
    request = COST_SUBMISSION
    single_request = N.cost_submission_isolated.value


class CostSubmissionZipped(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION)
    request = replace(COST_SUBMISSION, sender=SendCostSubmissionZipped)
    single_request = N.cost_submission_isolated.value


class CostSubmissionMultipleClaims(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION_MULTIPLE_CLAIMS)
    request = COST_SUBMISSION_MULTIPLE_CLAIMS
    single_request = N.cost_submission_multiple_claims_isolated.value


class CostResubmission(ChainMapper):
    steps = (PERSON_REGISTER, PRIOR_REQUEST, CLAIM_SUBMISSION, COST_SUBMISSION)
    request = COST_RESUBMISSION
    single_request = N.cost_resubmission_isolated.value


class PayForQuality(ChainMapper):
    request = PAY_FOR_QUALITY



class PreconditionClaimSubmission(ClaimSubmission):
    """'claim submission (<test data>)': a Claim Submission whose claim takes the text in brackets as test data,
    followed by the row's own Test Data (which wins where both set a field). The Precondition column works as for
    'claim submission'."""

    def __init__(self, prerequisites, claim_test_data):
        super().__init__(prerequisites)
        self.claim_test_data = claim_test_data

    def do_request(self, system: Systems, live_data=None):
        return super().do_request(system, live_data=_join_live_data(self.claim_test_data, live_data))


# --- Assertion tab ---------------------------------------------------------------------------------------------------
# These transactions ask the system about a transaction sent before them. Their Precondition column is a
# newline-separated list: the last line names the transaction to run first (any transaction type, or another
# Assertion-tab one), the lines above it are that transaction's own Precondition. Values are then copied from it
# into the request's template. They run only from the Assertion tab (ASSERTION_MAPPERS).

class Upstream(NamedTuple):
    """The transaction run first: its response, its template, and the response of the upload it led to."""
    response: dict
    template: object
    upload: dict


@dataclass(frozen=True)
class Copy:
    """One value copied from the upstream transaction into the request's template (GetRequestTemplate's
    prerequisites): `field` read from `source(upstream)` into `to`, through `process` if given. With no source,
    `field(upstream)` is the value itself."""
    to: str
    field: object
    source: Optional[Callable] = None
    process: Optional[Callable] = None

    def mapping(self, upstream):
        if self.source is None:
            return {"source": None, "from": self.field(upstream), "to": self.to, "process": self.process}
        return {"source": self.source(upstream), "from": self.field, "to": self.to, "process": self.process}


def _template(upstream): return upstream.template
def _request_xml(upstream): return upstream.response['request_xml']
def _upload_request_xml(upstream): return upstream.upload['request_xml']
def _upload_content(upstream): return upstream.upload['content']


LOGIN_FOR_RECEIVER = (Copy("login", "ReceiverID", _template, get_login_from_id),
                      Copy("pwd", "ReceiverID", _template, get_password_from_id))
SAME_LOGIN = (Copy("login", "login", _request_xml), Copy("pwd", "pwd", _request_xml))


class AssertionMapper(AbstractAssertionRequestMapper):
    """Declare `request` (template, sender, Allure title) and `copies`. do_request returns
    (response, the upstream transaction's template, the upload's response); both are None with no Precondition."""
    request: Step = None
    copies: Tuple[Copy, ...] = ()

    def _run_upstream(self, system):
        lines = self.prerequisites.split('\n') if isinstance(self.prerequisites, str) else list(self.prerequisites)
        name = lines[-1].replace('\t', '').replace('•', '').strip()
        from utils.request_mapper.request_mapper_context import do_precondition_requests
        response, template, upload = do_precondition_requests(name, lines[:-1]).do_request(system)
        XMLAsserterContext(response).assert_no_errors()
        return Upstream(response, template, _upload_response(response, upload))

    def do_request(self, system: Systems, live_data=None):
        upstream = self._run_upstream(system) if self.prerequisites else None
        copies = [copy.mapping(upstream) for copy in self.copies] if upstream else None
        with allure.step(self.request.step_title):
            template, _, live_data = GetRequestTemplate().get_template_request(
                request_name=self.request.request_name, live_data=live_data, prerequisites=copies)
        response = SendRequestContext().send_request(system, self.request.sender(template, live_data))
        return response, upstream and upstream.template, upstream and upstream.upload


class SearchTransactions(AssertionMapper):
    request = _soap(N.search_transactions, None, SendSearchTransactions, "Get search transactions request")
    copies = (Copy("transactionFileName", "fileName", _upload_request_xml),
              Copy("callerLicense", "SenderID", _template),
              Copy("ePartner", "ReceiverID", _template),
              *SAME_LOGIN,
              Copy("transactionID", lambda upstream: get_transaction_from_request(upstream.template.tag)))


class GetNewPriorAuthorizationTransactions(AssertionMapper):
    request = _soap(N.get_new_prior_authorization, None, SendGetNewPriorAuthorizationTransactions,
                    "Get new prior authorization transactions request")
    copies = (Copy("transactionFileName", "fileName", _upload_request_xml),
              Copy("SenderID", "SenderID", _template),
              *LOGIN_FOR_RECEIVER)


class GetNewTransactions(AssertionMapper):
    request = _soap(N.get_new_transactions, None, SendGetNewTransaction, "Get (get new transactions) request")
    copies = (Copy("SenderID", "SenderID", _template), *LOGIN_FOR_RECEIVER)


class DownloadTransaction(AssertionMapper):
    request = _soap(N.download_transaction, None, SendDownloadTransaction, "Get download transaction request")
    copies = (Copy("fileId", "TransactionID", _upload_content), *LOGIN_FOR_RECEIVER)


class SetTransactionDownloaded(AssertionMapper):
    request = _soap(N.set_transaction_downloaded, None, SendSetTransactionDownloaded,
                    "Get set transaction downloaded request")
    copies = (Copy("fileId", "TransactionID", _upload_content), *LOGIN_FOR_RECEIVER)


class Reconciliation(AssertionMapper):
    request = _soap(N.reconciliation_transaction, None, SendClaimCountConciliation, "Get Claim Count Reconciliation")
    copies = (SAME_LOGIN[0], Copy("transactionName", lambda upstream: upstream.template.tag), SAME_LOGIN[1])


class GetPersonInsuranceHistory(AssertionMapper):
    request = _soap(N.get_person_insurance_history, None, SendGetPersonInsuranceHistory, "Get Person Insurance History")
    copies = (SAME_LOGIN[0],
              Copy("EmiratesID", "EmiratesIDNumber", _template),
              Copy("UnifiedID", "UnifiedNumber", _template),
              SAME_LOGIN[1])


MDM_USERADD = Step.of("mdm_useradd", SendMdmUserAdd)
MDM_USERREMOVE = Step.of("mdm_userremove", SendMdmUserRemove)
MDM_USERREVOKE = Step.of("mdm_userrevoke", SendMdmUserRevoke)
MDM_LICENSEADD = Step.of("mdm_licenseadd", SendMdmLicenseAdd)
MDM_LICENSEREMOVE = Step.of("mdm_licenseremove", SendMdmLicenseRemove)
MDM_LICENSEREVOKE = Step.of("mdm_licenserevoke", SendMdmLicenseRevoke)
MDM_RESET = Step.of("mdm_reset", SendMdmReset)


class MdmRequest(ChainMapper):
    """An MDM REST transaction sent on its own (json_templates/mdm/, senders in send_mdm_request.py)."""


class MdmBulkUsersInsert(MdmRequest):
    request = Step.of("mdm_bulk_users_insert", SendMdmBulkUsersInsert)


class MdmUserAdd(MdmRequest):
    request = MDM_USERADD


class MdmUserAddBatch(MdmRequest):
    request = Step.of("mdm_useradd_batch", SendMdmUserAdd)


class MdmUserAddPayer(MdmRequest):
    request = Step.of("mdm_useradd_payer", SendMdmUserAdd)


class MdmUserAddProvider(MdmRequest):
    request = Step.of("mdm_useradd_provider", SendMdmUserAdd)


class MdmUserRequest(MdmRequest):
    """An MDM transaction on an existing user: 'mdm useradd' (prefix MdmUserAdd) runs first and passes on its
    variables (username, license_1, ...), like PriorRequest after PersonRegister."""
    steps = (MDM_USERADD,)


class MdmLicenseAdd(MdmUserRequest):
    request = MDM_LICENSEADD


class MdmLicenseRemove(MdmUserRequest):
    request = MDM_LICENSEREMOVE


class MdmLicenseRevoke(MdmUserRequest):
    request = MDM_LICENSEREVOKE


class MdmReset(MdmUserRequest):
    request = MDM_RESET


class MdmUserRemove(MdmUserRequest):
    request = MDM_USERREMOVE


class MdmUserRevoke(MdmUserRequest):
    request = MDM_USERREVOKE


# The same requests sent after the user or licence was taken away (USER_NOT_ACTIVE / SENDER_NOT_ACTIVE cases).
class MdmLicenseAddRemovedUser(MdmLicenseAdd):
    steps = (MDM_USERADD, MDM_USERREMOVE)


class MdmLicenseAddRevokedUser(MdmLicenseAdd):
    steps = (MDM_USERADD, MDM_USERREVOKE)


class MdmResetRemovedUser(MdmReset):
    steps = (MDM_USERADD, MDM_USERREMOVE)


class MdmResetRevokedUser(MdmReset):
    steps = (MDM_USERADD, MDM_USERREVOKE)


class MdmLicenseRemoveRemovedLicense(MdmLicenseRemove):
    steps = (MDM_USERADD, MDM_LICENSEREMOVE)


MDM_PAYER = "payer"
MDM_PROVIDER = "provider"


class MdmSoapRequest(AbstractRequestMapper):
    """A base SOAP transaction sent as MDM users: 'mdm useradd payer' / 'mdm useradd provider' run first (Precondition
    prefixes MdmUserAddPayer / MdmUserAddProvider), then the base SOAP mapper runs unchanged with each step's login,
    pwd, SenderID and ReceiverID passed as live data. Put it before the base mapper, e.g.
    MdmPriorRequest(MdmSoapRequest, PriorRequest). `logins` lists (step prefix, sender, receiver) in chain order; the
    last one is the request under test. Our entries go before the row's, so the Excel row still overrides them.
    Single API creates no users: the useradd entries of the Precondition column are accepted and not sent."""
    logins = ()
    useradd = {MDM_PAYER: (RequestsName.mdm_useradd_payer.value, RequestPrefix.mdm_useradd_payer.value),
               MDM_PROVIDER: (RequestsName.mdm_useradd_provider.value, RequestPrefix.mdm_useradd_provider.value)}

    def __init__(self, prerequisites):
        super().__init__(prerequisites)
        self.mdm_users = None
        self.mdm_live_data = None

    def _roles(self):
        return [role for role in (MDM_PAYER, MDM_PROVIDER)
                if any(role in (sender, receiver) for _, sender, receiver in self.logins)]

    def do_request(self, system: Systems, live_data=None):
        if self._should_use_single_request():
            # Only the request under test runs, with its isolated template and template credentials.
            for role in self._roles():
                _, self.prerequisites = extract_step_live_data(self.prerequisites, self.useradd[role][1])
            return super().do_request(system=system, live_data=live_data)
        if self.mdm_users is None:
            self.mdm_users = {role: self._create_mdm_user(system, role) for role in self._roles()}
            *chain, (_, sender, receiver) = self.logins
            self.prerequisites = _join_live_data(
                *(self._login_live_data(s, r, f"{prefix}.") for prefix, s, r in chain), self.prerequisites)
            self.mdm_live_data = self._login_live_data(sender, receiver)
        return super().do_request(system=system, live_data=_join_live_data(self.mdm_live_data, live_data))

    def _create_mdm_user(self, system: Systems, role):
        request_name, prefix = self.useradd[role]
        useradd_live_data, self.prerequisites = extract_step_live_data(self.prerequisites, prefix)
        with allure.step(f"Get {request_name} request"):
            useradd_template, variables, useradd_live_data = GetRequestTemplate().get_template_request(
                request_name=request_name, live_data=useradd_live_data)
            self._record_template(prefix, useradd_template)
        useradd_response = SendRequestContext().send_request(system, SendMdmUserAdd(useradd_template,
                                                                                     useradd_live_data))
        JsonAsserterContext(useradd_response, SendMdmUserAdd.profile()).assert_no_errors()
        # username/license are read from the body sent, so a Precondition override of them is used for the SOAP login.
        password = next(v["tag_values"][0] for v in variables if v.get("tag_variables") == ["password"])
        return {"login": useradd_template["username"], "pwd": password,
                "license": useradd_template["licenses"][0]["licenseNumber"]}

    def unknown_preconditions(self):
        remaining = self.prerequisites
        for role in self._roles():
            _, remaining = extract_step_live_data(remaining, self.useradd[role][1])
        saved, self.prerequisites = self.prerequisites, remaining
        try:
            return super().unknown_preconditions()
        finally:
            self.prerequisites = saved

    def precondition_prefixes(self):
        return [self.useradd[role][1] for role in self._roles()] + super().precondition_prefixes()

    def _login_live_data(self, sender, receiver, prefix=""):
        """Live data that makes a SOAP step log in and send as `sender` (and address `receiver`)."""
        sender, receiver = self.mdm_users[sender], self.mdm_users.get(receiver)
        entries = []
        if os.environ.get(EnvVar.USE_SPECIFIC_LOGIN) != "true":
            # With a specific login the sender swaps the login, so the template password that goes with it is kept.
            entries += [f"Body.UploadTransaction.login={sender['login']}",
                        f"Body.UploadTransaction.pwd={sender['pwd']}"]
        entries.append(f"Header.SenderID={sender['license']}")
        if receiver:
            entries.append(f"Header.ReceiverID={receiver['license']}")
        return ";".join(prefix + entry for entry in entries)


class MdmPersonRegister(MdmSoapRequest, PersonRegister):
    logins = ((RequestPrefix.person_register.value, MDM_PAYER, None),)


class MdmPriorRequest(MdmSoapRequest, PriorRequest):
    logins = ((RequestPrefix.person_register.value, MDM_PAYER, None),
             (RequestPrefix.prior_request.value, MDM_PROVIDER, MDM_PAYER))


class MdmPriorAuthorization(MdmSoapRequest, PriorAuthorization):
    logins = ((RequestPrefix.person_register.value, MDM_PAYER, None),
             (RequestPrefix.prior_request.value, MDM_PROVIDER, MDM_PAYER),
             (RequestPrefix.prior_authorization.value, MDM_PAYER, MDM_PROVIDER))


class MdmClaimSubmission(MdmSoapRequest, ClaimSubmission):
    logins = ((RequestPrefix.person_register.value, MDM_PAYER, None),
             (RequestPrefix.prior_request.value, MDM_PROVIDER, MDM_PAYER),
             (RequestPrefix.claim_submission.value, MDM_PROVIDER, MDM_PAYER))


class MdmRemittanceAdvice(MdmSoapRequest, RemittanceAdvice):
    logins = ((RequestPrefix.person_register.value, MDM_PAYER, None),
             (RequestPrefix.prior_request.value, MDM_PROVIDER, MDM_PAYER),
             (RequestPrefix.claim_submission.value, MDM_PROVIDER, MDM_PAYER),
             (RequestPrefix.remittance_advice.value, MDM_PAYER, MDM_PROVIDER))


def _coc_step(name, sender, defaults=None):
    return Step.of(name, sender, defaults)


def _coc_actions(*actions):
    return f"COCs[1].Actions={{json:{json.dumps(list(actions))}}}"


# The default Person Register template, unchanged; a test case shapes it with PersonRegister. Precondition entries.
COC_PERSON_REGISTER = Step(RequestsName.person_register.value, RequestPrefix.person_register.value,
                              SendPersonRegister)
REQUEST_COC = _coc_step("request_coc", SendRequestCoc)
COC_DETAILS_ENQUIRY = _coc_step("coc_details_enquiry", SendCocDetailsEnquiry)
COC_PAID = _coc_step("coc_paid", SendCocActions)

# The REST steps a COC request name can use, as the request under test or in brackets before it.
COC_STEPS = {step.request_name: step for step in (
    COC_DETAILS_ENQUIRY,
    _coc_step("coc_details_enquiry_by_emirates_id", SendCocDetailsEnquiry),
    _coc_step("coc_submitted", SendCocReconciliationStatus, "ApplicationStatus=SUBMITTED"),
    _coc_step("coc_returned_incomplete", SendCocReconciliationStatus, "ApplicationStatus=RETURNED_INCOMPLETE"),
    _coc_step("coc_resubmitted", SendCocReconciliationStatus, "ApplicationStatus=RESUBMITTED"),
    _coc_step("coc_approved", SendCocReconciliationStatus, "ApplicationStatus=APPROVED"),
    _coc_step("coc_rejected", SendCocReconciliationStatus, "ApplicationStatus=REJECTED"),
    _coc_step("coc_withdrawn", SendCocReconciliationStatus, "ApplicationStatus=WITHDRAWN"),
    COC_PAID,
    _coc_step("coc_block", SendCocActions, _coc_actions("BLOCK")),
    _coc_step("coc_freeze", SendCocActions, _coc_actions("FREEZE")),
    _coc_step("coc_freeze_block", SendCocActions, _coc_actions("FREEZE", "BLOCK")),
    _coc_step("coc_unfreeze", SendCocActions, _coc_actions("UNFREEZE")),
    _coc_step("coc_unblock", SendCocActions, _coc_actions("UNBLOCK")),
    _coc_step("coc_unfreeze_unblock", SendCocActions, _coc_actions("UNFREEZE", "UNBLOCK")),
    _coc_step("coc_penalty_adjustment", SendCocPenaltyAdjustment),
)}
_COC_NAME = re.compile(r'^\s*(.+?)\s*(?:\((.*)\))?\s*$', re.DOTALL)


def coc_request(under_test_request, prerequisites):
    """The COC mapper for a request name such as 'coc rejected (submitted > returned incomplete > resubmitted)', or
    None when the name is not a COC transaction. The steps in brackets run in order before the request under test;
    their 'coc ' can be left out. 'db <query>' runs a query of sql_templates/ (full scenario only)."""
    match = _COC_NAME.match(under_test_request or "")
    if not match:
        return None
    request_name, steps_text = _coc_name(match.group(1)), match.group(2)
    if request_name == REQUEST_COC.request_name:
        if steps_text is not None:
            raise Exception(f"'{under_test_request}': request coc runs after Person Register only and takes no steps.")
        return CocRequest(prerequisites, REQUEST_COC)
    if request_name not in COC_STEPS:
        return None
    steps = []
    for part in (steps_text or "").split(">"):
        if not part.strip():
            if steps_text is not None and steps_text.strip():
                raise Exception(f"Empty step in '{under_test_request}'. Separate the steps with '>'.")
            continue
        name = _coc_name(part)
        may_fail = name.endswith("!")
        name = name.rstrip("!").strip()
        if name.startswith("db "):
            step = db_step(name[len("db "):])
        else:
            step = COC_STEPS.get(name) or COC_STEPS.get(f"coc {name}")
        if step is None:
            known = ", ".join(n[len("coc "):] for n in COC_STEPS)
            raise Exception(f"Unknown COC step '{part.strip()}' in '{under_test_request}'. Known steps: {known}, "
                            f"or db <query> for a query of sql_templates/")
        steps.append(replace(step, may_fail=True) if may_fail else step)
    return CocRequest(prerequisites, COC_STEPS[request_name], tuple(steps))


def _coc_name(text):
    return " ".join(text.replace("_", " ").lower().split())


def _coc_variable(name, value):
    """A variable record that later templates read as {{VAR.<name>}}, like one a template declared."""
    return {"tag_name": name, "tag_location": None, "tag_functions": [], "tag_values": [value],
            "tag_variables": [name]}


def _last_response(response):
    return response[-1] if isinstance(response, list) else response


def _is(step, known):
    """Same COC step, also for a copy made by 'step!' (may fail)."""
    return step.request_name == known.request_name


class CocRequest(ChainMapper):
    """COC Reconciliation (Accela via Kong). Full scenario: Person Register (lapsed policy) -> Request COC -> the
    bracketed steps -> the request under test. Every step must succeed and takes Precondition entries with its own
    prefix (PersonRegister., RequestCoc., CocSubmitted., CocResubmitted[2]., ...). A bracketed step written with '!'
    (e.g. 'submitted!') may fail: it is sent, and the chain goes on whatever its result. The first paid step gets a
    details enquiry right before it (prefix CocDetailsEnquiry), and every paid step pays the last enquiry's
    PayablePenalty (an enquiry on a paid COC answers -103, so a second paid step gets none). A bracketed
    'db <query>' runs a query of sql_templates/ at that point (see DbStep); single API does not run it.

    Variables for the templates: emirates_id (Person Register), coc_ref (Request COC response), app_ref (one Accela
    application for the whole chain), case_ref (manual actions) and payable_penalty (details enquiry). Single API
    sends only the request under test; give it the COC reference as test data. Rest.Variant / Rest.RawBody: see
    ChainMapper."""

    def __init__(self, prerequisites, request: Step, steps=()):
        super().__init__(prerequisites)
        self.request = request
        self.bracketed = steps
        self.payable_penalty = None

    def chain(self):
        """The steps sent before the request under test. Every paid step, in brackets or under test, follows a
        details enquiry, so it pays the current PayablePenalty."""
        if self.request is REQUEST_COC:
            return (COC_PERSON_REGISTER,)
        chain = [COC_PERSON_REGISTER, REQUEST_COC]
        paid = False
        for step in self.bracketed + (self.request,):
            if _is(step, COC_PAID) and not paid and not _is(chain[-1], COC_DETAILS_ENQUIRY):
                chain.append(COC_DETAILS_ENQUIRY)
            paid = paid or _is(step, COC_PAID)
            chain.append(step)
        return tuple(chain[:-1])

    def initial_variables(self):
        year = datetime.now().year
        return [_coc_variable("app_ref", generate_numbers_id(f"HSREC-{year}", "6")),
                _coc_variable("case_ref", generate_numbers_id("DOHCASE", "6"))]

    def live_data_for(self, step: Step, live_data):
        defaults = step.defaults
        if _is(step, COC_PAID) and self.payable_penalty is not None:
            defaults = _join_live_data(defaults,
                                       f"COCs[1].Payment.PaidAmount={{json:{json.dumps(self.payable_penalty)}}}")
        return _join_live_data(defaults, live_data)

    def after_step(self, step: Step, response, variables):
        if step is REQUEST_COC:
            variables.append(_coc_variable("coc_ref", self._coc_reference(response)))
        elif _is(step, COC_DETAILS_ENQUIRY):
            penalty = self._payable_penalty(response)
            if penalty is not None:
                self.payable_penalty = penalty
                variables.append(_coc_variable("payable_penalty", penalty))
        return variables

    @staticmethod
    def _coc_reference(response):
        content = _last_response(response).get('content') or ""
        match = re.search(r'<(?:[\w.-]+:)?ReferenceNumber>\s*([^<\s]+)\s*</(?:[\w.-]+:)?ReferenceNumber>', content)
        if not match:
            raise AssertionError(f"Request COC response has no ReferenceNumber:\n{content[:1000]}")
        return match.group(1)

    @staticmethod
    def _payable_penalty(response):
        try:
            results = json.loads(_last_response(response).get('content') or "")["COCResults"]
            return results[0]["PayablePenalty"]
        except (ValueError, KeyError, IndexError, TypeError):
            return None


class DefaultAbstractRequest(AbstractRequestMapper):

    def __init__(self, prerequisites, request_name):
        super().__init__(prerequisites)
        self.request_name = request_name

    def do_request(self, system: Systems, live_data=None):
        raise Exception(f"Unexpected type of request {self.request_name}")
