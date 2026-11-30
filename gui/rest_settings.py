"""REST settings on the Batch tab: the REST custom base URL, used when the 2.0 environment is "Custom".

Secrets are not entered here: they live in the Secrets tab (gui/secrets_tab.py) and are looked up by the test
process itself, so every tab and run mode sees them.
"""
import os
from typing import Callable, MutableMapping, Optional

from utils.env_vars import EnvVar


def apply_rest_settings(custom_base_url: str, environ: Optional[MutableMapping[str, str]] = None) -> None:
    """Put the custom URL in the environment at run start, or clear a previous one."""
    environ = os.environ if environ is None else environ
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
        from .theme import FONTS

        self.custom_url = tk.StringVar(value="")
        self.custom_url_entry = ctk.CTkEntry(make_row("REST custom URL"), textvariable=self.custom_url, width=340,
                                             font=FONTS["main"],
                                             placeholder_text="REST base URL, e.g. https://host/api/mdm")
        self.custom_url_entry.pack(side="left")

    def set_custom_url_enabled(self, enabled: bool) -> None:
        self.custom_url_entry.configure(state="normal" if enabled else "disabled")

    def apply_to_environment(self) -> None:
        apply_rest_settings(self.custom_url.get())
