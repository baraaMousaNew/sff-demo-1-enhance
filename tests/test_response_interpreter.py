from tests.rest_fixtures import response, service_config
from utils.rest.registry import _parse_profile
from utils.rest.response.response_interpreter import create_interpreter


def profile(name):
    return _parse_profile(name, service_config()["response_profiles"][name], "test")


def test_item_results_success_and_failure():
    body = {"results": [
        {"status": "SUCCESS", "username": "a"},
        {"status": "FAILED", "reasonCode": "LAST_SENDER", "message": "last one", "username": "b"},
    ]}
    normalized = create_interpreter(profile("items")).interpret(response(200, body))
    assert normalized.http_ok and not normalized.is_ok
    assert [o.success for o in normalized.outcomes] == [True, False]
    failure = normalized.failures[0]
    assert (failure.code, failure.message, failure.context) == ("LAST_SENDER", "last one", {"username": "b"})
    assert "LAST_SENDER: last one" in normalized.describe()


def test_all_success():
    normalized = create_interpreter(profile("items")).interpret(response(200, {"results": [{"status": "SUCCESS"}]}))
    assert normalized.is_ok


def test_bulk_root_status_and_failure_list():
    ok = create_interpreter(profile("bulk")).interpret(response(200, {"status": "0", "errors": []}))
    assert ok.is_ok and ok.root_success is True
    partial = create_interpreter(profile("bulk")).interpret(
        response(200, {"status": "1", "errors": [{"index": 0, "message": "passwordHash is required"}]}))
    assert partial.root_success is False and partial.failures[0].message == "passwordHash is required"


def test_http_error_and_non_json():
    normalized = create_interpreter(profile("items")).interpret(response(500, text="<html>oops</html>"))
    assert not normalized.is_ok and not normalized.is_json and normalized.outcomes == []
