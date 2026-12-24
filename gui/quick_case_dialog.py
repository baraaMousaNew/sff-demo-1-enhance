"""Batch tab: "Test a case" — type one test case and run it, no workbook needed.

The window stays open after Run, keeping what was typed, so a case can be changed and run again until it behaves.
Its run settings are bound to the Batch tab's own variables, so both always show the same target.
"""
import tkinter as tk

import customtkinter as ctk

from utils.common_variables import (tc_additional_reference, tc_description, tc_element, tc_error_text,
                                    tc_field_value, tc_id, tc_name, tc_object, tc_objective, tc_occurrences,
                                    tc_precondition, tc_request_name, tc_rule_id, tc_scenario_type, tc_skip_env1,
                                    tc_test_data)
from utils.execution_mode import ExecutionMode
from utils.quick_case import OBJECTIVE_PRESETS, SHEET, build_row, flow_hint, search_types, transaction_types, \
    write_workbook
from . import dialogs as messagebox
from .request_flows_view import load_catalog
from .window_utils import allow_min_max
from .theme import COLORS, FONTS, Segmented, btn_style, button, card, card_title, muted, page_header, section_label, \
    style_text_widget

# Single-line optional fields under "More fields", in display order
_MORE_FIELDS = (
    (tc_id, "TC ID", "Blank: QC-<time>"),
    (tc_name, "Name", "Blank: Quick case - <transaction>"),
    (tc_scenario_type, "Scenario Type", ""),
    (tc_object, "Object", ""),
    (tc_element, "Element", ""),
    (tc_occurrences, "Occurrences", ""),
    (tc_field_value, "Field Value", ""),
    (tc_additional_reference, "Additional Ref.", ""),
    (tc_skip_env1, "Skip Env 1", "Yes to send to system 2 only"),
    (tc_description, "Description", ""),
)
_TEXT_FIELDS = (tc_precondition, tc_test_data, tc_objective)


