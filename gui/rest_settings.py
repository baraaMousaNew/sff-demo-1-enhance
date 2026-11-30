"""REST settings on the Batch tab, generated from the REST registry (resources/rest/*.json).

- One masked secret entry per service whose auth names a `client_secret_env`. A new service appears automatically.
- The REST custom base URL, used when the 2.0 environment is "Custom".

Values only go into this process's environment at run start (the pytest subprocess inherits them); they are never
written to disk.
"""
import os
from dataclasses import dataclass
from typing import Callable, List, Mapping, MutableMapping, Optional

from utils.env_vars import EnvVar


@dataclass(frozen=True)
class SecretField:
    service: str
    env_name: str


def secret_fields(registry=None) -> List[SecretField]:
    """Services whose auth needs a secret, in registry order."""
    if registry is None:
        from utils.rest.registry import rest_registry
        registry = rest_registry()
    fields = []
    for service in registry.services():
        env_name = (service.auth.settings or {}).get("client_secret_env")
        if env_name:
            fields.append(SecretField(service.name, env_name))
    return fields


def apply_rest_settings(secrets: Mapping[str, str], custom_base_url: str,
                        environ: Optional[MutableMapping[str, str]] = None) -> None:
    """Put the GUI values in the environment. A blank secret keeps any value already set outside the GUI."""
    environ = os.environ if environ is None else environ
    for env_name, value in secrets.items():
        value = (value or "").strip()
        if value:
            environ[env_name] = value
    url = (custom_base_url or "").strip()
    if url:
        environ[EnvVar.REST_CUSTOM_BASE_URL] = url
    else:
        environ.pop(EnvVar.REST_CUSTOM_BASE_URL, None)


class RestSettingsPanel:
    """Rows added to an existing card. make_row(label) must return a frame to pack one row's widgets into."""

    def __init__(self, make_row: Callable[[str], object]):
        import customtkinter as ctk
        import tkinter as tk
        from .theme import COLORS, FONTS, muted

        self.custom_url = tk.StringVar(value="")
        self.custom_url_entry = ctk.CTkEntry(make_row("REST custom URL"), textvariable=self.custom_url, width=340,
                                             font=FONTS["main"],
                                             placeholder_text="REST base URL, e.g. https://host/api/mdm")
        self.custom_url_entry.pack(side="left")

        self._secret_entries = {}
        try:
            fields = secret_fields()
            error = None
        except Exception as e:      # a broken registry file must not stop the GUI from opening
            fields, error = [], str(e)
        for field in fields:
            row = make_row(f"{field.service.upper()} secret")
            entry = ctk.CTkEntry(row, show="•", width=340, font=FONTS["main"])
            entry.pack(side="left")
            muted(row, f"OAuth client secret. Leave blank to use {field.env_name} from the environment."
                  ).pack(side="left", padx=(10, 0))
            self._secret_entries[field.env_name] = entry
        if error:
            muted(make_row("REST services"), f"Not loaded: {error}", text_color=COLORS["danger"],
                  wraplength=700).pack(side="left")

    def set_custom_url_enabled(self, enabled: bool) -> None:
        self.custom_url_entry.configure(state="normal" if enabled else "disabled")

    def apply_to_environment(self) -> None:
        apply_rest_settings({name: entry.get() for name, entry in self._secret_entries.items()},
                            self.custom_url.get())
