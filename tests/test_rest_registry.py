import json
import os

import pytest

from tests.rest_fixtures import make_registry, service_config, write_registry
from utils.rest.registry import RestRegistryError, load_registry, rest_registry, reset_rest_registry


def test_loads_service_settings(tmp_path):
    service = make_registry(tmp_path).get_service(" Demo ")
    assert service.name == "demo"
    assert service.base_urls["new_system"]["uat"] == "https://uat.example/api"
    assert set(service.response_profiles) == {"items", "bulk"}
    assert service.default_headers == {"Content-Type": "application/json"}


def test_unknown_service(tmp_path):
    with pytest.raises(RestRegistryError, match="Unknown REST service 'ghost'"):
        make_registry(tmp_path).get_service("ghost")


def test_shipped_mdm_service():
    reset_rest_registry()
    try:
        assert set(rest_registry().get_service("mdm").response_profiles) == {"mdm_credentials", "mdm_bulk"}
    finally:
        reset_rest_registry()


def test_missing_directory_gives_empty_registry(tmp_path):
    assert load_registry(str(tmp_path / "nothing")).services() == []


def _mutate(edit):
    config = service_config()
    edit(config)
    return config


@pytest.mark.parametrize("edit,message", [
    (lambda c: c.update(base_urls={}), "base_urls"),
    (lambda c: c.pop("service"), "missing required field 'service'"),
    (lambda c: c["response_profiles"]["items"].pop("success_values"), "needs 'success_values'"),
])
def test_validation_errors(tmp_path, edit, message):
    with pytest.raises(RestRegistryError, match=message):
        make_registry(tmp_path, _mutate(edit))


def test_duplicate_service_across_files(tmp_path):
    rest_dir = write_registry(str(tmp_path))
    with open(os.path.join(rest_dir, "other.json"), "w", encoding="utf-8") as handle:
        json.dump(service_config(), handle)
    with pytest.raises(RestRegistryError, match="already defined"):
        load_registry(rest_dir)


def test_invalid_json_file(tmp_path):
    rest_dir = tmp_path / "rest"
    rest_dir.mkdir()
    (rest_dir / "bad.json").write_text("{ nope", encoding="utf-8")
    with pytest.raises(RestRegistryError, match="invalid JSON"):
        load_registry(str(rest_dir))
