"""resources/help/request_flows.json, the Help tab's Request Flows data, is generated from the mappers and must match."""
from tools import flow_catalog


def test_flow_catalog_matches_the_mappers(capsys):
    assert flow_catalog.main(["--check"]) == 0, capsys.readouterr().out


def test_every_transaction_has_a_family_and_notes_name_real_transactions():
    data = flow_catalog.catalog()
    names = {flow["name"] for flow in data["flows"]}
    assert set(flow_catalog.NOTES) <= names
    assert set(flow_catalog.ASSERTION_COPIES) == {f["name"] for f in data["flows"] if f["kind"] == "assertion"}
    assert {flow["family"] for flow in data["flows"]} <= set(data["families"])


def test_each_step_has_the_prefix_that_targets_it():
    for flow in flow_catalog.catalog()["flows"]:
        if flow["kind"] == "chain":
            assert [step["prefix"] for step in flow["steps"]] == flow["prefixes"], flow["name"]
