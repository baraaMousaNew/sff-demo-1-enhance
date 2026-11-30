import json
import os

import pytest

from tests.rest_fixtures import make_registry, service_config, write_registry
from utils.rest.registry import RestRegistryError, load_registry


def test_loads_transactions_and_resolves_chain(tmp_path):
    registry = make_registry(tmp_path)
    assert registry.has("Demo Create") and registry.has(" demo update ")
    assert not registry.has("person register")
    update = registry.get_transaction("demo update")
    assert update.method == "PUT" and update.prefix == "DemoUpdate"
    assert update.response_profile.name == "items"
    assert os.path.isabs(update.template)
    assert registry.resolve_steps("demo update") == ["demo create", "demo update"]


def test_flow_with_soap_step_expands_rest_chains(tmp_path):
    config = service_config(flows={"demo person": {"steps": ["demo update", "person register"]}})
    registry = make_registry(tmp_path, config)
    assert registry.is_flow("Demo Person")
    assert registry.resolve_steps("demo person") == ["demo create", "demo update", "person register"]


def test_soap_step_in_chain(tmp_path):
    config = service_config()
    config["transactions"]["demo create"]["chain"] = ["person register"]
    registry = make_registry(tmp_path, config)
    assert registry.resolve_steps("demo update") == ["person register", "demo create", "demo update"]


def test_missing_directory_gives_empty_registry(tmp_path):
    registry = load_registry(str(tmp_path / "nothing"))
    assert registry.transaction_names() == [] and not registry.has("x")


def _mutate(edit):
    config = service_config()
    edit(config)
    return config


@pytest.mark.parametrize("edit,message", [
    (lambda c: c["transactions"].update({"person register": c["transactions"]["demo create"]}), "collides"),
    (lambda c: c["transactions"]["demo update"].update(chain=["ghost"]), "unknown chain step"),
    (lambda c: c["transactions"]["demo create"].update(chain=["demo update"]), "cycle"),
    (lambda c: c["transactions"]["demo create"].update(response_profile="nope"), "unknown response_profile"),
    (lambda c: c["transactions"]["demo create"].update(template="missing.json"), "template file not found"),
    (lambda c: c["transactions"]["demo create"].update(method="FETCH"), "unsupported method"),
    (lambda c: c["transactions"]["demo create"].pop("prefix"), "missing required field 'prefix'"),
    (lambda c: c.update(flows={"f": {"steps": []}}), "non-empty list"),
    (lambda c: c.update(flows={"f": {"steps": ["ghost"]}}), "unknown step"),
    (lambda c: c.update(flows={"demo create": {"steps": ["demo update"]}}), "more than once"),
    (lambda c: c.update(base_urls={}), "base_urls"),
    (lambda c: c["response_profiles"]["items"].pop("success_values"), "needs 'success_values'"),
])
def test_validation_errors(tmp_path, edit, message):
    with pytest.raises(RestRegistryError, match=message):
        make_registry(tmp_path, _mutate(edit))


def test_duplicate_names_across_files(tmp_path):
    rest_dir = write_registry(str(tmp_path))
    other = service_config(service="other")
    with open(os.path.join(rest_dir, "other.json"), "w", encoding="utf-8") as handle:
        json.dump(other, handle)
    with pytest.raises(RestRegistryError, match="more than once"):
        load_registry(rest_dir, base_dir=str(tmp_path))


def test_invalid_json_file(tmp_path):
    rest_dir = tmp_path / "rest"
    rest_dir.mkdir()
    (rest_dir / "bad.json").write_text("{ nope", encoding="utf-8")
    with pytest.raises(RestRegistryError, match="invalid JSON"):
        load_registry(str(rest_dir))
