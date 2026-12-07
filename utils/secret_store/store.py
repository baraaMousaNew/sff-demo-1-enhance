"""Saved secrets: name -> value, in a per-user file outside the repo (default %APPDATA%\\sff-demo\\secrets.json).

File format: {"version": 1, "protection": "dpapi" | "plain", "secrets": {"NAME": "<protected value>"}}
"""
import json
import os
import tempfile
from pathlib import Path
from typing import Dict, Mapping, Optional

from utils.secret_store.protectors import PROTECTORS, SecretProtector, default_protector

SECRETS_FILE_ENV = "SFF_SECRETS_FILE"
FILE_VERSION = 1


class SecretStoreError(Exception):
    pass


def default_secrets_path() -> Path:
    override = os.environ.get(SECRETS_FILE_ENV)
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "sff-demo" / "secrets.json"


class SecretStore:
    def __init__(self, path: Optional[Path] = None, protector: Optional[SecretProtector] = None):
        self.path = Path(path) if path else default_secrets_path()
        self.protector = protector or default_protector()

    def load(self) -> Dict[str, str]:
        """All saved secrets, decrypted. A missing file is an empty store."""
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            protector = PROTECTORS[data.get("protection", "plain")]()
            return {name: protector.unprotect(value) for name, value in (data.get("secrets") or {}).items()}
        except Exception as e:
            raise SecretStoreError(f"Can't read the secrets file {self.path}: {e}") from None

    def get(self, name: str) -> Optional[str]:
        return self.load().get(name) or None

    def save(self, secrets: Mapping[str, str]) -> None:
        """Replace the whole store. Blank names or values are dropped."""
        clean = {name.strip(): value for name, value in secrets.items() if name and name.strip() and value}
        data = {"version": FILE_VERSION, "protection": self.protector.name,
                "secrets": {name: self.protector.protect(value) for name, value in sorted(clean.items())}}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".secrets-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
