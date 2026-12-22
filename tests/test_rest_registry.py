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


# --- variants -------------------------------------------------------------------------------------------------------
def _with_variants(variants, auth=None):
    return service_config(auth=auth or {"type": "oauth2_client_credentials", "client_id_env": "ID",
                                        "client_secret_env": "SECRET", "scope": "a b",
                                        "token_urls": {"new_system": {"default": "https://t"}}},
                          variants=variants)


def test_variant_merges_auth_and_headers(tmp_path):
    service = make_registry(tmp_path, _with_variants({
        "Read_Only": {"auth": {"scope": "a"}, "headers": {"X-Extra": "1"}}})).get_service("demo")
    variant = service.variant("read only".replace(" ", "_").upper())
    assert variant.variant_name == "read_only"
    assert variant.auth.type == "oauth2_client_credentials"
    assert dict(variant.auth.settings)["scope"] == "a" and dict(variant.auth.settings)["client_id_env"] == "ID"
    assert variant.default_headers == {"Content-Type": "application/json", "X-Extra": "1"}
    assert variant.base_urls == service.base_urls and variant.response_profiles == service.response_profiles
    assert dict(service.auth.settings)["scope"] == "a b"         # the service itself is unchanged


def test_variant_null_removes_a_setting_and_another_type_replaces(tmp_path):
    service = make_registry(tmp_path, _with_variants({
        "wrong": {"auth": {"client_secret_env": None, "client_secret": "x"}, "token_errors_as_response": True},
        "none": {"auth": {"type": "none"}}})).get_service("demo")
    wrong = service.variant("wrong")
    assert "client_secret_env" not in wrong.auth.settings and wrong.auth.settings["client_secret"] == "x"
    assert wrong.token_errors_as_response and not service.token_errors_as_response
    assert service.variant("none").auth.type == "none" and dict(service.variant("none").auth.settings) == {
        "type": "none"}


def test_unknown_variant_lists_the_known_ones(tmp_path):
    service = make_registry(tmp_path, _with_variants({"read_only": {"auth": {"scope": "a"}}})).get_service("demo")
    with pytest.raises(RestRegistryError, match="no variant 'ghost'. Known variants: read_only"):
        service.variant("ghost")


def test_variant_with_unknown_key(tmp_path):
    with pytest.raises(RestRegistryError, match="unknown key"):
        make_registry(tmp_path, _with_variants({"bad": {"scopes": "a"}}))


def test_shipped_coc_variants():
    reset_rest_registry()
    try:
        coc = rest_registry().get_service("coc")
        assert {"read_only", "write_only", "no_token", "malformed_token", "invalid_signature", "expired_token",
                "form_credentials", "correlation_id", "sff_headers", "wrong_secret", "unknown_client"} <= set(
            coc.variants)
        assert coc.variant("read_only").auth.settings["scope"] == "coc.reconciliation.read"
        assert coc.variant("write_only").auth.settings["scope"] == "coc.reconciliation.write"
    finally:
        reset_rest_registry()
