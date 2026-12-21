"""Secrets tab: save named secrets once per machine; every tab and run mode reads them at request time.

Generic: any name can be saved. The "Needed by REST services" list is generated from the REST registry, so a new
service's secrets show up there by themselves. Storage and lookup live in utils/secret_store.

Per environment: NAME@uat is used only when a run targets uat (the environment picked in the Batch/Assertion tab) and
wins over a plain NAME, which serves every environment.
"""
import os
import tkinter as tk
from typing import Dict, List, Tuple

import customtkinter as ctk

from utils.secret_store import SecretStore, SecretStoreError, candidate_names, scoped_name
from . import dialogs as messagebox
from .theme import COLORS, FONTS, button, card, card_title, muted, page_header

STATUS_SAVED, STATUS_ENV, STATUS_MISSING = "Saved", "From environment", "Missing"
# Where an environment's value comes from: its own NAME@env, or the plain NAME every environment shares.
ENV_OWN, ENV_SHARED, ENV_MISSING = "own", "shared", "missing"


def secret_status(name: str, saved_names, environ=None) -> str:
    environ = os.environ if environ is None else environ
    if (environ.get(name) or "").strip():
        return STATUS_ENV
    return STATUS_SAVED if name in saved_names else STATUS_MISSING


def environment_statuses(name: str, environments, saved_names, environ=None) -> List[Tuple[str, str]]:
    """[(env, ENV_OWN | ENV_SHARED | ENV_MISSING)]: which value a run against each environment would use."""
    result = []
    for env in environments:
        scoped, *rest = candidate_names(name, env)
        if secret_status(scoped, saved_names, environ) != STATUS_MISSING:
            result.append((env, ENV_OWN))
        elif rest and secret_status(name, saved_names, environ) != STATUS_MISSING:
            result.append((env, ENV_SHARED))
        else:
            result.append((env, ENV_MISSING))
    return result


def validate_rows(rows: List[tuple]) -> Dict[str, str]:
    """[(name, value)] -> {name: value}. Blank rows are skipped; raises ValueError on a bad or duplicate name."""
    result = {}
    for name, value in rows:
        name, value = (name or "").strip(), value or ""
        if not name and not value:
            continue
        if not name:
            raise ValueError("A secret has a value but no name.")
        if any(ch.isspace() for ch in name):
            raise ValueError(f"Secret name '{name}' contains spaces.")
        if name in result:
            raise ValueError(f"Secret '{name}' is listed twice.")
        if not value.strip():
            raise ValueError(f"Secret '{name}' has no value. Remove the row or enter a value.")
        result[name] = value.strip()
    return result


class _SecretRow:
    def __init__(self, parent, name, value, on_remove):
        self.frame = ctk.CTkFrame(parent, fg_color="transparent")
        self.frame.pack(fill="x", pady=3)
        self.name = ctk.CTkEntry(self.frame, width=300, font=FONTS["code"], placeholder_text="NAME")
        self.name.insert(0, name)
        self.name.pack(side="left", padx=(0, 8))
        self.value = ctk.CTkEntry(self.frame, width=380, font=FONTS["code"], show="•", placeholder_text="value")
        if value:
            self.value.insert(0, value)
        self.value.pack(side="left", padx=(0, 8))
        self.shown = False
        self.toggle = button(self.frame, "Show", self._toggle, "ghost", width=60)
        self.toggle.pack(side="left", padx=(0, 4))
        button(self.frame, "Remove", lambda: on_remove(self), "danger_outline", width=80).pack(side="left")

    def _toggle(self):
        self.shown = not self.shown
        self.value.configure(show="" if self.shown else "•")
        self.toggle.configure(text="Hide" if self.shown else "Show")

    def get(self):
        return self.name.get(), self.value.get()

    def destroy(self):
        self.frame.destroy()


