"""Write resources/help/request_flows.json, the data of the Help tab's "Request Flows" page, from the mappers themselves.

    python tools/flow_catalog.py           # rewrite the file
    python tools/flow_catalog.py --check   # exit 1 if the file is out of date (tests/test_flow_catalog.py)

The GUI reads the JSON instead of importing the mappers, which takes seconds. Families, notes and the Assertion-tab
"copied from" lines are written here by hand; everything else (steps, prefixes, single API, protocol) comes from the
code, so a new or changed transaction only needs this script run again.
"""
import argparse
import contextlib
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

with contextlib.redirect_stdout(io.StringIO()):      # the resource cache prints while it loads
    from utils.request_mapper.request_mapper import (ChainMapper, MdmSoapRequest, COC_STEPS, coc_request, _is_rest)
    from utils.request_mapper.request_mapper_context import REQUEST_MAPPERS, ASSERTION_MAPPERS, do_requests
    from utils.request_sender.send_mdm_request import SendMdmUserAdd

CATALOG = os.path.join(ROOT, "resources", "help", "request_flows.json")

# Shown in this order. The MDM families are tested first, then the rest in order: the first match wins.
FAMILIES = (
    ("Person Register", lambda n: n.startswith("person register")),
    ("Prior Request", lambda n: n.startswith("prior request")),
    ("Prior Authorization", lambda n: n.startswith("prior authorization")),
    ("Claim Submission", lambda n: n.startswith(("claim submission", "claim resubmission"))),
    ("Claim Checker", lambda n: "claim checker" in n),
    ("Remittance Advice", lambda n: "remittance advice" in n or n.startswith(("second remittance", "third"))),
    ("Cost Submission", lambda n: n.startswith("cost")),
    ("Pay For Quality", lambda n: n == "pay for quality"),
    ("COC Reconciliation", lambda n: "coc" in n),
    ("MDM (REST)", lambda n: n.startswith("mdm ") and n[4:] not in _MDM_SOAP),
    ("MDM users as SOAP senders", lambda n: n.startswith("mdm ") and n[4:] in _MDM_SOAP),
    ("Assertion tab only", lambda n: n in ASSERTION_MAPPERS),
)
_MDM_SOAP = {"person register", "prior request", "prior authorization", "claim submission", "remittance advice"}

CLAIM_WITH_DATA = "claim submission (<test data>)"
COC_BUILDER = "coc <status> (<step> > <step> > ...)"
COC_EXAMPLE = "coc rejected (submitted > returned incomplete)"

NOTES = {
    CLAIM_WITH_DATA: "The text in brackets is applied as the claim's test data first, then the row's own Test Data "
                     "(the row wins where both set a field). Mostly used as the last line of an Assertion-tab "
                     "Precondition.",
    "claim checker": "The Activity's PriorAuthorizationID is built from the IDPayer the Prior Authorization step "
                     "generated. Single API generates its own.",
    "claim checker no prior authorization": "Uses its own template with an empty PriorAuthorizationID: the flow never "
                                            "generates an IDPayer.",
    "claim checker no remittance": "Generates its own IDPayer, since no Remittance Advice step produces one.",
    "claim checker self pay": "Person Register is sent with the provider's login and there is no Prior Request.",
    "claim submission self pay": "Person Register is sent with the provider's login and there is no Prior Request. "
                                 "No self-pay isolated template exists, so Single API sends the plain claim "
                                 "submission isolated.",
    "person corrected claim checker": "Registers the person twice; the second registration corrects the same person. "
                                      "Address it with PersonRegister[2].",
    "prior request multiple xmls": "Zips the request twice into one upload. Test Data the template doesn't use goes to "
                                   "the upload envelope, e.g. Body.UploadTransaction.fileName=...",
    "request coc": "Creates the COC that every other COC flow works on.",
    "coc paid": "This is the default flow, with nothing in brackets. A coc details enquiry is added right before "
                "the first paid step, and its PayablePenalty is sent as COCs[1].Payment.PaidAmount.\n\n"
                "Steps in brackets run after Request COC and before the details enquiry, in the order written: "
                "coc paid (submitted > approved) sends Person Register → Request COC → Submitted → Approved → "
                "Details enquiry → Paid. A db <query> runs where you write it, so coc paid (approved > db shift "
                "validity date) changes the date before the enquiry reads it.\n\n"
                "Exceptions: if the last bracketed step is already a details enquiry, no second one is added. If a "
                "paid step is in the brackets, the enquiry goes before that one, and the paid step under test gets "
                "none (an enquiry on a paid COC answers -103) and pays the same amount: coc paid (submitted > "
                "approved > paid) sends … → Approved → Details enquiry → Paid → Paid[2].\n\n"
                "To leave a step out, write Chain.Skip=<label> in Test Data, e.g. Chain.Skip=CocDetailsEnquiry: "
                "paid then sends the PaidAmount of the last enquiry that ran, or the template's.\n\n"
                "Single API sends only the paid request: give it the COC reference and PaidAmount in Test Data.",
    COC_BUILDER: "You build the chain in the name: the steps in brackets run in order after Request COC ('coc ' may be "
                 "left out). A coc details enquiry is inserted before the first paid step. Write a step with ! "
                 "(submitted!) to send it without stopping the chain if it fails. Chain.Skip=<label> in Test Data "
                 "leaves a step out (Chain.Skip=CocDetailsEnquiry[2]); the other steps keep their labels. "
                 "Single API sends only the request "
                 "under test and needs the COC reference in Test Data.",
}
MDM_SOAP_NOTE = ("Creates the payer and/or provider user over MDM first, then runs the SOAP flow logged in as them. "
                 "Single API creates no users.")
