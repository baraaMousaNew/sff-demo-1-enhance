"""Variables tab: global variables every test case reads as {{GLOBAL.<name>}}, each with a value for every environment
and/or values of its own for some environments. Storage and lookup live in utils/global_variables.
"""
import tkinter as tk
from typing import List, Optional

import customtkinter as ctk

from utils.global_variables import (KNOWN_ENVIRONMENTS, GlobalVariable, GlobalVariableError, load_globals,
                                    normalize_env, save_globals, validate_variables)
from . import dialogs as messagebox
from .theme import COLORS, FONTS, button, card, card_title, muted, page_header

SOURCE_OWN, SOURCE_SHARED, SOURCE_MISSING = "own", "every environment", "no value"


def preview(value: str, overrides, env: str):
    """(text, source) a run against env would read from a row's values, before they are saved."""
    env = normalize_env(env)
    for override_env, override_value in overrides:
        if normalize_env(override_env) == env and (override_value or "").strip():
            return override_value.strip(), SOURCE_OWN
    if (value or "").strip():
        return value.strip(), SOURCE_SHARED
    return "", SOURCE_MISSING


class _EnvironmentLine:
    """One "this environment only" value under a variable."""

    def __init__(self, parent, env, value, on_remove, on_change):
        self.frame = ctk.CTkFrame(parent, fg_color="transparent")
        self.frame.pack(fill="x", pady=2)
        ctk.CTkLabel(self.frame, text="only in", width=232, anchor="e", font=FONTS["small"],
                     text_color=COLORS["text_sub"]).pack(side="left", padx=(0, 8))
        self.env = ctk.CTkComboBox(self.frame, values=list(KNOWN_ENVIRONMENTS), width=130, font=FONTS["code"],
                                   command=lambda _: on_change())
        self.env.set(env)
        self.env.pack(side="left", padx=(0, 8))
        self.env.bind("<KeyRelease>", lambda _: on_change())
        self.value = ctk.CTkEntry(self.frame, width=262, font=FONTS["code"], placeholder_text="value in this environment")
        if value:
            self.value.insert(0, value)
        self.value.pack(side="left", padx=(0, 8))
        self.value.bind("<KeyRelease>", lambda _: on_change())
        button(self.frame, "Remove", lambda: on_remove(self), "ghost", width=70).pack(side="left")

    def get(self):
        return self.env.get(), self.value.get()

    def destroy(self):
        self.frame.destroy()


