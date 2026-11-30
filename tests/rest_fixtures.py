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
        "transactions": {
            "demo create": {"method": "POST", "path": "/users", "template": "create.json", "prefix": "DemoCreate",
                            "response_profile": "items",
                            "captures": {"created_id": "results[1].id"}},
            "demo update": {"method": "PUT", "path": "/users/{{VAR.created_id}}", "template": "update.json",
                            "prefix": "DemoUpdate", "response_profile": "items", "chain": ["demo create"]},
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
UPDATE_TEMPLATE = {"username": "{{VAR.username}}", "note": "for {{VAR.created_id}}"}


def write_registry(directory, config=None, templates=None, file_name="demo.json"):
    os.makedirs(directory, exist_ok=True)
    templates = {"create.json": CREATE_TEMPLATE, "update.json": UPDATE_TEMPLATE} if templates is None else templates
    for name, content in templates.items():
        with open(os.path.join(directory, name), "w", encoding="utf-8") as handle:
            json.dump(content, handle)
    rest_dir = os.path.join(directory, "rest")
    os.makedirs(rest_dir, exist_ok=True)
    with open(os.path.join(rest_dir, file_name), "w", encoding="utf-8") as handle:
        json.dump(config if config is not None else service_config(), handle)
    return rest_dir


def make_registry(directory, config=None, templates=None, reserved=("person register",),
                  external=("person register",)):
    rest_dir = write_registry(str(directory), config, templates)
    return load_registry(rest_dir, base_dir=str(directory), reserved_names=reserved, external_steps=external)


def response(status=200, body=None, text=None):
    return {"status_code": status, "content": text if text is not None else json.dumps(body), "success": status < 300}