COC_DEFAULT_NOTE = ("This is the default flow, with nothing in brackets.\n\n"
                    "Steps in brackets run after Request COC and right before {name}, in the order written: "
                    "{name} ({example}) sends Person Register → Request COC → {example_steps} → "
                    "{short}. A db <query> runs where you write it. A paid step in the brackets gets a details "
                    "enquiry right before it. See the COC builder entry for the steps you can use.\n\n"
                    "Single API sends only this request and needs the COC reference in Test Data.")
ASSERTION_NOTE = ("Runs only from the Assertion tab. The last line of the Precondition column names the transaction "
                  "to run first; the lines above it are that transaction's own Precondition.")
ASSERTION_COPIES = {
    "search transactions": "file name, SenderID → callerLicense, ReceiverID → ePartner, login, pwd, transaction ID",
    "get new prior authorization transactions": "file name, SenderID, login / pwd for its ReceiverID",
    "get new transactions": "SenderID, login / pwd for its ReceiverID",
    "download transaction file": "transaction ID (from its response), login / pwd for its ReceiverID",
    "set transaction downloaded": "transaction ID (from its response), login / pwd for its ReceiverID",
    "get claim count reconciliation": "login / pwd from its request, its root tag as transactionName",
    "get person insurance history": "login / pwd, EmiratesIDNumber → EmiratesID, UnifiedNumber → UnifiedID",
}


def family(name):
    families = sorted(FAMILIES, key=lambda f: not f[0].startswith("MDM"))
    return next(label for label, test in families if test(name))


def _protocol(senders):
    rest = {_is_rest(sender) for sender in senders}
    return "SOAP + REST" if len(rest) == 2 else ("REST" if True in rest else "SOAP")


def chain_entry(name, mapper, kind="chain"):
    steps = list(mapper.chain())
    names = [step.request_name for step in steps]
    senders = [step.sender for step in steps] + [mapper.request.sender]
    if isinstance(mapper, MdmSoapRequest):
        names = [mapper.useradd[role][0] for role in mapper._roles()] + names
        senders.append(SendMdmUserAdd)
    prefixes = mapper.precondition_prefixes()
    single = None if mapper.full_scenario_only else (mapper.single_request or mapper.request.request_name)
    note = MDM_SOAP_NOTE if isinstance(mapper, MdmSoapRequest) else NOTES.get(name, "")
    return {"name": name, "family": family(name), "kind": kind, "protocol": _protocol(senders),
            "steps": [{"name": n, "prefix": p} for n, p in zip(names, prefixes)],
            "request": mapper.request.request_name, "single": single, "prefixes": prefixes, "note": note}


def catalog():
    flows = []
    for name in REQUEST_MAPPERS:
        mapper = do_requests(name, None)
        if isinstance(mapper, ChainMapper):
            flows.append(chain_entry(name, mapper))
        if name == "claim submission":
            flows.append(chain_entry(CLAIM_WITH_DATA, do_requests("claim submission (x=1)", None)))
    flows.append(chain_entry("request coc", coc_request("request coc", None)))
    for name in COC_STEPS:      # each COC transaction's default flow, with nothing in brackets
        entry = chain_entry(name, coc_request(name, None))
        example = "submitted > rejected" if name == "coc submitted" else "submitted > details enquiry"
        entry["note"] = entry["note"] or COC_DEFAULT_NOTE.format(
            name=name, short=name[len("coc "):].capitalize(), example=example,
            example_steps=" → ".join(part.strip().capitalize() for part in example.split(">")))
        flows.append(entry)
    builder = chain_entry(COC_BUILDER, coc_request(COC_EXAMPLE, None), kind="coc")
    builder.update(example=COC_EXAMPLE, prefixes=["PersonRegister", "RequestCoc", "Coc<Step>"])
    flows.append(builder)
    for name in ASSERTION_MAPPERS:
        flows.append({"name": name, "family": family(name), "kind": "assertion", "protocol": "SOAP",
                      "steps": [{"name": "the transaction on the last Precondition line", "prefix": None}],
                      "request": name, "single": name, "prefixes": [], "note": ASSERTION_NOTE,
                      "copies": ASSERTION_COPIES[name]})
    coc_steps = [{"name": n[len("coc "):], "prefix": step.prefix} for n, step in COC_STEPS.items()]
    return {"families": [label for label, _ in FAMILIES], "flows": flows, "coc_steps": coc_steps}


def render():
    return json.dumps(catalog(), indent=1, ensure_ascii=False) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="only report whether the file is up to date")
    args = parser.parse_args(argv)
    expected = render()
    if args.check:
        try:
            with open(CATALOG, encoding="utf-8") as f:
                current = f.read()
        except FileNotFoundError:
            current = None
        if current != expected:
            print(f"{CATALOG} is out of date: run python tools/flow_catalog.py")
            return 1
        return 0
    os.makedirs(os.path.dirname(CATALOG), exist_ok=True)
    with open(CATALOG, "w", encoding="utf-8", newline="\n") as f:
        f.write(expected)
    return 0


if __name__ == "__main__":
    sys.exit(main())
