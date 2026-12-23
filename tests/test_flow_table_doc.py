"""docs/request_mapper_transaction_flows.md: its transaction table is generated from the mappers and must match them."""
from tools.flow_table import main


def test_flow_table_matches_the_mappers(capsys):
    assert main(["--check"]) == 0, capsys.readouterr().out
