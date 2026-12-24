import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import pytest


@pytest.fixture(autouse=True)
def _isolated_secret_store(tmp_path, monkeypatch):
    """Tests never read or write the developer's real saved secrets."""
    monkeypatch.setenv("SFF_SECRETS_FILE", str(tmp_path / "secrets.json"))
    # ...nor the project's global variables (resources/global_variables.json)
    monkeypatch.setenv("SFF_GLOBALS_FILE", str(tmp_path / "global_variables.json"))