class _VariableRow:
    def __init__(self, parent, name, variable: Optional[GlobalVariable], on_remove, preview_env):
        self.preview_env = preview_env
        self.frame = ctk.CTkFrame(parent, fg_color=COLORS["bg_card"], border_width=1, border_color=COLORS["line"],
                                  corner_radius=8)
        self.frame.pack(fill="x", pady=4, padx=2)
        top = ctk.CTkFrame(self.frame, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(8, 2))
        self.name = ctk.CTkEntry(top, width=232, font=FONTS["code"], placeholder_text="name")
        self.name.insert(0, name)
        self.name.pack(side="left", padx=(0, 8))
        self.value = ctk.CTkEntry(top, width=400, font=FONTS["code"], placeholder_text="value for every environment")
        if variable and variable.value is not None:
            self.value.insert(0, variable.value)
        self.value.pack(side="left", padx=(0, 8))
        for entry in (self.name, self.value):
            entry.bind("<KeyRelease>", lambda _: self.refresh())
        button(top, "+ Environment value", lambda: self.add_environment(focus=True), "secondary",
               width=150).pack(side="left", padx=(0, 6))
        button(top, "Copy", self._copy_reference, "ghost", width=60).pack(side="left", padx=(0, 6))
        button(top, "Remove", lambda: on_remove(self), "danger_outline", width=80).pack(side="left")

        self.envs_frame = ctk.CTkFrame(self.frame, fg_color="transparent")
        self.envs_frame.pack(fill="x", padx=10)
        self.environments: List[_EnvironmentLine] = []
        for env, value in sorted((variable.environments if variable else {}).items()):
            self.add_environment(env, value)

        self.info = tk.StringVar(value="")
        self.info_label = muted(self.frame, "", textvariable=self.info, font=FONTS["small"])
        self.info_label.pack(anchor="w", padx=12, pady=(2, 8))
        self.refresh()

    def add_environment(self, env="", value="", focus=False):
        if not env and focus:
            used = {normalize_env(e) for e, _ in (line.get() for line in self.environments)}
            env = next((e for e in KNOWN_ENVIRONMENTS if e not in used), "")
        line = _EnvironmentLine(self.envs_frame, env, value, self._remove_environment, self.refresh)
        self.environments.append(line)
        if focus:
            line.value.focus_set()
        self.refresh()
        return line

    def _remove_environment(self, line):
        self.environments.remove(line)
        line.destroy()
        self.refresh()

    def _copy_reference(self):
        name = self.name.get().strip()
        if name:
            self.frame.clipboard_clear()
            self.frame.clipboard_append(f"{{{{GLOBAL.{name}}}}}")
            self.info.set(f"Copied {{{{GLOBAL.{name}}}}}. Paste it in a template, Test Data, Objective or SQL param.")
            self.info_label.configure(text_color=COLORS["text_sub"])

    def refresh(self):
        """The line under the row: how to write it, and what a run against the preview environment reads."""
        if not hasattr(self, "info"):
            return
        name = self.name.get().strip() or "<name>"
        env = self.preview_env()
        value, source = preview(self.value.get(), [line.get() for line in self.environments], env)
        if source == SOURCE_MISSING:
            self.info.set(f"{{{{GLOBAL.{name}}}}}    {env}: no value. Runs against {env} fail with "
                          f"\"Global variable '{name}' has no value\".")
            self.info_label.configure(text_color=COLORS["danger"])
        else:
            self.info.set(f"{{{{GLOBAL.{name}}}}}    {env}: {value}    ({source})")
            self.info_label.configure(text_color=COLORS["success"] if source == SOURCE_OWN else COLORS["text_sub"])

    def get(self):
        return self.name.get(), self.value.get(), [line.get() for line in self.environments]

    def matches(self, text: str) -> bool:
        text = text.strip().lower()
        if not text:
            return True
        name, value, envs = self.get()
        return text in name.lower() or text in value.lower() or any(text in v.lower() for _, v in envs)

    def destroy(self):
        self.frame.destroy()