class QuickCaseDialog:
    """One per Batch tab: open() raises the existing window instead of opening a second one."""

    def __init__(self, tab):
        self.tab = tab
        self.window = None
        self.saved = {}          # column -> text, kept between openings
        self.open_report = tk.BooleanVar(value=True)
        self._traces = []

    # ── window ───────────────────────────────────────────────────────────────
    def open(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.deiconify()
            self.window.lift()
            self.window.focus_force()
            return
        try:
            catalog = load_catalog()
        except (OSError, ValueError):
            catalog = {}
        self.catalog = catalog
        self.all_types = transaction_types(catalog)

        win = self.window = ctk.CTkToplevel(self.tab.frame)
        win.title("Test a case")
        win.geometry("900x860")
        win.minsize(760, 560)
        allow_min_max(win)
        win.protocol("WM_DELETE_WINDOW", self.close)

        # Bottom bar first so it keeps its space when the window is short
        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.pack(fill="x", side="bottom", padx=20, pady=(6, 16))
        self.run_btn = button(bar, "Run case", self.run, "primary", width=130, height=36)
        self.run_btn.pack(side="right")
        button(bar, "Close", self.close, "secondary", width=90, height=36).pack(side="right", padx=(0, 8))
        ctk.CTkCheckBox(bar, text="Open report when done", variable=self.open_report,
                        font=FONTS["small"]).pack(side="right", padx=(0, 14))
        button(bar, "Fill from preview row", self.fill_from_preview, "ghost", width=170).pack(side="left")
        button(bar, "Clear", self.clear, "ghost", width=70).pack(side="left", padx=(4, 0))
        self.status = ctk.CTkLabel(bar, text="", font=FONTS["small"], text_color=COLORS["text_sub"], anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=12)

        body = ctk.CTkScrollableFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=8, pady=(8, 0))
        page_header(body, "Test a case",
                    "Type a case and run it right away: no workbook to edit, download or copy. The window stays open "
                    "so you can change the case and run it again. Results go to the usual report.",
                    wraplength=800).pack(fill="x", padx=8, pady=(4, 12))

        self.entries = {}        # column -> CTkEntry
        self.texts = {}          # column -> tk.Text
        self._build_case_card(body)
        self._build_assertion_card(body)
        self._build_more_card(body)
        self._build_settings_card(body)

        self._load_values(self.saved)
        self._refresh_hint()
        self._refresh_setting_states()
        # The Batch tab can change the mode while this window is open
        for var in (self.tab.execution_mode, self.tab.new_target_env,
                    self.tab.use_specific_login, self.tab.use_custom_disposition_flag,
                    self.tab.execution_sequence):
            self._traces.append((var, var.trace_add("write", lambda *_: self._refresh_setting_states())))

    def close(self):
        if self.window is None:
            return
        for var, trace_id in self._traces:
            try:
                var.trace_remove("write", trace_id)
            except tk.TclError:
                pass
        self._traces.clear()
        try:
            self.saved = self._read_values()
        except tk.TclError:
            pass
        self.window.destroy()
        self.window = None

    # ── layout ───────────────────────────────────────────────────────────────
    def _row(self, parent, label, required=False):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(0, 8))
        text = f"{label} *" if required else label
        ctk.CTkLabel(row, text=text, width=130, anchor="nw", font=FONTS["main"],
                     text_color=COLORS["text"] if required else COLORS["text_sub"]).pack(side="left", anchor="n",
                                                                                          pady=(4, 0))
        return row

    def _text(self, parent, column, height):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.pack(side="left", fill="x", expand=True)
        text = tk.Text(frame, height=height, wrap="word", undo=True)
        style_text_widget(text)
        text.pack(fill="x", expand=True)
        self.texts[column] = text
        return frame

    def _build_case_card(self, parent):
        box = card(parent)
        box.pack(fill="x", padx=8, pady=(0, 12))
        card_title(box, "Case", "* required").pack(fill="x", padx=18, pady=(14, 10))

        row = self._row(box, "Transaction Type", required=True)
        col = ctk.CTkFrame(row, fg_color="transparent")
        col.pack(side="left", fill="x", expand=True)
        # Search box + inline result list: typing filters live (contains, case ignored) and keeps focus,
        # unlike CTkComboBox whose dropdown menu grabs the keyboard.
        top = ctk.CTkFrame(col, fg_color="transparent")
        top.pack(fill="x")
        entry = ctk.CTkEntry(top, font=FONTS["main"], placeholder_text="Type to search, e.g. claim, coc, prior")
        entry.pack(side="left", fill="x", expand=True)
        button(top, "▾", self._toggle_type_list, "secondary", width=34).pack(side="left", padx=(6, 0))
        self.entries[tc_request_name] = entry

        self.type_list_frame = ctk.CTkFrame(col, fg_color=COLORS["bg_field"], border_width=1,
                                            border_color=COLORS["line"], corner_radius=6)
        self.type_list = tk.Listbox(self.type_list_frame, height=8, activestyle="none", exportselection=False)
        style_text_widget(self.type_list, mono=False)
        self.type_list.configure(highlightthickness=0)
        scroll = ctk.CTkScrollbar(self.type_list_frame, command=self.type_list.yview)
        self.type_list.configure(yscrollcommand=scroll.set)
        self.type_list.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=4)
        scroll.pack(side="right", fill="y", pady=4)
        self.type_count = ctk.CTkLabel(col, text="", font=FONTS["small"], text_color=COLORS["text_faint"], anchor="w")

        entry.bind("<KeyRelease>", self._filter_types)
        entry.bind("<Down>", lambda e: self._move_type_selection(1))
        entry.bind("<Up>", lambda e: self._move_type_selection(-1))
        entry.bind("<Return>", lambda e: self._pick_type())
        entry.bind("<Escape>", lambda e: self._hide_type_list())
        entry.bind("<FocusOut>", lambda e: self.window.after(150, self._hide_if_unfocused))
        self.type_list.bind("<ButtonRelease-1>", lambda e: self._pick_type())
        self.type_list.bind("<Return>", lambda e: self._pick_type())

        self.hint = ctk.CTkLabel(col, text="", font=FONTS["small"], text_color=COLORS["text_sub"], anchor="w",
                                 justify="left", wraplength=680)
        self.hint.pack(fill="x", pady=(3, 0))

        frame = self._text(self._row(box, "Precondition"), tc_precondition, 4)
        muted(frame, "Prefix.path=value entries separated by ;  — empty if the flow needs none.").pack(anchor="w")

        frame = self._text(self._row(box, "Test Data"), tc_test_data, 5)
        muted(frame, "key=value entries separated by ;  — empty sends the template as it is.").pack(anchor="w")

        row = self._row(box, "Expected Result", required=True)
        frame = self._text(row, tc_objective, 3)
        presets = ctk.CTkFrame(frame, fg_color="transparent")
        presets.pack(fill="x", pady=(4, 6))
        muted(presets, "Set to").pack(side="left", padx=(0, 6))
        for preset in OBJECTIVE_PRESETS:
            button(presets, preset, lambda p=preset: self._set_text(tc_objective, p), "secondary",
                   width=92, height=26, font=FONTS["small"]).pack(side="left", padx=(0, 6))
        muted(frame, "Or write check lines, e.g. ErrorCode - 1001 (Help ▸ Objectives & assertions).").pack(anchor="w")

    def _build_assertion_card(self, parent):
        box = card(parent)
        box.pack(fill="x", padx=8, pady=(0, 12))
        card_title(box, "Assertion details", "optional — a Fail / Warning row is found by its Rule ID").pack(
            fill="x", padx=18, pady=(14, 10))
        row = self._row(box, "Rule ID")
        self.entries[tc_rule_id] = ctk.CTkEntry(row, width=160, font=FONTS["main"], placeholder_text="e.g. 92")
        self.entries[tc_rule_id].pack(side="left")
        row = self._row(box, "Error Text")
        row.pack_configure(pady=(0, 16))
        self._text(row, tc_error_text, 2)

    def _build_more_card(self, parent):
        box = card(parent)
        box.pack(fill="x", padx=8, pady=(0, 12))
        head = ctk.CTkFrame(box, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(12, 10))
        card_title(head, "More fields", "optional").pack(side="left")
        inner = ctk.CTkFrame(box, fg_color="transparent")
        inner.grid_columnconfigure((1, 3), weight=1)
        for i, (column, label, placeholder) in enumerate(_MORE_FIELDS):
            r, c = divmod(i, 2)
            ctk.CTkLabel(inner, text=label, width=110, anchor="w", font=FONTS["main"],
                         text_color=COLORS["text_sub"]).grid(row=r, column=c * 2, sticky="w", padx=(18, 6), pady=3)
            entry = ctk.CTkEntry(inner, font=FONTS["main"], placeholder_text=placeholder)
            entry.grid(row=r, column=c * 2 + 1, sticky="ew", padx=(0, 18), pady=3)
            self.entries[column] = entry

        def toggle():
            if inner.winfo_manager():
                inner.pack_forget()
                toggle_btn.configure(text="Show")
            else:
                inner.pack(fill="x", pady=(0, 12))
                toggle_btn.configure(text="Hide")

        toggle_btn = button(head, "Show", toggle, "ghost", width=60, height=26)
        toggle_btn.pack(side="right")
        # Open it when the saved case already uses one of these fields
        if any(self.saved.get(column) for column, *_ in _MORE_FIELDS):
            toggle()

    def _build_settings_card(self, parent):
        tab = self.tab
        box = card(parent)
        box.pack(fill="x", padx=8, pady=(0, 8))
        card_title(box, "Run settings", "shared with the Batch tab").pack(fill="x", padx=18, pady=(14, 10))

        def row(label):
            r = ctk.CTkFrame(box, fg_color="transparent")
            r.pack(fill="x", padx=18, pady=(0, 8))
            ctk.CTkLabel(r, text=label, width=130, anchor="w", font=FONTS["main"],
                         text_color=COLORS["text_sub"]).pack(side="left")
            return r

        self._segs = []
        self.mode_seg = Segmented(row("System"), tab.execution_mode, [
            (ExecutionMode.SYSTEM1_ONLY, "Legacy"),
            (ExecutionMode.SYSTEM2_ONLY, "2.0"),
            (ExecutionMode.BOTH_SYSTEMS, "Both systems"),
            (ExecutionMode.SYSTEM1_BOTH_ENVS, "Legacy · both environments"),
        ], command=self._on_mode_change)
        self.mode_seg.pack(side="left")

        self.legacy_seg = Segmented(row("1.0 environment"), tab.target_env,
                                    [("pte", "PTE"), ("production", "Production")], danger_values=("production",))
        self.legacy_seg.pack(side="left")

        r = row("2.0 environment")
        self.new_seg = Segmented(r, tab.new_target_env, [("test", "Test"), ("dev", "Dev"), ("uat", "UAT"),
                                                         ("stage", "Stage"), ("custom", "Custom")],
                                 command=self._on_mode_change)
        self.new_seg.pack(side="left")
        self.url_entry = ctk.CTkEntry(r, textvariable=tab.new_target_url, width=260, font=FONTS["main"],
                                      placeholder_text="Full URL for Custom")
        self.url_entry.pack(side="left", padx=(10, 0))

        r = row("Sequence")
        self.seq_seg = Segmented(r, tab.execution_sequence, [("single_api", "Single API"),
                                                             ("full_scenario", "Full scenario")])
        self.seq_seg.pack(side="left")
        # Bound to the Batch tab's own variable, so both show the same delay
        self.delay_label = ctk.CTkLabel(r, text="Delay between steps", font=FONTS["main"])
        self.delay_label.pack(side="left", padx=(24, 8))
        self.delay_entry = ctk.CTkEntry(r, textvariable=tab.step_delay_var, width=52, font=FONTS["main"])
        self.delay_entry.pack(side="left")
        self.delay_unit = ctk.CTkLabel(r, text="sec", font=FONTS["main"])
        self.delay_unit.pack(side="left", padx=(6, 0))

        r = row("Assert")
        for text, var in (("Error text", tab.assert_error_text), ("Object / element", tab.assert_object_element),
                          ("Field / additional", tab.assert_field_additional)):
            ctk.CTkCheckBox(r, text=text, variable=var, font=FONTS["main"]).pack(side="left", padx=(0, 18))

        r = row("Logins")
        ctk.CTkSwitch(r, text="Specific user logins", variable=tab.use_specific_login,
                      font=FONTS["main"]).pack(side="left", anchor="n")
        grid = ctk.CTkFrame(box, fg_color="transparent")
        grid.pack(fill="x", padx=(148, 18), pady=(0, 8))
        self.login_entries = []
        for i, (label, var) in enumerate((("Provider", tab.provider_value), ("Payer", tab.payer_value),
                                          ("TPA", tab.tpa_value), ("Pharmacy", tab.pharmacy_value))):
            ctk.CTkLabel(grid, text=label, width=70, anchor="w", font=FONTS["main"],
                         text_color=COLORS["text_sub"]).grid(row=i // 2, column=(i % 2) * 2, sticky="w", pady=2)
            entry = ctk.CTkEntry(grid, textvariable=var, width=220, font=FONTS["main"])
            entry.grid(row=i // 2, column=(i % 2) * 2 + 1, sticky="w", padx=(0, 24), pady=2)
            self.login_entries.append(entry)

        r = row("Disposition flag")
        ctk.CTkSwitch(r, text="Custom", variable=tab.use_custom_disposition_flag,
                      font=FONTS["main"]).pack(side="left")
        self.flag_entry = ctk.CTkEntry(r, textvariable=tab.custom_disposition_flag_value, width=200,
                                       font=FONTS["main"], placeholder_text="Flag value")
        self.flag_entry.pack(side="left", padx=(10, 0))

        section_label(box, "From the Batch tab").pack(fill="x", padx=18, pady=(4, 0))
        muted(box, "Comparison options are taken from the Batch tab as they are set there.",
              wraplength=780).pack(anchor="w", padx=18, pady=(0, 14))

    # ── behaviour ────────────────────────────────────────────────────────────
    def _on_mode_change(self):
        self.tab.on_mode_change()

    def _refresh_setting_states(self):
        mode = self.tab.execution_mode.get()
        self.legacy_seg.configure(state="normal" if mode in (ExecutionMode.SYSTEM1_ONLY, ExecutionMode.BOTH_SYSTEMS)
                                  else "disabled")
        uses_new = mode in (ExecutionMode.SYSTEM2_ONLY, ExecutionMode.BOTH_SYSTEMS)
        self.new_seg.configure(state="normal" if uses_new else "disabled")
        custom = uses_new and self.tab.new_target_env.get() == "custom"
        self.url_entry.configure(state="normal" if custom else "disabled")
        logins = self.tab.use_specific_login.get()
        for entry in self.login_entries:
            entry.configure(state="normal" if logins else "disabled",
                            text_color=COLORS["text"] if logins else COLORS["text_faint"])
        self.flag_entry.configure(state="normal" if self.tab.use_custom_disposition_flag.get() else "disabled")
        # Step delay only applies between the steps of a full scenario chain
        full = self.tab.execution_sequence.get() == "full_scenario"
        self.delay_entry.configure(state="normal" if full else "disabled")
        for label in (self.delay_label, self.delay_unit):
            label.configure(text_color=COLORS["text"] if full else COLORS["text_faint"])

    def _filter_types(self, event=None):
        if event is not None and event.keysym in ("Up", "Down", "Return", "KP_Enter", "Escape", "Tab",
                                                  "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        self._show_type_list(self.entries[tc_request_name].get())
        self._refresh_hint()

    def _show_type_list(self, query):
        matches = search_types(self.all_types, query)
        self.type_list.delete(0, tk.END)
        for name in matches:
            self.type_list.insert(tk.END, name)
        if matches:
            self.type_list.selection_set(0)
            self.type_list.see(0)
        self.type_list.configure(height=max(1, min(8, len(matches))))
        self.type_count.configure(text=f"{len(matches)} of {len(self.all_types)} match"
                                  if matches else "No transaction contains that text")
        if not self.type_list_frame.winfo_ismapped():
            self.type_list_frame.pack(fill="x", pady=(4, 0), before=self.hint)
            self.type_count.pack(fill="x", before=self.hint)

    def _hide_type_list(self):
        self.type_list_frame.pack_forget()
        self.type_count.pack_forget()

    def _hide_if_unfocused(self):
        try:
            focused = self.window.focus_get()
        except (tk.TclError, KeyError):
            focused = None
        if focused is not self.type_list:
            self._hide_type_list()

    def _toggle_type_list(self):
        if self.type_list_frame.winfo_ismapped():
            self._hide_type_list()
        else:
            self._show_type_list("")      # the arrow shows every transaction
            self.entries[tc_request_name].focus_set()

    def _move_type_selection(self, step):
        if not self.type_list_frame.winfo_ismapped():
            self._show_type_list(self.entries[tc_request_name].get())
            return "break"
        size = self.type_list.size()
        if size:
            current = self.type_list.curselection()
            index = min(max((current[0] if current else -1) + step, 0), size - 1)
            self.type_list.selection_clear(0, tk.END)
            self.type_list.selection_set(index)
            self.type_list.see(index)
        return "break"

    def _pick_type(self):
        if not self.type_list_frame.winfo_ismapped():
            return "break"
        current = self.type_list.curselection()
        if current:
            entry = self.entries[tc_request_name]
            entry.delete(0, tk.END)
            entry.insert(0, self.type_list.get(current[0]))
            entry.icursor(tk.END)
            entry.focus_set()
        self._hide_type_list()
        self._refresh_hint()
        return "break"

    def _refresh_hint(self):
        name = self.entries[tc_request_name].get()
        if self.type_list_frame.winfo_ismapped() and name.strip().lower() not in self.all_types:
            self.hint.configure(text="")      # still searching: no "not in catalog" warning yet
            return
        self.hint.configure(text=flow_hint(self.catalog, name))

    def _set_text(self, column, value):
        text = self.texts[column]
        text.delete("1.0", tk.END)
        text.insert("1.0", value)

    def _read_values(self):
        values = {column: widget.get() for column, widget in self.entries.items()}
        values.update({column: text.get("1.0", "end-1c") for column, text in self.texts.items()})
        return values

    def _load_values(self, values):
        for column, widget in self.entries.items():
            value = str(values.get(column, "") or "")
            widget.delete(0, tk.END)
            if value:
                widget.insert(0, value)
        for column in self.texts:
            self._set_text(column, str(values.get(column, "") or ""))
        self._hide_type_list()
        self._refresh_hint()

    def clear(self):
        self._load_values({})
        self.status.configure(text="")

    def fill_from_preview(self):
        """Copy the row selected in the Batch tab's preview into the form, to change and rerun it."""
        tree = self.tab.tree
        selection = tree.selection()
        if not selection:
            messagebox.showinfo("Fill from preview row",
                                "Select a row in the Batch tab's preview first (load a workbook, then click a row).",
                                parent=self.window)
            return
        row = dict(zip(tree["columns"], tree.item(selection[0], "values")))
        self._load_values(row)
        self.status.configure(text=f"Filled from {row.get(tc_id, 'the selected row')}.",
                              text_color=COLORS["text_sub"])

    def run(self):
        tab = self.tab
        if tab.testing_active:
            messagebox.showwarning("Run in progress", "A batch run is still going. Wait for it to finish or stop it.",
                                   parent=self.window)
            return
        try:
            row = build_row(self._read_values())
        except ValueError as error:
            messagebox.showwarning("Missing fields", str(error), parent=self.window)
            return
        if tab.execution_sequence.get() == "full_scenario":
            try:
                if float(tab.step_delay_var.get() or "0") < 0:
                    raise ValueError
            except ValueError:
                messagebox.showwarning("Delay between steps", "Enter the delay as seconds: 0 or more (e.g. 5 or 2.5).",
                                       parent=self.window)
                return
        if tab.use_custom_disposition_flag.get() and not tab.custom_disposition_flag_value.get().strip():
            messagebox.showwarning("Missing flag", "Custom disposition flag is on but no flag value is entered.",
                                   parent=self.window)
            return
        if tab.use_specific_login.get() and not all(
                v.get().strip() for v in (tab.provider_value, tab.payer_value, tab.tpa_value, tab.pharmacy_value)):
            messagebox.showwarning("Missing login", "Specific user logins is on but a login is empty.",
                                   parent=self.window)
            return
        if tab._custom_url_missing() or not tab._confirm_production_target():
            return
        try:
            path = write_workbook(row)
        except OSError as error:
            messagebox.showerror("Test a case", f"Could not write the case to a temporary workbook:\n{error}",
                                 parent=self.window)
            return
        self.saved = self._read_values()
        self.status.configure(text=f"Running {row[tc_id]}…  results open when it finishes.", text_color=COLORS["info"])
        tab.run_quick_case(path, SHEET, row[tc_id], on_done=self._on_done)
        if tab.testing_active:
            self._set_running(True)

    def stop(self):
        if not self.tab.testing_active:
            return
        self.run_btn.configure(state="disabled", text="Stopping…")
        self.status.configure(text="Stopping the run…", text_color=COLORS["info"])
        self.tab.stop_tests()

    def _set_running(self, running):
        """Swap the Run case button for a Stop button while a case is running."""
        if self.window is None or not self.window.winfo_exists():
            return
        if running:
            self.run_btn.configure(text="Stop", command=self.stop, state="normal", **btn_style("danger"))
        else:
            self.run_btn.configure(text="Run case", command=self.run, state="normal", **btn_style("primary"))

    def _on_done(self, message, has_results):
        self._set_running(False)
        if self.window is not None and self.window.winfo_exists():
            failed = "failed" in message or "broken" in message or not has_results
            self.status.configure(text=message, text_color=COLORS["danger"] if failed else COLORS["success"])
        if has_results and self.open_report.get():
            self.tab.open_allure_report()
