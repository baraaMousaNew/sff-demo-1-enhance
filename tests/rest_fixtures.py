"""Helpers shared by the REST/flow unit tests."""
import json
import os

from utils.rest.registry import load_registry


def service_config(**overrides):
    config = {
        "service": "demo",
        "base_urls": {"new_system": {"default": "https://new.example/api", "uat": "https://uat.example/api"}},
        "auth": {"type": "none"},
        "default_headers": {"Content-Type": "application/json"},
        "response_profiles": {
            "items": {"outcomes": "results", "success_field": "status", "success_values": ["SUCCESS"],
                      "code_field": "reasonCode", "message_field": "message", "context_fields": ["username"]},
            "bulk": {"root_success_field": "status", "root_success_values": ["0"], "outcomes": "errors",
                     "outcomes_are_failures": True, "message_field": "message"},
        },
    }
    config.update(overrides)
    return config


CREATE_TEMPLATE = {
    "requestId": "{{VAR(request_id).CUSTOM.generate_numbers_id(REQ-, 6)}}",
    "username": "{{VAR(username).CUSTOM.generate_numbers_id(HCP.T., 5)}}",
    "isLocked": False,
    "licenses": [{"licenseNumber": "{{CUSTOM.generate_numbers_id(L-, 4)}}", "facilityNameEn": "Clinic"}],
}


def write_registry(directory, config=None, file_name="demo.json"):
    rest_dir = os.path.join(directory, "rest")
    os.makedirs(rest_dir, exist_ok=True)
    with open(os.path.join(rest_dir, file_name), "w", encoding="utf-8") as handle:
        json.dump(config if config is not None else service_config(), handle)
    return rest_dir


def make_registry(directory, config=None):
    return load_registry(write_registry(str(directory), config))


def response(status=200, body=None, text=None):
    return {"status_code": status, "content": text if text is not None else json.dumps(body), "success": status < 300}