class VariablesTab:
    def __init__(self, parent, path=None):
        self.path = path
        self.rows: List[_VariableRow] = []
        self.frame = ctk.CTkFrame(parent, fg_color="transparent")
        self.frame.pack(fill="both", expand=True)
        self._build()
        self.reload()

    # --- layout ---------------------------------------------------------------------------------------------------
    def _build(self):
        page_header(self.frame, "Variables",
                    "Values many test cases share, kept in one place. Write {{GLOBAL.name}} in a template, a Test "
                    "Data or Objective cell, Variable_Definitions or an SQL file param, or as a function argument: "
                    "{{CUSTOM.fn(GLOBAL.name)}}. Change the value here and every case uses the new one on its next "
                    "run. A variable can have a value for every environment, values of its own for some "
                    "environments, or both: a run uses its environment's own value when there is one.",
                    wraplength=900).pack(fill="x", padx=2, pady=(0, 14))

        body = card(self.frame)
        body.pack(fill="both", expand=True)
        from utils.global_variables import default_globals_path
        card_title(body, "Global variables",
                   f"saved in {self.path or default_globals_path()}. Commit it so teammates and CI runs use the "
                   f"same values.").pack(fill="x", padx=18, pady=(14, 6))

        tools = ctk.CTkFrame(body, fg_color="transparent")
        tools.pack(fill="x", padx=18, pady=(0, 6))
        ctk.CTkLabel(tools, text="Search", font=FONTS["main"]).pack(side="left", padx=(0, 6))
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self._apply_filter())
        ctk.CTkEntry(tools, textvariable=self.search, width=220, font=FONTS["main"],
                     placeholder_text="name or value").pack(side="left", padx=(0, 18))
        ctk.CTkLabel(tools, text="Show the values a run against", font=FONTS["main"]).pack(side="left", padx=(0, 6))
        self.preview_env = tk.StringVar(value=KNOWN_ENVIRONMENTS[0])
        ctk.CTkOptionMenu(tools, variable=self.preview_env, values=list(KNOWN_ENVIRONMENTS), width=120,
                          font=FONTS["main"], command=lambda _: self._refresh_rows()).pack(side="left", padx=(0, 6))
        ctk.CTkLabel(tools, text="reads", font=FONTS["main"]).pack(side="left")

        muted(body, "Environment names: test, dev, uat, stage, custom = the 2.0 environment picked in the Batch or "
                    "Assertion tab (run_tests.py --new-env). The Manual and E2E tabs use the environment of the URL "
                    "picked from their list (pte and production for 1.0 URLs). A URL typed by hand has no "
                    "environment, so only values for every environment are used.",
              wraplength=880).pack(anchor="w", padx=18, pady=(0, 6))

        self.rows_frame = ctk.CTkScrollableFrame(body, fg_color="transparent", height=320)
        self.rows_frame.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.empty = muted(self.rows_frame, "No global variables yet. Click Add variable.")

        actions = ctk.CTkFrame(body, fg_color="transparent")
        actions.pack(fill="x", padx=18, pady=(0, 14))
        button(actions, "Add variable", lambda: self.add_row(focus=True), "secondary").pack(side="left", padx=(0, 8))
        button(actions, "Save", self.save, "primary").pack(side="left", padx=(0, 8))
        button(actions, "Reload", self.reload, "ghost", width=70).pack(side="left", padx=(0, 12))
        self.status = tk.StringVar(value="")
        muted(actions, "", textvariable=self.status).pack(side="left")

    # --- rows -----------------------------------------------------------------------------------------------------
    def add_row(self, name="", variable: Optional[GlobalVariable] = None, focus=False):
        self.empty.pack_forget()
        row = _VariableRow(self.rows_frame, name, variable, self._remove_row, self.preview_env.get)
        self.rows.append(row)
        if focus:
            row.name.focus_set()
            self.search.set("")
        return row

    def _remove_row(self, row):
        self.rows.remove(row)
        row.destroy()
        if not self.rows:
            self.empty.pack(anchor="w", padx=6, pady=6)
        self.status.set("Removed from the list. Click Save to apply.")

    def _refresh_rows(self):
        for row in self.rows:
            row.refresh()

    def _apply_filter(self):
        text = self.search.get()
        for row in self.rows:
            row.frame.pack_forget()
        for row in self.rows:
            if row.matches(text):
                row.frame.pack(fill="x", pady=4, padx=2)

    # --- actions --------------------------------------------------------------------------------------------------
    def reload(self):
        try:
            saved = load_globals(self.path)
        except GlobalVariableError as e:
            messagebox.showerror("Variables", str(e))
            saved = {}
        for row in self.rows:
            row.destroy()
        self.rows = []
        for name in sorted(saved, key=str.lower):
            self.add_row(name, saved[name])
        if not self.rows:
            self.empty.pack(anchor="w", padx=6, pady=6)
        self._apply_filter()
        self.status.set(f"{len(saved)} global variable(s)." if saved else "")

    def save(self):
        try:
            variables = validate_variables([row.get() for row in self.rows])
            save_globals(variables, self.path)
        except ValueError as e:
            messagebox.showwarning("Variables", str(e))
            return
        except Exception as e:
            messagebox.showerror("Variables", f"Could not save the variables: {e}")
            return
        self.reload()
        self.status.set(f"Saved {len(variables)} variable(s). New runs use them right away.")
