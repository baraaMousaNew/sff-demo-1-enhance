"""Live smoke test for the MDM REST transactions against TEST (no Excel, no GUI).

Usage, from the repo root, once REST_MDM_CLIENT_SECRET is saved in the GUI's Secrets tab (or set in the terminal:
    PowerShell:  $env:REST_MDM_CLIENT_SECRET = '<secret>'   -- do not commit or paste it anywhere):
    .venv\\Scripts\\python tools\\mdm_smoke.py                       # mdm useradd, then mdm licenseadd
    .venv\\Scripts\\python tools\\mdm_smoke.py "mdm reset" "mdm userremove"

Each name runs in full-scenario mode (prerequisites first) on the 2.0 system and is asserted as a Pass row.
Only request bodies and responses are printed; the Authorization header never is.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.common_variables import tc_error_text, tc_objective, tc_rule_id  # noqa: E402
from utils.secret_store import get_secret  # noqa: E402
from utils.env_vars import EnvVar  # noqa: E402
from utils.request_mapper.request_mapper_context import do_requests  # noqa: E402
from utils.request_sender.system_enums import Systems  # noqa: E402


def _show(title, value):
    text = value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False)
    print(f"--- {title}\n{text}")


def run(name):
    print(f"\n===== {name}")
    request = do_requests(name, None)
    response, body, template_flow = request.do_request(system=Systems.NEW_SYSTEM)
    for label, step_body in template_flow:
        _show(f"request body: {label}", step_body)
    _show(f"HTTP {response.get('status_code')} response", response.get("content"))
    try:
        request.create_asserter(response).assert_error_doesnt_exist(
            {tc_rule_id: "", tc_error_text: "", tc_objective: "Pass"}, body)
        print("RESULT: PASS")
        return True
    except BaseException as e:      # pytest.fail raises a BaseException subclass
        print(f"RESULT: FAIL - {e}")
        return False


def main(names):
    os.environ.setdefault(EnvVar.SOAP_EXECUTION_SEQUENCE, "full_scenario")
    try:
        get_secret("REST_MDM_CLIENT_SECRET")
    except Exception as e:
        sys.exit(str(e))
    results = [run(name) for name in names or ["mdm useradd", "mdm licenseadd"]]
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