class SecretsTab:
    def __init__(self, parent, store: SecretStore = None):
        self.store = store or SecretStore()
        self.rows: List[_SecretRow] = []
        self.frame = ctk.CTkFrame(parent, fg_color="transparent")
        self.frame.pack(fill="both", expand=True)
        self._build()
        self.reload()

    # --- layout ---------------------------------------------------------------------------------------------------
    def _build(self):
        page_header(self.frame, "Secrets",
                    "Save passwords, client secrets and API keys once. Tests look them up by name when they run, "
                    "from any tab or from the command line. An environment variable with the same name wins. "
                    "Add NAME@<env> (e.g. NAME@uat) for a value used only in that environment. "
                    "If a run fails with \"Secret 'X' is not set\", add a secret named X here.",
                    wraplength=900).pack(fill="x", padx=2, pady=(0, 14))

        needed = card(self.frame)
        needed.pack(fill="x", pady=(0, 14))
        card_title(needed, "Needed by REST services", "generated from resources/rest/*.json").pack(
            fill="x", padx=18, pady=(14, 2))
        muted(needed, "A plain NAME serves every environment. To use a different value in one environment, add "
                      "NAME@<env> (e.g. REST_COC_CLIENT_ID@uat): runs against that environment use it instead. "
                      "\"own\" = the environment has its own value, \"shared\" = it uses the plain NAME.",
              wraplength=860).pack(anchor="w", padx=18, pady=(0, 8))
        self.needed_body = ctk.CTkFrame(needed, fg_color="transparent")
        self.needed_body.pack(fill="x", padx=18, pady=(0, 14))

        saved = card(self.frame)
        saved.pack(fill="both", expand=True)
        card_title(saved, "Saved secrets", f"stored encrypted for your Windows user in {self.store.path}").pack(
            fill="x", padx=18, pady=(14, 8))
        self.rows_frame = ctk.CTkScrollableFrame(saved, fg_color="transparent", height=220)
        self.rows_frame.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        actions = ctk.CTkFrame(saved, fg_color="transparent")
        actions.pack(fill="x", padx=18, pady=(0, 14))
        button(actions, "Add secret", lambda: self.add_row(), "secondary").pack(side="left", padx=(0, 8))
        button(actions, "Save", self.save, "primary").pack(side="left", padx=(0, 8))
        button(actions, "Reload", self.reload, "ghost", width=70).pack(side="left", padx=(0, 12))
        self.status = tk.StringVar(value="")
        muted(actions, "", textvariable=self.status).pack(side="left")

    def _render_needed(self, saved_names):
        for child in self.needed_body.winfo_children():
            child.destroy()
        try:
            from utils.rest.auth.auth_provider_factory import required_secrets
            needed = required_secrets()
        except Exception as e:            # a broken registry file must not stop the tab from opening
            muted(self.needed_body, f"REST services not loaded: {e}", text_color=COLORS["danger"],
                  wraplength=860).pack(anchor="w")
            return
        if not needed:
            muted(self.needed_body, "No REST service needs a secret.").pack(anchor="w")
            return
        listed = {name.strip() for name, _ in (row.get() for row in self.rows)}
        colors = {STATUS_SAVED: COLORS["success"], STATUS_ENV: COLORS["info"], STATUS_MISSING: COLORS["danger"]}
        env_colors = {ENV_OWN: COLORS["success"], ENV_SHARED: COLORS["text_sub"], ENV_MISSING: COLORS["danger"]}
        for item in needed:
            row = ctk.CTkFrame(self.needed_body, fg_color="transparent")
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(row, text=item.name, font=FONTS["code"], width=300, anchor="w").pack(side="left")
            ctk.CTkLabel(row, text=item.service, font=FONTS["main"], width=120, anchor="w",
                         text_color=COLORS["text_sub"]).pack(side="left")
            status = secret_status(item.name, saved_names)
            ctk.CTkLabel(row, text=status, font=FONTS["small_bold"], width=140, anchor="w",
                         text_color=colors[status]).pack(side="left")
            if status == STATUS_MISSING and item.name not in listed:
                button(row, "Add", lambda n=item.name: self.add_row(n, focus_value=True), "secondary",
                       width=60).pack(side="left")
            if item.environments:
                self._render_environments(item, saved_names, listed, env_colors)

    def _render_environments(self, item, saved_names, listed, env_colors):
        """One line under a needed secret: each environment's source, and adding NAME@<env> for one of them."""
        row = ctk.CTkFrame(self.needed_body, fg_color="transparent")
        row.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(row, text="", width=24).pack(side="left")
        statuses = environment_statuses(item.name, item.environments, saved_names)
        for env, source in statuses:
            ctk.CTkLabel(row, text=f"{env}: {source}", font=FONTS["small_bold"], anchor="w",
                         text_color=env_colors[source]).pack(side="left", padx=(0, 12))
        addable = [env for env, source in statuses
                   if source != ENV_OWN and scoped_name(item.name, env) not in listed]
        if addable:
            choice = tk.StringVar(value=addable[0])
            ctk.CTkOptionMenu(row, variable=choice, values=addable, width=90, font=FONTS["main"]).pack(
                side="left", padx=(8, 6))
            button(row, "Add for env", lambda: self.add_row(scoped_name(item.name, choice.get()), focus_value=True),
                   "secondary", width=100).pack(side="left")

    # --- actions --------------------------------------------------------------------------------------------------
    def add_row(self, name="", value="", focus_value=False):
        row = _SecretRow(self.rows_frame, name, value, self._remove_row)
        self.rows.append(row)
        (row.value if focus_value or name else row.name).focus_set()
        return row

    def _remove_row(self, row):
        self.rows.remove(row)
        row.destroy()
        self.status.set("Removed from the list. Click Save to apply.")

    def reload(self):
        try:
            saved = self.store.load()
        except SecretStoreError as e:
            messagebox.showerror("Secrets", str(e))
            saved = {}
        for row in self.rows:
            row.destroy()
        self.rows = []
        for name, value in sorted(saved.items()):
            self.add_row(name, value)
        self._render_needed(set(saved))
        self.status.set(f"{len(saved)} saved secret(s)." if saved else "No saved secrets yet.")

    def save(self):
        try:
            secrets = validate_rows([row.get() for row in self.rows])
            self.store.save(secrets)
        except ValueError as e:
            messagebox.showwarning("Secrets", str(e))
            return
        except Exception as e:
            messagebox.showerror("Secrets", f"Could not save secrets: {e}")
            return
        self.reload()
        self.status.set(f"Saved {len(secrets)} secret(s). New runs use them right away.")
