"""
Assertion Testing Tab - For search transactions and assertion retrieval
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import ttk
from tkinter import filedialog
from . import dialogs as messagebox, dialogs as simpledialog
import customtkinter as ctk
from pathlib import Path
from utils.excel_handler import ExcelHandler, validate_assertion_excel, create_excel_template
from utils.api_client import APIClient
from utils.variable_processor import VariableProcessor
import threading
from datetime import datetime
import shutil
from .theme import FONTS, COLORS, c, button, card, card_title, section_label, muted, page_header, Segmented, tag_rows, style_text_widget
from .error_dialog import show_error_details
from utils.azure_reporting import (
    create_ado_bug, scan_assertion_failures_by_tag,
    AVAILABLE_REPORT_TAGS, SYSTEM1_AVAILABLE_REPORT_TAGS,
    TARGET_TAGS, SYSTEM1_TARGET_TAGS,
    test_ado_connection, get_pbi_details, check_existing_bug, add_failure_comment,
    scan_all_results, scan_all_assertion_results, update_bug_for_qa_result,
    get_all_ready_for_qa_bugs, get_all_closed_bugs, match_bug_to_test_case,
)
from utils.csv_custom_report import generate_custom_combined_report, get_available_rules_summary_columns
from utils.env_vars import EnvVar
from utils.execution_mode import ExecutionMode


class ToolTip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tooltip_window = None
        self.widget.bind("<Enter>", self.show_tooltip)
        self.widget.bind("<Leave>", self.hide_tooltip)

    def show_tooltip(self, event=None):
        if self.tooltip_window:
            return
        x = self.widget.winfo_rootx() + 20
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 10
        self.tooltip_window = tk.Toplevel(self.widget)
        self.tooltip_window.wm_overrideredirect(True)
        frame = tk.Frame(self.tooltip_window, background=c("text"), borderwidth=0)
        frame.pack()
        tk.Label(frame, text=self.text, background=c("text"), foreground=c("bg_card"), justify="left",
                 font=FONTS["small"]).pack(padx=8, pady=5)
        self.tooltip_window.wm_geometry(f"+{x}+{y}")

    def hide_tooltip(self, event=None):
        if self.tooltip_window:
            self.tooltip_window.destroy()
            self.tooltip_window = None


class AssertionTab:
    def __init__(self, parent):
        self.frame = ctk.CTkFrame(parent, fg_color="transparent")
        self.frame.pack(fill="both", expand=True)

        self.excel_handler = ExcelHandler()
        self.api_client = APIClient()
        self.variable_processor = VariableProcessor()
        self.testing_active = False
        self.sheet_names = []
        self.current_sheet = None
        self.current_process = None

        # Pagination variables
        self.all_data = [] 
        self.current_page = 0
        self.rows_per_page = 100
        self.total_pages = 0

        # Sheet data cache for all sheets
        self.all_sheets_data = {} 

        self.use_specific_login = None
        self.provider_value = None
        self.payer_value = None
        self.tpa_value = None
        self.pharmacy_value = None

        self.custom_report_sheets = []
        self.generate_custom_report = False
        self.last_custom_report_path = None
        self.last_allure_dir = None
        self.allure_report_generated = False

        self.create_widgets()

    def create_widgets(self):
        """Create assertion testing widgets: settings column on the left, run panel on the right."""
        self.frame.grid_columnconfigure(0, weight=1)
        self.frame.grid_columnconfigure(1, weight=0, minsize=340)
        self.frame.grid_rowconfigure(0, weight=1)

        # Left: scrollable settings column
        self.main_frame = ctk.CTkScrollableFrame(self.frame, fg_color="transparent")
        self.main_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 16))

        # Right: run panel (always visible)
        side = ctk.CTkFrame(self.frame, fg_color="transparent", width=340)
        side.grid(row=0, column=1, sticky="nsew")

        description_text = (
            "Tests search transactions: a request is posted, then its retrieval is asserted "
            "through the search APIs."
        )
        page_header(self.main_frame, "Assertion testing", description_text, wraplength=860).pack(fill="x", padx=2, pady=(0, 14))

        # ── Workbook ──────────────────────────────────────────────────────────
        wb = card(self.main_frame)
        wb.pack(fill="x", pady=(0, 14))
        card_title(wb, "Workbook").pack(fill="x", padx=18, pady=(14, 8))

        self.file_row = ctk.CTkFrame(wb, fg_color="transparent")
        self.file_row.pack(fill="x", padx=18, pady=(0, 14))
        self.file_path_var = tk.StringVar()
        ctk.CTkEntry(self.file_row, textvariable=self.file_path_var, placeholder_text="Select an Excel workbook…",
                     font=FONTS["main"], height=32).pack(side="left", fill="x", expand=True, padx=(0, 8))
        button(self.file_row, "Browse", self.browse_file, "secondary", width=90, height=32).pack(side="left", padx=(0, 8))
        button(self.file_row, "Load", self.load_file, "primary", width=90, height=32).pack(side="left")

        # Sheet selection (shown once a multi-sheet workbook is chosen)
        self.sheet_frame = ctk.CTkFrame(wb, fg_color="transparent")
        ctk.CTkLabel(self.sheet_frame, text="Sheet", width=60, anchor="w", font=FONTS["main"],
                     text_color=COLORS["text_sub"]).pack(side="left")
        self.sheet_combo = ctk.CTkOptionMenu(self.sheet_frame, values=[], command=self.on_sheet_selected_optionmenu,
                                             width=240, font=FONTS["main"], dropdown_font=FONTS["main"])
        self.sheet_combo.pack(side="left", padx=(0, 8))
        button(self.sheet_frame, "Refresh", self.refresh_sheet, "secondary", width=90).pack(side="left")

        # ── Target ────────────────────────────────────────────────────────────
        tgt = card(self.main_frame)
        tgt.pack(fill="x", pady=(0, 14))
        card_title(tgt, "Target", "legacy runs always use PTE").pack(fill="x", padx=18, pady=(14, 8))

        def target_row(text):
            row = ctk.CTkFrame(tgt, fg_color="transparent")
            row.pack(fill="x", padx=18, pady=(0, 10))
            ctk.CTkLabel(row, text=text, width=130, anchor="w", font=FONTS["main"],
                         text_color=COLORS["text_sub"]).pack(side="left")
            return row

        self.execution_mode = tk.StringVar(value=ExecutionMode.SYSTEM1_ONLY)
        self.mode_seg = Segmented(target_row("System"), self.execution_mode, [
            (ExecutionMode.SYSTEM1_ONLY, "Legacy (collect results)"),
            (ExecutionMode.BOTH_SYSTEMS, "2.0"),
        ], command=self.on_execution_mode_change)
        self.mode_seg.pack(side="left")

        self.new_target_env = tk.StringVar(value="test")
        new_env_row = target_row("2.0 environment")
        self.new_env_seg = Segmented(new_env_row, self.new_target_env,
                                     [("test", "Test"), ("dev", "Dev"), ("uat", "UAT"), ("stage", "Stage"),
                                      ("custom", "Custom")],
                                     command=self._update_custom_url_state)
        self.new_env_seg.pack(side="left")
        # Full URL requests are sent to, used as-is when "Custom" is selected
        self.new_target_url = tk.StringVar(value="")
        self.new_target_url_entry = ctk.CTkEntry(new_env_row, textvariable=self.new_target_url, width=340,
                                                 font=FONTS["main"],
                                                 placeholder_text="Full URL, e.g. https://host/v3/webservices.asmx")
        self.new_target_url_entry.pack(side="left", padx=(10, 0))
        # Old radio-button names kept; they all point at the segmented control
        self.new_target_test_radio = self.new_env_seg
        self.new_target_dev_radio = self.new_env_seg
        self.new_target_uat_radio = self.new_env_seg
        self.new_target_stage_radio = self.new_env_seg
        # Disabled until 2.0 is selected
        self.new_env_seg.configure(state="disabled")
        self.new_target_url_entry.configure(state="disabled")

        # ── Execution ─────────────────────────────────────────────────────────
        ex = card(self.main_frame)
        ex.pack(fill="x", pady=(0, 14))
        card_title(ex, "Execution").pack(fill="x", padx=18, pady=(14, 8))

        row = ctk.CTkFrame(ex, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(0, 12))
        ctk.CTkLabel(row, text="Sequence", font=FONTS["main"], text_color=COLORS["text_sub"]).pack(side="left", padx=(0, 10))
        self.execution_sequence = tk.StringVar(value="full_scenario")
        Segmented(row, self.execution_sequence, [("single_api", "Single API"), ("full_scenario", "Full scenario")]).pack(side="left")

        self.step_delay_label = ctk.CTkLabel(row, text="Delay between steps", font=FONTS["main"])
        self.step_delay_label.pack(side="left", padx=(24, 8))
        self.step_delay_var = tk.StringVar(value="0")
        self.step_delay_entry = ctk.CTkEntry(row, textvariable=self.step_delay_var, width=52, font=FONTS["main"])
        self.step_delay_entry.pack(side="left")
        self.step_delay_unit_label = ctk.CTkLabel(row, text="sec", font=FONTS["main"])
        self.step_delay_unit_label.pack(side="left", padx=(6, 0))
        self.execution_sequence.trace_add("write", self.on_execution_sequence_change)
        self.on_execution_sequence_change()

        self.enable_parallel = tk.BooleanVar(value=False)
        ctk.CTkSwitch(row, text="Parallel", variable=self.enable_parallel, font=FONTS["main"]).pack(side="left", padx=(28, 8))
        ctk.CTkLabel(row, text="Workers", font=FONTS["main"], text_color=COLORS["text_sub"]).pack(side="left", padx=(0, 6))
        self.worker_count = tk.StringVar(value="auto")
        ctk.CTkOptionMenu(row, variable=self.worker_count, values=["auto", "2", "3", "4", "6", "8", "10", "12"],
                          width=80, font=FONTS["main"], dropdown_font=FONTS["main"]).pack(side="left")

        section_label(ex, "Overrides").pack(fill="x", padx=18, pady=(2, 4))

        # Specific user login
        l_inner = ctk.CTkFrame(ex, fg_color="transparent")
        l_inner.pack(fill="x", padx=18, pady=(0, 8))

        self.use_specific_login = tk.BooleanVar(value=False)
        self.provider_value = tk.StringVar(value="MalaffiProvidertestD")
        self.payer_value = tk.StringVar(value="MalaffiPayertestD")
        self.tpa_value = tk.StringVar(value="MalaffiPayer2testD")
        self.pharmacy_value = tk.StringVar(value="MalaffiProvider2testD")

        def toggle_login_entry():
            state = "normal" if self.use_specific_login.get() else "disabled"
            for entry in (self.provider_entry, self.payer_entry, self.tpa_entry, self.pharmacy_entry):
                entry.configure(state=state, text_color=COLORS["text"] if state == "normal" else COLORS["text_faint"])

        ctk.CTkSwitch(l_inner, text="Specific user logins", variable=self.use_specific_login,
                      command=toggle_login_entry, font=FONTS["main"], width=210).pack(side="left")

        def login_field(label, var):
            ctk.CTkLabel(l_inner, text=label, font=FONTS["main"], text_color=COLORS["text_sub"]).pack(side="left", padx=(12, 6))
            entry = ctk.CTkEntry(l_inner, textvariable=var, width=160, font=FONTS["main"])
            entry.pack(side="left")
            return entry

        self.provider_entry = login_field("Provider", self.provider_value)
        self.payer_entry = login_field("Payer", self.payer_value)
        self.tpa_entry = login_field("TPA", self.tpa_value)
        self.pharmacy_entry = login_field("Pharmacy", self.pharmacy_value)
        toggle_login_entry()  # Initial state

        # Custom disposition flag
        df_inner = ctk.CTkFrame(ex, fg_color="transparent")
        df_inner.pack(fill="x", padx=18, pady=(0, 16))

        self.use_custom_disposition_flag = tk.BooleanVar(value=False)
        self.custom_disposition_flag_value = tk.StringVar(value="")

        def toggle_disposition_entry():
            state = "normal" if self.use_custom_disposition_flag.get() else "disabled"
            self.disposition_flag_entry.configure(state=state)

        ctk.CTkSwitch(df_inner, text="Custom disposition flag", variable=self.use_custom_disposition_flag,
                      command=toggle_disposition_entry, font=FONTS["main"], width=210).pack(side="left")
        ctk.CTkLabel(df_inner, text="Flag", font=FONTS["main"], text_color=COLORS["text_sub"]).pack(side="left", padx=(12, 6))
        self.disposition_flag_entry = ctk.CTkEntry(df_inner, textvariable=self.custom_disposition_flag_value,
                                                   width=200, font=FONTS["main"])
        self.disposition_flag_entry.pack(side="left")
        toggle_disposition_entry()  # Initial state

        # ── Preview ──────────────────────────────────────────────────────────
        pv = card(self.main_frame)
        pv.pack(fill="both", expand=True, pady=(0, 4))
        card_title(pv, "Preview", "rows from the selected sheet").pack(fill="x", padx=18, pady=(14, 8))

        # Pagination controls (shown for large sheets)
        self.pagination_frame = ctk.CTkFrame(pv, fg_color="transparent")
        left_controls = ctk.CTkFrame(self.pagination_frame, fg_color="transparent")
        left_controls.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left_controls, text="Rows per page", font=FONTS["main"], text_color=COLORS["text_sub"]).pack(side="left", padx=(0, 8))
        self.rows_per_page_var = tk.StringVar(value="100")
        ctk.CTkOptionMenu(left_controls, variable=self.rows_per_page_var,
                          values=["50", "100", "200", "500", "1000", "All"],
                          command=self.on_rows_per_page_changed_optionmenu,
                          width=90, font=FONTS["main"], dropdown_font=FONTS["main"]).pack(side="left")

        right_controls = ctk.CTkFrame(self.pagination_frame, fg_color="transparent")
        right_controls.pack(side="right")
        for text, cmd in (("|<", self.go_to_first_page), ("<", self.go_to_prev_page)):
            button(right_controls, text, cmd, "secondary", width=34, height=28, font=FONTS["small"]).pack(side="left", padx=2)
        self.page_label = ctk.CTkLabel(right_controls, text="Page 0 of 0", font=FONTS["small"], text_color=COLORS["text_sub"])
        self.page_label.pack(side="left", padx=10)
        for text, cmd in ((">", self.go_to_next_page), (">|", self.go_to_last_page)):
            button(right_controls, text, cmd, "secondary", width=34, height=28, font=FONTS["small"]).pack(side="left", padx=2)
        ctk.CTkLabel(right_controls, text="Go to", font=FONTS["small"], text_color=COLORS["text_sub"]).pack(side="left", padx=(14, 6))
        self.page_entry = ctk.CTkEntry(right_controls, width=50, height=28, font=FONTS["small"])
        self.page_entry.pack(side="left", padx=(0, 4))
        self.page_entry.bind('<Return>', self.go_to_page)
        button(right_controls, "Go", self.go_to_page, "secondary", width=40, height=28, font=FONTS["small"]).pack(side="left")

        tree_frame = ctk.CTkFrame(pv, fg_color=COLORS["bg_card"], corner_radius=0)
        tree_frame.pack(fill="both", expand=True, padx=1, pady=(0, 10))
        self.tree = ttk.Treeview(tree_frame, show='headings', height=12)
        tag_rows(self.tree)
        v_scroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        h_scroll = ttk.Scrollbar(tree_frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)
        h_scroll.pack(side="bottom", fill="x")
        v_scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)

        # ── Run panel ────────────────────────────────────────────────────────
        run = card(side)
        run.pack(fill="x", pady=(0, 14))
        card_title(run, "Run").pack(fill="x", padx=18, pady=(14, 8))

        kv = ctk.CTkFrame(run, fg_color="transparent")
        kv.pack(fill="x", padx=18, pady=(0, 10))
        kv.grid_columnconfigure(1, weight=1)
        self._summary = {}
        for i, key in enumerate(("Workbook", "Sheet", "Target", "Mode")):
            ctk.CTkLabel(kv, text=key, font=FONTS["small"], text_color=COLORS["text_sub"], anchor="w").grid(
                row=i, column=0, sticky="w", padx=(0, 14), pady=1)
            value = ctk.CTkLabel(kv, text="—", font=FONTS["small_bold"], anchor="w", justify="left", wraplength=210)
            value.grid(row=i, column=1, sticky="w", pady=1)
            self._summary[key] = value

        self.run_btn = button(run, "Run tests…", self.show_execution_dialog, "primary", height=40)
        self.run_btn.pack(fill="x", padx=18, pady=(0, 8))
        rrow = ctk.CTkFrame(run, fg_color="transparent")
        rrow.pack(fill="x", padx=18, pady=(0, 14))
        rrow.grid_columnconfigure((0, 1), weight=1, uniform="r")
        button(rrow, "Stop", self.stop_tests, "danger_outline").grid(row=0, column=0, sticky="ew", padx=(0, 4))
        button(rrow, "Create template", self.create_template, "secondary").grid(row=0, column=1, sticky="ew", padx=(4, 0))

        self.progress_var = tk.DoubleVar()
        self.progress_bar = ctk.CTkProgressBar(run, variable=self.progress_var, height=8)
        self.progress_bar.pack(fill="x", padx=18, pady=(0, 6))
        self.progress_bar.set(0)
        self.status_var = tk.StringVar(value="Ready")
        ctk.CTkLabel(run, textvariable=self.status_var, text_color=COLORS["text_sub"], font=FONTS["small"],
                     anchor="w", justify="left", wraplength=290).pack(fill="x", padx=18, pady=(0, 14))

        # ── Reports panel ────────────────────────────────────────────────────
        rep = card(side)
        rep.pack(fill="x")
        card_title(rep, "Reports").pack(fill="x", padx=18, pady=(14, 8))

        if getattr(sys, "frozen", False):
            self.allure_results_dir = tk.StringVar(value=str(Path(sys.executable).parent / "allure-results"))
        else:
            self.allure_results_dir = tk.StringVar(value="allure-results")

        button(rep, "Open last report", self.open_allure_report, "secondary").pack(fill="x", padx=18, pady=(0, 8))
        r2 = ctk.CTkFrame(rep, fg_color="transparent")
        r2.pack(fill="x", padx=18, pady=(0, 8))
        r2.grid_columnconfigure((0, 1), weight=1, uniform="r")
        button(r2, "Generate HTML", self.generate_allure_html_report_manual, "secondary").grid(row=0, column=0, sticky="ew", padx=(0, 4))
        button(r2, "Save report…", self.save_allure_report, "secondary").grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self.regenerate_btn = button(rep, "Custom report", self.regenerate_custom_report, "secondary")
        self.regenerate_btn.pack(fill="x", padx=18, pady=(0, 12))
        ToolTip(self.regenerate_btn, "Generate a custom report from the existing allure-results folder\n(no need to re-run tests)")

        section_label(rep, "Azure DevOps").pack(fill="x", padx=18, pady=(0, 2))
        self.ado_report_btn = button(rep, "Report failures", self.show_ado_report_dialog, "ghost", anchor="w")
        self.ado_report_btn.pack(fill="x", padx=12)
        ToolTip(self.ado_report_btn, "Report failures as bugs in Azure DevOps")
        self.ado_update_bugs_btn = button(rep, "Update QA bugs", self.show_update_bugs_dialog, "ghost", anchor="w")
        self.ado_update_bugs_btn.pack(fill="x", padx=12)
        ToolTip(self.ado_update_bugs_btn, "For each executed test case, find its 'Ready for QA' bug in ADO\nand close it (pass) or reopen it (fail)")
        self.ado_was_ever_reported_btn = button(rep, "Was ever reported", self.show_was_ever_reported_dialog, "ghost", anchor="w")
        self.ado_was_ever_reported_btn.pack(fill="x", padx=12, pady=(0, 12))
        ToolTip(self.ado_was_ever_reported_btn, "Find test cases that have a Closed bug in ADO\nbut no 'Ready for QA' bug — i.e. were ever reported but not currently in QA")

        # Keep the run summary in step with the settings
        for var in (self.file_path_var, self.execution_mode, self.new_target_env, self.new_target_url,
                    self.execution_sequence, self.enable_parallel, self.worker_count, self.status_var):
            var.trace_add("write", lambda *_: self._update_run_summary())
        self._update_run_summary()

    def _update_run_summary(self):
        """Restate what a run will do. Legacy runs always target PTE in this tab."""
        path = self.file_path_var.get()
        self._summary["Workbook"].configure(text=os.path.basename(path) if path else "—")
        sheet = self.sheet_combo.get() if self.sheet_frame.winfo_manager() else self.current_sheet
        self._summary["Sheet"].configure(text=sheet or "—")

        new_env = self._new_env_display()
        if self.execution_mode.get() == ExecutionMode.BOTH_SYSTEMS:
            target = f"2.0 · {new_env}"
        else:
            target = "Legacy · PTE"
        self._summary["Target"].configure(text=target)

        seq = "Full scenario" if self.execution_sequence.get() == "full_scenario" else "Single API"
        if self.enable_parallel.get():
            seq += f" · parallel ({self.worker_count.get()})"
        self._summary["Mode"].configure(text=seq)

    # ──────────────────────────────────────────────────────────────────────────
    # Azure DevOps Reporting
    # ──────────────────────────────────────────────────────────────────────────

    def show_ado_report_dialog(self):
        """Main entry point: tag selection + preview → credentials → create bugs."""
        allure_dir = self.allure_results_dir.get() if hasattr(self, 'allure_results_dir') else "allure-results"
        if not Path(allure_dir).exists():
            messagebox.showerror("Error", f"Allure results directory not found:\n{allure_dir}")
            return

        report_tags = SYSTEM1_AVAILABLE_REPORT_TAGS
        target_tags = SYSTEM1_TARGET_TAGS

        selected = self._show_tag_selection_and_preview_dialog(allure_dir, report_tags, target_tags)
        if not selected:
            self.status_var.set("Ready")
            return

        creds = self._show_ado_credentials_dialog()
        if creds is None:
            self.status_var.set("Ready")
            return

        self._create_ado_bugs(creds, selected, target_tags)

    def _show_ado_credentials_dialog(self):
        """ADO credentials dialog with PBI. Returns dict with url, pat, project, pbi_id or None."""
        result = {}
        cancelled = [False]

        dialog = ctk.CTkToplevel(self.frame)
        dialog.title("Azure DevOps Connection")
        dialog.geometry("580x680")
        dialog.resizable(False, False)
        dialog.transient(self.frame)
        dialog.grab_set()

        page_header(dialog, "Azure DevOps wizard", "Connect, pick the parent PBI, then set the bug details.").pack(fill="x", padx=20, pady=(16, 12))

        url_var      = tk.StringVar(value="https://devops.malaffi.ae/ADHDS")
        pat_var      = tk.StringVar()
        project_var  = tk.StringVar()
        pbi_id_var   = tk.StringVar()
        priority_var = tk.StringVar(value="2")
        severity_var = tk.StringVar(value="3 - Medium")
        assignee_var = tk.StringVar()

        def field_row(parent, label, pady=(0, 8)):
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x", padx=18, pady=pady)
            ctk.CTkLabel(row, text=label, width=90, anchor="w", font=FONTS["main"],
                         text_color=COLORS["text_sub"]).pack(side="left")
            return row

        step1_frame = card(dialog)
        step1_frame.pack(fill="x", padx=20, pady=(0, 10))
        card_title(step1_frame, "1. Server details").pack(fill="x", padx=18, pady=(12, 8))

        row1 = field_row(step1_frame, "ADO URL")
        ctk.CTkEntry(row1, textvariable=url_var, width=360, placeholder_text="e.g. http://server/tfs/DefaultCollection", font=FONTS["main"]).pack(side="left", fill="x", expand=True)

        row3 = field_row(step1_frame, "PAT")
        ctk.CTkEntry(row3, textvariable=pat_var, width=200, show="*", font=FONTS["main"]).pack(side="left")

        step2_frame = card(dialog)
        step2_frame.pack(fill="x", padx=20, pady=(0, 10))
        card_title(step2_frame, "2. Project and PBI").pack(fill="x", padx=18, pady=(12, 8))

        def on_project_selected(value):
            if value and value != "Select a project":
                pbi_entry.configure(state="normal")
                btn_verify_pbi.configure(state="normal")

        row4 = field_row(step2_frame, "Project")
        proj_combo = ctk.CTkOptionMenu(row4, variable=project_var, values=["Select a project"], width=250, font=FONTS["main"], state="disabled", command=on_project_selected)
        proj_combo.pack(side="left")

        row5 = field_row(step2_frame, "PBI ID")
        pbi_entry = ctk.CTkEntry(row5, textvariable=pbi_id_var, width=120, font=FONTS["main"], state="disabled")
        pbi_entry.pack(side="left", padx=(0, 8))
        btn_verify_pbi = button(row5, "Verify PBI", None, "secondary", width=100, state="disabled")
        btn_verify_pbi.pack(side="left")

        pbi_name_label = ctk.CTkLabel(step2_frame, text="", text_color=COLORS["success"], font=FONTS["small"],
                                      anchor="w", justify="left", wraplength=420)
        pbi_name_label.pack(fill="x", padx=(108, 18), pady=(0, 12))

        step3_frame = card(dialog)
        step3_frame.pack(fill="x", padx=20, pady=(0, 10))
        card_title(step3_frame, "3. Bug details").pack(fill="x", padx=18, pady=(12, 8))

        row_pri = field_row(step3_frame, "Priority")
        ctk.CTkOptionMenu(row_pri, variable=priority_var, values=["1", "2", "3", "4"], width=80, font=FONTS["main"]).pack(side="left")

        row_sev = field_row(step3_frame, "Severity")
        ctk.CTkOptionMenu(row_sev, variable=severity_var,
                          values=["1 - Critical", "2 - High", "3 - Medium", "4 - Low"],
                          width=200, font=FONTS["main"]).pack(side="left")

        row_asn = field_row(step3_frame, "Assignee", pady=(0, 14))
        ctk.CTkEntry(row_asn, textvariable=assignee_var, width=320, font=FONTS["main"],
                     placeholder_text="Leave blank to auto-assign to yourself").pack(side="left")

        btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_frame.pack(fill="x", padx=20, pady=(6, 14))
        btn_connect_row = ctk.CTkFrame(step1_frame, fg_color="transparent")
        btn_connect_row.pack(fill="x", padx=(108, 18), pady=(0, 12))
        btn_connect = button(btn_connect_row, "Test connection", None, "secondary", width=130)
        btn_connect.pack(side="left")
        status_label = ctk.CTkLabel(btn_connect_row, text="", text_color=COLORS["info"], font=FONTS["small"],
                                    anchor="w", justify="left", wraplength=300)
        status_label.pack(side="left", padx=(12, 0), fill="x", expand=True)
        btn_start = button(btn_frame, "Start reporting", None, "primary", width=140, state="disabled")
        btn_start.pack(side="right")
        btn_cancel = button(btn_frame, "Cancel", None, "secondary", width=100)
        btn_cancel.pack(side="right", padx=(0, 8))

        def on_test_connection():
            u, pat = url_var.get().strip(), pat_var.get().strip()
            if not u:
                status_label.configure(text="Please provide the ADO URL.", text_color=COLORS["danger"])
                return
            status_label.configure(text="Testing connection...", text_color=COLORS["info"])
            dialog.update_idletasks()
            def do_test():
                ok, msg, projs = test_ado_connection(u, pat)
                def do_update():
                    if ok:
                        status_label.configure(text=msg, text_color=COLORS["success"])
                        if projs:
                            proj_combo.configure(values=projs, state="normal")
                            project_var.set(projs[0])
                            on_project_selected(projs[0])
                    else:
                        status_label.configure(text=msg, text_color=COLORS["danger"])
                try: dialog.after(0, do_update)
                except: pass
            threading.Thread(target=do_test, daemon=True).start()

        def on_verify_pbi():
            u, pat = url_var.get().strip(), pat_var.get().strip()
            proj, pbi = project_var.get().strip(), pbi_id_var.get().strip()
            if not pbi:
                pbi_name_label.configure(text="Please enter a PBI ID.", text_color=COLORS["danger"])
                return
            pbi_name_label.configure(text="Verifying PBI...", text_color=COLORS["info"])
            dialog.update_idletasks()
            def do_verify():
                ok, msg = get_pbi_details(u, proj, pbi, pat)
                def do_update():
                    if ok:
                        pbi_name_label.configure(text=msg, text_color=COLORS["success"])
                        btn_start.configure(state="normal")
                    else:
                        pbi_name_label.configure(text=msg, text_color=COLORS["danger"])
                        btn_start.configure(state="disabled")
                try: dialog.after(0, do_update)
                except: pass
            threading.Thread(target=do_verify, daemon=True).start()

        def on_start():
            result["url"]      = url_var.get().strip()
            result["pat"]      = pat_var.get().strip()
            result["project"]  = project_var.get().strip()
            result["pbi_id"]   = pbi_id_var.get().strip()
            result["priority"] = priority_var.get().strip()
            result["severity"] = severity_var.get().strip()
            result["assignee"] = assignee_var.get().strip()
            dialog.destroy()

        def on_cancel_cmd():
            cancelled[0] = True
            dialog.destroy()

        btn_connect.configure(command=on_test_connection)
        btn_verify_pbi.configure(command=on_verify_pbi)
        btn_start.configure(command=on_start)
        btn_cancel.configure(command=on_cancel_cmd)
        dialog.protocol("WM_DELETE_WINDOW", on_cancel_cmd)
        self.frame.wait_window(dialog)

        if cancelled[0] or not result:
            return None
        return result

    def _show_tag_selection_and_preview_dialog(self, allure_dir, report_tags=None, target_tags=None):
        """Combined dialog: pick a tag → see filtered case list → preview → confirm."""
        if report_tags is None:
            report_tags = AVAILABLE_REPORT_TAGS
        if target_tags is None:
            target_tags = TARGET_TAGS
        result_ref   = [None]
        cancelled    = [False]
        failures_ref = []
        check_vars   = []
        row_frames   = []
        active_row   = [None]
        fp_groups    = {}

        dialog = ctk.CTkToplevel(self.frame)
        dialog.title("Report Failures to Azure DevOps")
        dialog.geometry("1080x660")
        dialog.minsize(900, 520)
        dialog.resizable(True, True)
        dialog.transient(self.frame)
        dialog.grab_set()

        page_header(dialog, "Report failures to Azure DevOps",
                    "Pick a failure tag, review the cases and preview each bug before reporting.").pack(fill="x", padx=16, pady=(14, 10))

        filters = card(dialog)
        filters.pack(fill="x", padx=16, pady=(0, 10))
        tag_frame = ctk.CTkFrame(filters, fg_color="transparent")
        tag_frame.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(tag_frame, text="Filter by tag", width=90, anchor="w", font=FONTS["main"],
                     text_color=COLORS["text_sub"]).pack(side="left")

        selected_tag_var = tk.StringVar(value="")
        Segmented(tag_frame, selected_tag_var, [(name, name) for name in report_tags]).pack(side="left")

        scan_status_var = tk.StringVar(value="← Select a tag to load failures")
        scan_lbl = ctk.CTkLabel(filters, textvariable=scan_status_var, font=FONTS["small"], text_color=COLORS["text_sub"], anchor="w")
        scan_lbl.pack(fill="x", padx=(104, 14), pady=(0, 2))

        fp_frame = ctk.CTkFrame(filters, fg_color="transparent")
        fp_frame.pack(fill="x", padx=14, pady=(0, 8))

        content = ctk.CTkFrame(dialog, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=16, pady=(0, 6))

        left = card(content)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))

        ctrl_row = ctk.CTkFrame(left, fg_color="transparent")
        ctrl_row.pack(fill="x", padx=10, pady=(10, 4))
        count_lbl = ctk.CTkLabel(ctrl_row, text="No failures loaded", font=FONTS["small_bold"], text_color=COLORS["text_sub"])
        count_lbl.pack(side="left", padx=4)

        def _select_all():
            for v in check_vars: v.set(True)
            unique_only_active[0] = False
            dup_options_frame.pack_forget()
            dup_comments_var.set(False)
        def _select_none():
            for v in check_vars: v.set(False)
            unique_only_active[0] = False
            dup_options_frame.pack_forget()
            dup_comments_var.set(False)
        def _select_unique_only():
            keep = set()
            for indices in fp_groups.values():
                keep.add(indices[0])
            for i, v in enumerate(check_vars):
                v.set(i in keep)
            unique_only_active[0] = True
            dup_options_frame.pack(fill="x", padx=10, pady=(0, 10))

        button(ctrl_row, "None", _select_none, "secondary", width=55, height=26, font=FONTS["small"]).pack(side="right", padx=2)
        button(ctrl_row, "All", _select_all, "secondary", width=55, height=26, font=FONTS["small"]).pack(side="right", padx=2)
        button(ctrl_row, "Unique only", _select_unique_only, "secondary", width=90, height=26, font=FONTS["small"]).pack(side="right", padx=2)

        # ── Duplicate-comments option (shown only when "Unique Only" is active)
        dup_comments_var = tk.BooleanVar(value=False)
        dup_max_var      = tk.StringVar(value="3")
        dup_prefix_var   = tk.StringVar(value="")
        dup_options_frame = ctk.CTkFrame(left, fg_color="transparent")
        # not packed until _select_unique_only() is called
        dup_row1 = ctk.CTkFrame(dup_options_frame, fg_color="transparent")
        dup_row1.pack(fill="x")
        ctk.CTkCheckBox(
            dup_row1, text="Add duplicates in comments",
            variable=dup_comments_var, font=FONTS["small"],
        ).pack(side="left", padx=(5, 10))
        ctk.CTkLabel(dup_row1, text="Max:", font=FONTS["small"]).pack(side="left")
        tk.Spinbox(
            dup_row1, from_=1, to=10, textvariable=dup_max_var,
            width=3, justify="center",
            bg=c("bg_field"), fg=c("text"), buttonbackground=c("bg_head"),
            insertbackground=c("text"), relief="flat", highlightthickness=1,
            highlightbackground=c("line"), highlightcolor=c("primary"), font=(FONTS["main"][0], 10),
        ).pack(side="left", padx=(2, 4))
        ctk.CTkLabel(
            dup_row1, text="comments per bug", font=FONTS["small"],
        ).pack(side="left")
        dup_row2 = ctk.CTkFrame(dup_options_frame, fg_color="transparent")
        dup_row2.pack(fill="x", pady=(3, 0))
        ctk.CTkLabel(dup_row2, text="Comment prefix text:", font=FONTS["small"]).pack(side="left", padx=(5, 4))
        ctk.CTkEntry(dup_row2, textvariable=dup_prefix_var, font=FONTS["small"], width=260).pack(side="left")

        list_scroll = ctk.CTkScrollableFrame(left, fg_color="transparent")
        list_scroll.pack(fill="both", expand=True, padx=6, pady=(0, 8))

        right = card(content, width=440)
        right.pack(side="right", fill="both")
        right.pack_propagate(False)

        card_title(right, "Bug preview").pack(fill="x", padx=14, pady=(12, 4))
        preview_title_var = tk.StringVar(value="")
        ctk.CTkLabel(right, textvariable=preview_title_var, font=FONTS["small"], text_color=COLORS["text_sub"],
                     wraplength=400, justify="left", anchor="w").pack(fill="x", padx=14, pady=(0, 4))

        att_sel_frame = ctk.CTkFrame(right, fg_color="transparent")
        att_sel_frame.pack(fill="x", padx=14, pady=(2, 2))
        row1 = ctk.CTkFrame(att_sel_frame, fg_color="transparent")
        row1.pack(fill="x", pady=1)

        def _on_att_check_changed():
            if active_row[0]:
                try:
                    idx = row_frames.index(active_row[0])
                    failure = failures_ref[idx]
                    if "include_attachments" not in failure:
                        failure["include_attachments"] = {}
                    failure["include_attachments"]["send"]               = inc_send_var.get()
                    failure["include_attachments"]["include_assertions"] = inc_assertions_var.get()
                except ValueError:
                    pass

        def _apply_attachments_to_all():
            for f in failures_ref:
                if "include_attachments" not in f:
                    f["include_attachments"] = {}
                f["include_attachments"]["send"]               = inc_send_var.get()
                f["include_attachments"]["include_assertions"] = inc_assertions_var.get()

        inc_send_var       = tk.BooleanVar(value=True)
        inc_assertions_var = tk.BooleanVar(value=True)

        ctk.CTkLabel(row1, text="Include", font=FONTS["small"], text_color=COLORS["text_sub"]).pack(side="left", padx=(0, 5))
        ctk.CTkCheckBox(row1, text="Send",       variable=inc_send_var,       font=FONTS["small"], width=10, command=_on_att_check_changed).pack(side="left", padx=5)
        ctk.CTkCheckBox(row1, text="Assertions", variable=inc_assertions_var, font=FONTS["small"], width=10, command=_on_att_check_changed).pack(side="left", padx=5)
        button(row1, "Apply to all", _apply_attachments_to_all, "ghost", width=80, height=24, font=FONTS["small"]).pack(side="right", padx=(5, 0))

        ctk.CTkFrame(right, height=1, fg_color=COLORS["line"]).pack(fill="x", padx=14, pady=(4, 2))

        tab_view = ctk.CTkTabview(right, fg_color=COLORS["bg_card"], segmented_button_selected_color=COLORS["primary"],
                                  segmented_button_selected_hover_color=COLORS["primary_hover"])
        tab_view.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        for t in ["Send", "Assertions"]:
            tab_view.add(t)

        no_sel_lbl = ctk.CTkLabel(right, text="← Click a case\nto preview the bug", font=FONTS["main"], text_color=COLORS["text_sub"], justify="center")
        no_sel_lbl.place(relx=0.5, rely=0.55, anchor="center")

        def _make_tab_txt(tab_name):
            frame = tab_view.tab(tab_name)
            txt = tk.Text(frame, wrap="word", state="disabled")
            style_text_widget(txt)
            txt.configure(font=(FONTS["code"][0], 10))
            sc = ttk.Scrollbar(frame, command=txt.yview)
            txt.configure(yscrollcommand=sc.set)
            sc.pack(side="right", fill="y")
            txt.pack(side="left", fill="both", expand=True)
            return txt

        txt_send       = _make_tab_txt("Send")
        txt_assertions = _make_tab_txt("Assertions")

        def _fill(widget, content):
            widget.configure(state="normal")
            widget.delete("1.0", tk.END)
            widget.insert("1.0", content if content else "(no content)")
            widget.configure(state="disabled")

        def _show_preview(failure):
            no_sel_lbl.place_forget()
            atts = failure["attachments"]
            preview_title_var.set(f"Title: {failure['test_case_name']}\nRule ID: {failure['rule_id']}")
            _fill(txt_send, atts.get("send", ""))
            _ASSERT_LABELS = [
                ("assert_2ffe8e", "Check Against Transaction (Not Found)"),
                ("assert_8b450b", "Check Against Transaction (Found)"),
                ("assert_d43b5a", "Transaction FileID Found"),
                ("assert_568d49", "Check Error Message"),
                ("assert_c67011", "Compare Template & Downloaded File"),
                ("assert_c67045", "Check Set Downloaded"),
                ("assert_c67048", "Check Error Code"),
                ("assert_c63496", "Reconciliation Check"),
                ("assert_e4c52a", "Element Value Verification"),
                ("assert_f41a3b", "File Found Check"),
                ("assert_f17d8e", "File Not Found Check"),
            ]
            parts = []
            for key, label in _ASSERT_LABELS:
                att_text = atts.get(key, "")
                if att_text:
                    parts.append(f"{'='*60}\n{label}\n{'='*60}\n{att_text}")
            _fill(txt_assertions, "\n\n".join(parts))
            inc = failure.get("include_attachments", {})
            inc_send_var.set(inc.get("send", True))
            inc_assertions_var.set(inc.get("include_assertions", True))

        bot = ctk.CTkFrame(dialog, fg_color="transparent")
        bot.pack(fill="x", padx=16, pady=(4, 14))

        def on_cancel():
            cancelled[0] = True
            dialog.destroy()

        tags_var = tk.StringVar(value="")
        check_existing_var = tk.BooleanVar(value=True)

        # Fingerprint criteria BooleanVars
        fp_use_transaction_type = tk.BooleanVar(value=True)
        fp_use_rule_id          = tk.BooleanVar(value=True)
        fp_use_scenario_type    = tk.BooleanVar(value=True)
        fp_use_object           = tk.BooleanVar(value=True)
        fp_use_element          = tk.BooleanVar(value=True)
        fp_use_failure_reason   = tk.BooleanVar(value=True)
        fp_use_error_text       = tk.BooleanVar(value=False)
        fp_use_bug_title        = tk.BooleanVar(value=False)
        unique_only_active      = [False]

        def _fingerprint(failure):
            tags = [t.lower() for t in failure.get("all_tags", [])]
            parts = []
            for prefix, var in (
                ("transaction type - ", fp_use_transaction_type),
                ("ruleid - ",           fp_use_rule_id),
                ("scenario type - ",    fp_use_scenario_type),
                ("object - ",           fp_use_object),
                ("element - ",          fp_use_element),
            ):
                if var.get():
                    val = next((t for t in tags if t.startswith(prefix)), "")
                    parts.append(val)
            if fp_use_failure_reason.get():
                reasons = tuple(sorted(t for t in tags if t in target_tags))
                parts.append(str(reasons))
            if fp_use_error_text.get():
                parts.append(failure.get("error_text", ""))
            if fp_use_bug_title.get():
                parts.append(failure.get("test_case_name", ""))
            return tuple(parts)

        def _recompute_fingerprints(*_):
            if not failures_ref:
                return
            fp_groups.clear()
            for i, f in enumerate(failures_ref):
                fp = _fingerprint(f)
                fp_groups.setdefault(fp, []).append(i)
            distinct_bugs = len(fp_groups)
            scan_status_var.set(
                f"{len(failures_ref)} failure(s) found  |  {distinct_bugs} distinct bug(s)"
                f"  — use \"Unique Only\" to auto-select one per bug"
            )
            scan_lbl.configure(text_color=COLORS["success"])
            _rebuild_list(list(failures_ref))
            _select_unique_only()

        def on_report():
            custom_tags = [t.strip() for t in tags_var.get().split(",") if t.strip()]
            check_existing = check_existing_var.get()
            fp_criteria = {
                "transaction_type": fp_use_transaction_type.get(),
                "rule_id":          fp_use_rule_id.get(),
                "scenario_type":    fp_use_scenario_type.get(),
                "object":           fp_use_object.get(),
                "element":          fp_use_element.get(),
                "failure_reason":   fp_use_failure_reason.get(),
                "error_text":       fp_use_error_text.get(),
                "bug_title":        fp_use_bug_title.get(),
            }
            selected_pairs = [(i, failures_ref[i]) for i, v in enumerate(check_vars) if v.get()]
            selected = [f for _, f in selected_pairs]
            if dup_comments_var.get():
                try:
                    max_dup = min(10, max(1, int(dup_max_var.get())))
                except ValueError:
                    max_dup = 3
                for orig_idx, f in selected_pairs:
                    fp = _fingerprint(f)
                    group = fp_groups.get(fp, [orig_idx])
                    f["duplicate_comments"] = [
                        failures_ref[j] for j in group if j != orig_idx
                    ][:max_dup]
                    f["duplicate_comment_prefix"] = dup_prefix_var.get().strip()
            for f in selected:
                f["custom_tags"] = custom_tags
                f["check_existing"] = check_existing
                f["fp_criteria"] = fp_criteria
            result_ref[0] = selected
            dialog.destroy()

        ctk.CTkLabel(bot, text="Add tags", font=FONTS["main"], text_color=COLORS["text_sub"]).pack(side="left", padx=(0, 8))
        ctk.CTkEntry(bot, textvariable=tags_var, font=FONTS["main"], width=250, placeholder_text="comma separated, e.g. Sprint-1, Regression").pack(side="left")
        ctk.CTkCheckBox(bot, text="Check existing bugs", variable=check_existing_var, font=FONTS["main"]).pack(side="left", padx=18)

        ctk.CTkLabel(fp_frame, text="Unique by", width=90, anchor="w", font=FONTS["main"],
                     text_color=COLORS["text_sub"]).pack(side="left", pady=4)
        for _fp_var, _fp_lbl in [
            (fp_use_transaction_type, "Transaction Type"),
            (fp_use_rule_id,          "Rule ID"),
            (fp_use_scenario_type,    "Scenario Type"),
            (fp_use_object,           "Object"),
            (fp_use_element,          "Element"),
            (fp_use_failure_reason,   "Failure Reason"),
            (fp_use_error_text,       "Error Text"),
            (fp_use_bug_title,        "Bug Title"),
        ]:
            ctk.CTkCheckBox(fp_frame, text=_fp_lbl, variable=_fp_var, font=FONTS["small"], checkbox_width=18,
                            checkbox_height=18, command=_recompute_fingerprints).pack(side="left", padx=(0, 12), pady=4)

        report_btn = button(bot, "Report Selected (0)", on_report, "primary", state="disabled")
        report_btn.pack(side="right")
        button(bot, "Cancel", on_cancel, "secondary", width=100).pack(side="right", padx=(0, 8))

        def _update_count(*_):
            n = sum(1 for v in check_vars if v.get())
            count_lbl.configure(text=f"{n} case(s) selected")
            report_btn.configure(text=f"Report Selected ({n})", state="normal" if n > 0 else "disabled")

        def _rebuild_list(failures):
            for w in list_scroll.winfo_children():
                w.destroy()
            check_vars.clear()
            row_frames.clear()
            failures_ref.clear()
            failures_ref.extend(failures)
            active_row[0] = None
            no_sel_lbl.place(relx=0.5, rely=0.55, anchor="center")
            preview_title_var.set("")
            for tw in (txt_send, txt_assertions):
                _fill(tw, "")
            if not failures:
                ctk.CTkLabel(list_scroll, text="No failures found for this tag.", font=FONTS["main"], text_color=COLORS["text_sub"]).pack(pady=20)
                count_lbl.configure(text="0 cases selected")
                report_btn.configure(text="Report Selected (0)", state="disabled")
                return
            for i, failure in enumerate(failures):
                var = tk.BooleanVar(value=True)
                var.trace_add("write", _update_count)
                check_vars.append(var)
                base_color = COLORS["bg_card"] if i % 2 == 0 else COLORS["bg_head"]
                row = ctk.CTkFrame(list_scroll, fg_color=base_color, corner_radius=4)
                row.pack(fill="x", pady=1, padx=2)
                row_frames.append(row)
                ctk.CTkCheckBox(row, text="", variable=var, width=24).pack(side="left", padx=(6, 2), pady=4)
                lbl = ctk.CTkLabel(row, text=f"[{failure['rule_id']}]  {failure['test_case_name']}", anchor="w", font=FONTS["main"], wraplength=270)
                lbl.pack(side="left", padx=(2, 8), pady=4, fill="x", expand=True)
                def _on_click(ev=None, f=failure, r=row, idx=i):
                    if active_row[0] and active_row[0] is not r:
                        prev = active_row[0]
                        try:
                            pi = row_frames.index(prev)
                            prev.configure(fg_color=COLORS["bg_card"] if pi % 2 == 0 else COLORS["bg_head"])
                        except ValueError:
                            pass
                    active_row[0] = r
                    r.configure(fg_color=COLORS["primary_soft"])
                    _show_preview(f)
                row.bind("<Button-1>", _on_click)
                lbl.bind("<Button-1>", _on_click)
            _update_count()

        def _on_tag_changed(*_):
            tag = selected_tag_var.get()
            if not tag:
                return
            scan_status_var.set("Scanning…")
            scan_lbl.configure(text_color=COLORS["info"])
            dialog.update_idletasks()

            def _do_scan():
                try:
                    found = scan_assertion_failures_by_tag(allure_dir, tag, report_tags)
                    try:
                        dialog.after(0, lambda: _on_done(found))
                    except tk.TclError:
                        pass
                except Exception as exc:
                    try:
                        dialog.after(0, lambda: _on_err(str(exc)))
                    except tk.TclError:
                        pass

            def _on_done(found):
                for f in found:
                    if "include_attachments" not in f:
                        f["include_attachments"] = {"send": True, "include_assertions": True}
                n = len(found)
                fp_groups.clear()
                for i, f in enumerate(found):
                    fp = _fingerprint(f)
                    fp_groups.setdefault(fp, []).append(i)
                distinct_bugs = len(fp_groups)
                if n:
                    scan_status_var.set(f"{n} failure(s) found  |  {distinct_bugs} distinct bug(s)  — use \"Unique Only\" to auto-select one per bug")
                else:
                    scan_status_var.set("No failures found")
                scan_lbl.configure(text_color=COLORS["success"] if n else COLORS["warning"])
                _rebuild_list(found)

            def _on_err(err):
                scan_status_var.set(f"Error: {err}")
                scan_lbl.configure(text_color=COLORS["danger"])

            threading.Thread(target=_do_scan, daemon=True).start()

        selected_tag_var.trace_add("write", _on_tag_changed)
        dialog.protocol("WM_DELETE_WINDOW", on_cancel)
        self.frame.wait_window(dialog)

        if cancelled[0]:
            return None
        return result_ref[0]

    def _create_ado_bugs(self, creds, failures, target_tags=None):
        """Create ADO bugs for every selected failure and show a progress dialog."""
        dialog = ctk.CTkToplevel(self.frame)
        dialog.title("Reporting Bugs to Azure DevOps")
        dialog.geometry("620x450")
        dialog.resizable(True, True)
        dialog.transient(self.frame)
        dialog.grab_set()

        page_header(dialog, "Creating Bugs in Azure DevOps...").pack(fill="x", padx=20, pady=(16, 10))
        progress_var = tk.DoubleVar()
        progress_bar = ctk.CTkProgressBar(dialog, variable=progress_var, height=8)
        progress_bar.pack(fill="x", padx=20, pady=(0, 6))
        progress_bar.set(0)
        status_lbl = ctk.CTkLabel(dialog, text="Starting...", font=FONTS["small"], text_color=COLORS["text_sub"], anchor="w")
        status_lbl.pack(fill="x", padx=20, pady=(0, 6))
        log_box = tk.Text(dialog, height=15, state="disabled")
        style_text_widget(log_box)
        log_box.configure(font=(FONTS["code"][0], 10))
        log_box.pack(fill="both", expand=True, padx=20, pady=5)
        log_box.tag_config("ok",    foreground=c("success"))
        log_box.tag_config("error", foreground=c("danger"))
        log_box.tag_config("info",  foreground=c("info"))
        close_btn = button(dialog, "Close", dialog.destroy, "secondary", width=100, state="disabled")
        close_btn.pack(anchor="e", padx=20, pady=(6, 14))

        def log(text, tag="info"):
            log_box.configure(state="normal")
            log_box.insert(tk.END, text + "\n", tag)
            log_box.see(tk.END)
            log_box.configure(state="disabled")
            dialog.update_idletasks()

        def run_reporting():
            total   = len(failures)
            success = 0
            errors  = 0
            skipped = 0
            for i, failure in enumerate(failures):
                failure["priority"] = creds.get("priority") or None
                failure["severity"] = creds.get("severity") or None
                failure["assignee"] = creds.get("assignee") or None
                tc_name = failure["test_case_name"]
                status_lbl.configure(text=f"Reporting {i+1}/{total}: {tc_name[:60]}...")
                log(f"[{i+1}/{total}] Processing: {tc_name}", "info")
                try:
                    skip = False
                    if failure.get("check_existing"):
                        log("  Searching for existing bugs in ADO...", "info")
                        exists, skip_msg = check_existing_bug(
                            url=creds["url"], project=creds["project"],
                            pat=creds["pat"], failure=failure, target_tags=target_tags,
                            fp_criteria=failure.get("fp_criteria"))
                        if exists:
                            log(f"  ⏭ {skip_msg}", "ok")
                            skipped += 1
                            skip = True
                    if not skip:
                        log("  Creating bug...", "info")
                        ok, msg, wi_id = create_ado_bug(
                            url=creds["url"], project=creds["project"],
                            pat=creds["pat"], pbi_id=creds["pbi_id"], failure=failure)
                        if ok:
                            success += 1
                            log(f"  ✔ {msg}", "ok")
                            dup_failures = failure.get("duplicate_comments", [])
                            dup_prefix = failure.get("duplicate_comment_prefix", "")
                            for k, dup in enumerate(dup_failures):
                                try:
                                    c_ok, c_msg = add_failure_comment(
                                        url=creds["url"],
                                        project=creds["project"],
                                        pat=creds["pat"],
                                        work_item_id=wi_id,
                                        failure=dup,
                                        prefix_text=dup_prefix,
                                    )
                                    if c_ok:
                                        log(f"    💬 Duplicate {k+1}/{len(dup_failures)}: comment added", "ok")
                                    else:
                                        log(f"    ⚠ Duplicate {k+1} comment failed: {c_msg}", "error")
                                except Exception as ce:
                                    log(f"    ⚠ Duplicate {k+1} comment error: {ce}", "error")
                        else:
                            errors += 1
                            log(f"  ✘ {msg}", "error")
                except Exception as e:
                    errors += 1
                    log(f"  ✘ Unexpected error: {e}", "error")
                progress_var.set((i + 1) / total)
                dialog.update_idletasks()
            status_lbl.configure(text=f"Done — {success} created, {skipped} skipped, {errors} error(s).")
            log(f"\n═══ Finished: {success} created, {skipped} skipped, {errors} errors. ═══", "ok" if errors == 0 else "error")
            close_btn.configure(state="normal")
            self.status_var.set(f"ADO Reporting complete: {success} created, {skipped} skipped.")

        threading.Thread(target=run_reporting, daemon=True).start()
        dialog.protocol("WM_DELETE_WINDOW", lambda: None)
        self.frame.wait_window(dialog)

    # ──────────────────────────────────────────────────────────────────────────
    # Azure DevOps Update QA Bugs
    # ──────────────────────────────────────────────────────────────────────────

    def show_update_bugs_dialog(self):
        """Entry point for the 'Update QA Bugs' flow: match config → credentials → run."""
        allure_dir = self.allure_results_dir.get() if hasattr(self, 'allure_results_dir') else "allure-results"
        if not Path(allure_dir).exists():
            messagebox.showerror("Error", f"Allure results directory not found:\n{allure_dir}")
            return
        test_cases = scan_all_assertion_results(allure_dir)
        if not test_cases:
            messagebox.showinfo("No Results", "No test case results found in the allure-results directory.")
            return
        match_fields = self._show_bug_match_config_dialog()
        if match_fields is None:
            self.status_var.set("Ready")
            return
        creds = self._show_ado_connection_dialog()
        if creds is None:
            self.status_var.set("Ready")
            return
        self._run_update_bugs(creds, test_cases, match_fields)

    def _show_bug_match_config_dialog(self):
        """Checkboxes for which fields to use when matching bugs. Returns a set of field keys or None."""
        result_ref = [None]

        dialog = ctk.CTkToplevel(self.frame)
        dialog.title("Bug Match Configuration")
        dialog.geometry("460x600")
        dialog.resizable(False, False)
        dialog.transient(self.frame)
        dialog.grab_set()

        page_header(dialog, "Match bugs using",
                    "Select the fields to use when searching for a matching 'Ready for QA' bug in ADO for each test case.",
                    wraplength=410).pack(fill="x", padx=20, pady=(16, 10))

        fields = [
            ("transaction_type", "Transaction Type"),
            ("rule_id",          "Rule ID"),
            ("scenario_type",    "Scenario Type"),
            ("object",           "Object"),
            ("element",          "Element"),
            ("failure_tag",      "Failure Tag"),
            ("bug_title",        "Bug Title"),
        ]
        tooltips = {
            "failure_tag": (
                "Matches the ADO bug by the failure type tag on the test case.\n"
                "e.g. \"System 2 Failure\", \"System 1 Failure\",\n"
                "     \"System 2 Error Text Failure\", \"Dual System Error\"\n\n"
                "Note: this condition is automatically skipped for passed test\n"
                "cases since they carry no failure tag."
            ),
            "bug_title": (
                "Matches the ADO bug title exactly against the test case name.\n"
                "Bug titles are stored in the format:\n"
                "  \"Test Case: {Transaction Type} - {Description}\"\n"
                "e.g. \"Test Case: Get New Transactions - Verify Person Register ACK appears\""
            ),
        }

        vars_ = {}
        checks_frame = card(dialog)
        checks_frame.pack(fill="x", padx=20, pady=(0, 10))
        section_label(checks_frame, "Fields").pack(fill="x", padx=18, pady=(12, 4))
        for key, label in fields:
            var = tk.BooleanVar(value=True)
            vars_[key] = var
            cb = ctk.CTkCheckBox(checks_frame, text=label, variable=var, font=FONTS["main"])
            cb.pack(anchor="w", padx=18, pady=(4, 14) if key == fields[-1][0] else 4)
            if key in tooltips:
                ToolTip(cb, tooltips[key])

        # Dynamic description label
        section_label(dialog, "Matching logic").pack(fill="x", padx=22, pady=(2, 2))
        desc_label = ctk.CTkLabel(
            dialog,
            text="",
            font=FONTS["small"],
            wraplength=410,
            justify="left",
            anchor="w",
            text_color=COLORS["text"],
        )
        desc_label.pack(fill="x", padx=22, anchor="w")

        def build_description():
            selected = {k for k, v in vars_.items() if v.get()}
            if not selected:
                return "No fields selected — no bugs will match."
            criteria = []
            for key, _ in fields:
                if key not in selected:
                    continue
                if key == "transaction_type":
                    criteria.append("Transaction Type tag matches")
                elif key == "rule_id":
                    criteria.append("Rule ID tag matches")
                elif key == "scenario_type":
                    criteria.append("Scenario Type tag matches")
                elif key == "object":
                    criteria.append("Object tag matches")
                elif key == "element":
                    criteria.append("Element tag matches")
                elif key == "failure_tag":
                    criteria.append("Failure Tag matches (skipped for passed tests)")
                elif key == "bug_title":
                    criteria.append("bug title = test case name (case-insensitive)")
            if len(criteria) == 1:
                joined = criteria[0]
            elif len(criteria) == 2:
                joined = f"{criteria[0]} AND {criteria[1]}"
            else:
                joined = ", ".join(criteria[:-1]) + f", and {criteria[-1]}"
            return f"A bug matches a test case when: {joined}."

        def update_description(*_):
            desc_label.configure(text=build_description())

        for var in vars_.values():
            var.trace_add("write", update_description)

        update_description()

        def on_confirm():
            selected = {k for k, v in vars_.items() if v.get()}
            if not selected:
                messagebox.showwarning("No Fields Selected", "Select at least one field to match on.", parent=dialog)
                return
            result_ref[0] = selected
            dialog.destroy()

        def on_cancel():
            dialog.destroy()

        btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_frame.pack(side="bottom", fill="x", padx=20, pady=(10, 14))
        button(btn_frame, "Continue", on_confirm, "primary", width=110).pack(side="right")
        button(btn_frame, "Cancel", on_cancel, "secondary", width=100).pack(side="right", padx=(0, 8))

        self.frame.wait_window(dialog)
        return result_ref[0]

    def _show_ado_connection_dialog(self):
        """Lightweight ADO connection dialog (URL, PAT, project — no PBI). Returns dict or None."""
        result = {}
        cancelled = [False]

        dialog = ctk.CTkToplevel(self.frame)
        dialog.title("Azure DevOps Connection")
        dialog.geometry("580x440")
        dialog.resizable(False, False)
        dialog.transient(self.frame)
        dialog.grab_set()

        page_header(dialog, "Azure DevOps connection").pack(fill="x", padx=20, pady=(16, 12))

        url_var     = tk.StringVar(value="https://devops.malaffi.ae/ADHDS")
        pat_var     = tk.StringVar()
        project_var = tk.StringVar()

        def field_row(parent, label, pady=(0, 8)):
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x", padx=18, pady=pady)
            ctk.CTkLabel(row, text=label, width=90, anchor="w", font=FONTS["main"],
                         text_color=COLORS["text_sub"]).pack(side="left")
            return row

        step1_frame = card(dialog)
        step1_frame.pack(fill="x", padx=20, pady=(0, 10))
        card_title(step1_frame, "1. Server details").pack(fill="x", padx=18, pady=(12, 8))

        row1 = field_row(step1_frame, "ADO URL")
        ctk.CTkEntry(row1, textvariable=url_var, width=360, placeholder_text="e.g. http://server/tfs/DefaultCollection", font=FONTS["main"]).pack(side="left", fill="x", expand=True)

        row2 = field_row(step1_frame, "PAT")
        ctk.CTkEntry(row2, textvariable=pat_var, width=200, show="*", font=FONTS["main"]).pack(side="left")

        btn_connect_row = ctk.CTkFrame(step1_frame, fg_color="transparent")
        btn_connect_row.pack(fill="x", padx=(108, 18), pady=(0, 12))
        btn_connect = button(btn_connect_row, "Test connection", None, "secondary", width=130)
        btn_connect.pack(side="left")

        status_label = ctk.CTkLabel(btn_connect_row, text="", text_color=COLORS["info"], font=FONTS["small"],
                                    anchor="w", justify="left", wraplength=300)
        status_label.pack(side="left", padx=(12, 0), fill="x", expand=True)

        step2_frame = card(dialog)
        step2_frame.pack(fill="x", padx=20, pady=(0, 10))
        card_title(step2_frame, "2. Project").pack(fill="x", padx=18, pady=(12, 8))

        row3 = field_row(step2_frame, "Project", pady=(0, 14))
        proj_combo = ctk.CTkOptionMenu(row3, variable=project_var, values=["Select a project"], width=250, font=FONTS["main"], state="disabled")
        proj_combo.pack(side="left")

        btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_frame.pack(fill="x", padx=20, pady=(6, 14))
        btn_start = button(btn_frame, "Continue", None, "primary", width=110, state="disabled")
        btn_start.pack(side="right")
        btn_cancel = button(btn_frame, "Cancel", None, "secondary", width=100)
        btn_cancel.pack(side="right", padx=(0, 8))

        def on_test_connection():
            u, pat = url_var.get().strip(), pat_var.get().strip()
            if not u:
                status_label.configure(text="Please provide the ADO URL.", text_color=COLORS["danger"])
                return
            status_label.configure(text="Testing connection...", text_color=COLORS["info"])
            dialog.update_idletasks()
            def do_test():
                ok, msg, projs = test_ado_connection(u, pat)
                def do_update():
                    if ok:
                        status_label.configure(text=msg, text_color=COLORS["success"])
                        if projs:
                            proj_combo.configure(values=projs, state="normal")
                            project_var.set(projs[0])
                            btn_start.configure(state="normal")
                    else:
                        status_label.configure(text=msg, text_color=COLORS["danger"])
                try: dialog.after(0, do_update)
                except: pass
            threading.Thread(target=do_test, daemon=True).start()

        def on_start():
            result["url"]     = url_var.get().strip()
            result["pat"]     = pat_var.get().strip()
            result["project"] = project_var.get().strip()
            dialog.destroy()

        def on_cancel_cmd():
            cancelled[0] = True
            dialog.destroy()

        btn_connect.configure(command=on_test_connection)
        btn_start.configure(command=on_start)
        btn_cancel.configure(command=on_cancel_cmd)
        dialog.protocol("WM_DELETE_WINDOW", on_cancel_cmd)
        self.frame.wait_window(dialog)

        if cancelled[0] or not result:
            return None
        return result

    def _run_update_bugs(self, creds, test_cases, match_fields=None):
        """For each test case, find its 'Ready for QA' bug and close or reopen it."""
        dialog = ctk.CTkToplevel(self.frame)
        dialog.title("Updating QA Bugs in Azure DevOps")
        dialog.geometry("650x480")
        dialog.resizable(True, True)
        dialog.transient(self.frame)
        dialog.grab_set()

        page_header(dialog, "Updating 'Ready for QA' Bugs...").pack(fill="x", padx=20, pady=(16, 10))
        progress_var = tk.DoubleVar()
        progress_bar = ctk.CTkProgressBar(dialog, variable=progress_var, height=8)
        progress_bar.pack(fill="x", padx=20, pady=(0, 6))
        progress_bar.set(0)
        status_lbl = ctk.CTkLabel(dialog, text="Starting...", font=FONTS["small"], text_color=COLORS["text_sub"], anchor="w")
        status_lbl.pack(fill="x", padx=20, pady=(0, 6))
        log_box = tk.Text(dialog, height=15, state="disabled")
        style_text_widget(log_box)
        log_box.configure(font=(FONTS["code"][0], 10))
        log_box.pack(fill="both", expand=True, padx=20, pady=5)
        log_box.tag_config("ok",      foreground=c("success"))
        log_box.tag_config("error",   foreground=c("danger"))
        log_box.tag_config("info",    foreground=c("info"))
        log_box.tag_config("skipped", foreground=c("text_sub"))
        close_btn = button(dialog, "Close", dialog.destroy, "secondary", width=100, state="disabled")
        close_btn.pack(anchor="e", padx=20, pady=(6, 14))

        def log(text, tag="info"):
            log_box.configure(state="normal")
            log_box.insert(tk.END, text + "\n", tag)
            log_box.see(tk.END)
            log_box.configure(state="disabled")
            dialog.update_idletasks()

        def run():
            log("Fetching all 'Ready for QA' bugs from ADO...", "info")
            status_lbl.configure(text="Fetching 'Ready for QA' bugs from ADO...")
            dialog.update_idletasks()

            bugs, fetch_err = get_all_ready_for_qa_bugs(
                url=creds["url"], project=creds["project"], pat=creds["pat"]
            )

            if fetch_err:
                log(f"✘ Failed to fetch bugs: {fetch_err}", "error")
                close_btn.configure(state="normal")
                return

            if not bugs:
                log("No 'Ready for QA' bugs found in ADO.", "skipped")
                close_btn.configure(state="normal")
                return

            log(f"Found {len(bugs)} 'Ready for QA' bug(s). Matching against {len(test_cases)} executed test cases...", "info")

            total    = len(bugs)
            closed   = 0
            reopened = 0
            skipped  = 0
            errors   = 0

            for i, bug in enumerate(bugs):
                wi_id = bug["id"]
                title = bug["title"]
                status_lbl.configure(text=f"Processing {i+1}/{total}: Bug #{wi_id}...")
                log(f"[{i+1}/{total}] Bug #{wi_id}: {title[:60]}", "info")
                try:
                    tc = match_bug_to_test_case(bug, test_cases, match_fields)

                    if tc is None:
                        log("  ⏭ No matching executed test case found", "skipped")
                        skipped += 1
                        progress_var.set((i + 1) / total)
                        dialog.update_idletasks()
                        continue

                    tc_name = tc["test_case_name"]
                    status  = tc["status"]
                    log(f"  Matched: {tc_name}  [{status}]", "info")

                    new_state = "Ready for Release" if tc.get("qa_outcome") == "close" else "Reopened"
                    ok, msg = update_bug_for_qa_result(
                        url=creds["url"], project=creds["project"],
                        pat=creds["pat"], work_item_id=wi_id,
                        test_case=tc, new_state=new_state)
                    if ok:
                        if new_state == "Ready for Release":
                            closed += 1
                        else:
                            reopened += 1
                        log(f"  ✔ {msg}", "ok")
                    else:
                        errors += 1
                        log(f"  ✘ {msg}", "error")
                except Exception as e:
                    errors += 1
                    log(f"  ✘ Unexpected error: {e}", "error")
                progress_var.set((i + 1) / total)
                dialog.update_idletasks()

            summary = f"Done — {closed} closed, {reopened} reopened, {skipped} skipped (no matching test case), {errors} error(s)."
            status_lbl.configure(text=summary)
            log(f"\n═══ {summary} ═══", "ok" if errors == 0 else "error")
            close_btn.configure(state="normal")
            self.status_var.set(f"QA bug update complete: {closed} closed, {reopened} reopened.")

        threading.Thread(target=run, daemon=True).start()
        dialog.protocol("WM_DELETE_WINDOW", lambda: None)
        self.frame.wait_window(dialog)

    def show_was_ever_reported_dialog(self):
        """Entry point for 'Was Ever Reported': match config → credentials → run."""
        allure_dir = self.allure_results_dir.get() if hasattr(self, 'allure_results_dir') else "allure-results"
        if not Path(allure_dir).exists():
            messagebox.showerror("Error", f"Allure results directory not found:\n{allure_dir}")
            return
        test_cases = scan_all_results(allure_dir)
        if not test_cases:
            messagebox.showinfo("No Results", "No test case results found in the allure-results directory.")
            return
        match_fields = self._show_bug_match_config_dialog()
        if match_fields is None:
            self.status_var.set("Ready")
            return
        creds = self._show_ado_connection_dialog()
        if creds is None:
            self.status_var.set("Ready")
            return
        self._run_was_ever_reported(creds, test_cases, match_fields)

    def _run_was_ever_reported(self, creds, test_cases, match_fields=None):
        """For each Closed bug that matches a test case in the current run and has no
        matching 'Ready for QA' bug, report it as 'was ever reported'."""
        dialog = ctk.CTkToplevel(self.frame)
        dialog.title("Was Ever Reported — Azure DevOps")
        dialog.geometry("650x520")
        dialog.resizable(True, True)
        dialog.transient(self.frame)
        dialog.grab_set()

        page_header(dialog, "Was Ever Reported").pack(fill="x", padx=20, pady=(16, 10))
        progress_var = tk.DoubleVar()
        progress_bar = ctk.CTkProgressBar(dialog, variable=progress_var, height=8)
        progress_bar.pack(fill="x", padx=20, pady=(0, 6))
        progress_bar.set(0)
        status_lbl = ctk.CTkLabel(dialog, text="Starting...", font=FONTS["small"], text_color=COLORS["text_sub"], anchor="w")
        status_lbl.pack(fill="x", padx=20, pady=(0, 6))
        log_box = tk.Text(dialog, height=15, state="disabled")
        style_text_widget(log_box)
        log_box.configure(font=(FONTS["code"][0], 10))
        log_box.pack(fill="both", expand=True, padx=20, pady=5)
        log_box.tag_config("ok",      foreground=c("success"))
        log_box.tag_config("error",   foreground=c("danger"))
        log_box.tag_config("info",    foreground=c("info"))
        log_box.tag_config("skipped", foreground=c("text_sub"))

        btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_frame.pack(fill="x", padx=20, pady=(6, 14))

        # matches keyed by test_case_name: {tc, bugs: []}
        matches_by_tc = {}

        def export_to_excel():
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment
            save_path = filedialog.asksaveasfilename(
                title="Save Was Ever Reported",
                defaultextension=".xlsx",
                filetypes=[("Excel files", "*.xlsx")],
                initialfile="was_ever_reported.xlsx",
            )
            if not save_path:
                return
            try:
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = "Was Ever Reported"

                headers = ["Test Case Name", "All Tags", "Closed Bug IDs", "Closed Bug Titles"]
                header_fill = PatternFill("solid", fgColor="1F4E79")
                header_font = Font(bold=True, color="FFFFFF")
                for col, h in enumerate(headers, 1):
                    cell = ws.cell(row=1, column=col, value=h)
                    cell.fill = header_fill
                    cell.font = header_font
                    cell.alignment = Alignment(wrap_text=True, vertical="center")

                for row_idx, (tc_name, entry) in enumerate(matches_by_tc.items(), 2):
                    tc      = entry["tc"]
                    bugs    = entry["bugs"]
                    all_tags_str   = "; ".join(tc.get("all_tags", []))
                    bug_ids_str    = ", ".join(f"#{b['id']}" for b in bugs)
                    bug_titles_str = " | ".join(b["title"] for b in bugs)

                    ws.cell(row=row_idx, column=1, value=tc_name)
                    ws.cell(row=row_idx, column=2, value=all_tags_str)
                    ws.cell(row=row_idx, column=3, value=bug_ids_str)
                    ws.cell(row=row_idx, column=4, value=bug_titles_str)
                    for col in range(1, 5):
                        ws.cell(row=row_idx, column=col).alignment = Alignment(wrap_text=True, vertical="top")

                ws.column_dimensions["A"].width = 55
                ws.column_dimensions["B"].width = 60
                ws.column_dimensions["C"].width = 20
                ws.column_dimensions["D"].width = 60

                wb.save(save_path)
                messagebox.showinfo("Exported", f"Report saved to:\n{save_path}", parent=dialog)
            except Exception as e:
                messagebox.showerror("Export Failed", str(e), parent=dialog)

        close_btn = button(btn_frame, "Close", dialog.destroy, "secondary", width=100, state="disabled")
        close_btn.pack(side="right")

        export_btn = button(btn_frame, "Export to Excel", export_to_excel, "primary", state="disabled")
        export_btn.pack(side="right", padx=(0, 8))

        def log(text, tag="info"):
            log_box.configure(state="normal")
            log_box.insert(tk.END, text + "\n", tag)
            log_box.see(tk.END)
            log_box.configure(state="disabled")
            dialog.update_idletasks()

        def run():
            log("Fetching all Closed bugs from ADO...", "info")
            status_lbl.configure(text="Fetching Closed bugs from ADO...")
            dialog.update_idletasks()

            closed_bugs, err1 = get_all_closed_bugs(
                url=creds["url"], project=creds["project"], pat=creds["pat"]
            )
            if err1:
                log(f"✘ Failed to fetch Closed bugs: {err1}", "error")
                close_btn.configure(state="normal")
                return

            if not closed_bugs:
                log("No Closed bugs found in ADO.", "skipped")
                close_btn.configure(state="normal")
                return

            log(f"Found {len(closed_bugs)} Closed bug(s). Fetching 'Ready for QA' bugs...", "info")
            status_lbl.configure(text="Fetching 'Ready for QA' bugs from ADO...")
            dialog.update_idletasks()

            rfqa_bugs, err2 = get_all_ready_for_qa_bugs(
                url=creds["url"], project=creds["project"], pat=creds["pat"]
            )
            if err2:
                log(f"✘ Failed to fetch 'Ready for QA' bugs: {err2}", "error")
                close_btn.configure(state="normal")
                return

            log(f"Found {len(rfqa_bugs)} 'Ready for QA' bug(s). Matching against {len(test_cases)} executed test cases...", "info")

            total    = len(closed_bugs)
            reported = 0
            skipped  = 0
            errors   = 0

            for i, bug in enumerate(closed_bugs):
                wi_id = bug["id"]
                title = bug["title"]
                status_lbl.configure(text=f"Processing {i+1}/{total}: Bug #{wi_id}...")
                try:
                    tc = match_bug_to_test_case(bug, test_cases, match_fields)

                    if tc is None:
                        skipped += 1
                        progress_var.set((i + 1) / total)
                        dialog.update_idletasks()
                        continue

                    has_rfqa = any(
                        match_bug_to_test_case(rfqa_bug, [tc], match_fields) is not None
                        for rfqa_bug in rfqa_bugs
                    )

                    if has_rfqa:
                        skipped += 1
                        progress_var.set((i + 1) / total)
                        dialog.update_idletasks()
                        continue

                    reported += 1
                    tc_name = tc["test_case_name"]
                    status  = tc["status"]
                    log(f"[{reported}] Bug #{wi_id}: {title[:60]}", "ok")
                    log(f"     Matched: {tc_name}  [{status}]", "info")

                    if tc_name not in matches_by_tc:
                        matches_by_tc[tc_name] = {"tc": tc, "bugs": []}
                    matches_by_tc[tc_name]["bugs"].append(bug)

                except Exception as e:
                    errors += 1
                    log(f"  ✘ Unexpected error on Bug #{wi_id}: {e}", "error")

                progress_var.set((i + 1) / total)
                dialog.update_idletasks()

            summary = (
                f"Done — {reported} was-ever-reported, "
                f"{skipped} skipped (no test case match or has RFQA bug), "
                f"{errors} error(s)."
            )
            status_lbl.configure(text=summary)
            log(f"\n═══ {summary} ═══", "ok" if errors == 0 else "error")
            if matches_by_tc:
                export_btn.configure(state="normal")
            close_btn.configure(state="normal")
            self.status_var.set(f"Was Ever Reported complete: {reported} found.")

        threading.Thread(target=run, daemon=True).start()
        dialog.protocol("WM_DELETE_WINDOW", lambda: None)
        self.frame.wait_window(dialog)

    def on_sheet_selected_optionmenu(self, selected):
        if selected:
            self.current_sheet = selected
            self.status_var.set(f"Sheet '{selected}' selected. Click Load to preview.")

    def on_execution_sequence_change(self, *args):
        # Step delay only applies between transactions of a Full Scenario chain
        enabled = self.execution_sequence.get() == "full_scenario"
        self.step_delay_entry.configure(state="normal" if enabled else "disabled")
        text_color = COLORS["text"] if enabled else COLORS["text_faint"]
        self.step_delay_label.configure(text_color=text_color)
        self.step_delay_unit_label.configure(text_color=text_color)

    def on_execution_mode_change(self):
        """Enable/disable 2.0 Target Environment options based on execution mode"""
        if self.execution_mode.get() == ExecutionMode.BOTH_SYSTEMS:  # System 2.0 selected
            self.new_env_seg.configure(state="normal")
        else:  # System legacy selected
            self.new_env_seg.configure(state="disabled")
        self._update_custom_url_state()

    def _uses_new_system(self):
        return self.execution_mode.get() == ExecutionMode.BOTH_SYSTEMS

    def _update_custom_url_state(self, *_):
        """Enable the custom URL box only when 2.0 is targeted and "Custom" is selected."""
        enabled = self._uses_new_system() and self.new_target_env.get() == "custom"
        self.new_target_url_entry.configure(state="normal" if enabled else "disabled")

    def _new_env_display(self):
        env = self.new_target_env.get()
        if env == "custom":
            return f"Custom ({self.new_target_url.get().strip() or 'no URL'})"
        return env.upper() if env == "uat" else env.title()

    def _custom_url_missing(self):
        """Warn and return True if a run would target a custom 2.0 URL that is blank or malformed."""
        if not (self._uses_new_system() and self.new_target_env.get() == "custom"):
            return False
        url = self.new_target_url.get().strip()
        if not url.lower().startswith(("http://", "https://")):
            messagebox.showwarning("Custom 2.0 URL",
                                   "Enter a custom 2.0 URL starting with http:// or https://")
            return True
        return False

    def on_rows_per_page_changed_optionmenu(self, choice):
        self.rows_per_page_var.set(choice)
        self.on_rows_per_page_changed()

    def browse_file(self):
        file_path = filedialog.askopenfilename(title="Select Excel File", filetypes=[("Excel files", "*.xlsx *.xls")])
        if file_path:
            self.file_path_var.set(file_path)
            self.all_sheets_data = {}
            self.detect_sheets()

    def detect_sheets(self):
        file_path = self.file_path_var.get()
        if not file_path: return
        try:
            self.sheet_names = self.excel_handler.get_sheet_names(file_path)
            if len(self.sheet_names) > 1:
                self.sheet_combo.configure(values=self.sheet_names)
                self.sheet_combo.set(self.sheet_names[0])
                self.current_sheet = self.sheet_names[0]
                self.sheet_frame.pack(fill="x", padx=18, pady=(0, 14), after=self.file_row)
                self.status_var.set(f"File has {len(self.sheet_names)} sheets. Select a sheet and click Load.")
            else:
                self.sheet_frame.pack_forget()
                self.sheet_combo.configure(values=[])
                self.current_sheet = self.sheet_names[0] if self.sheet_names else None
        except Exception as e:
            messagebox.showerror("Error", f"Failed to read file sheets: {str(e)}")

    def refresh_sheet(self):
        if self.current_sheet:
            self.load_sheet_data(self.current_sheet)

    def load_file(self):
        file_path = self.file_path_var.get()
        if not file_path:
            messagebox.showwarning("Warning", "Please select a file first")
            return
        if not self.sheet_names:
            self.detect_sheets()
        sheet_to_load = self.current_sheet if self.current_sheet else (self.sheet_names[0] if self.sheet_names else None)
        if sheet_to_load:
            self.load_sheet_data(sheet_to_load)
        else:
            messagebox.showerror("Error", "No sheets found in the Excel file")

    def show_execution_dialog(self):
        file_path = self.file_path_var.get()
        if not file_path or not self.sheet_names:
            messagebox.showwarning("Warning", "Please load a file first")
            return
        if self._custom_url_missing():
            return
        dialog = ctk.CTkToplevel(self.frame)
        dialog.title("Test Execution Options")
        dialog.geometry("580x780")
        dialog.transient(self.frame)
        dialog.grab_set()

        button_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        button_frame.pack(side="bottom", fill="x", padx=20, pady=(8, 14))

        main_container = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        main_container.pack(fill="both", expand=True, padx=12, pady=(14, 0))

        page_header(main_container, "Select sheets to test",
                    f"{os.path.basename(file_path)}  ·  {len(self.sheet_names)} sheet(s)").pack(fill="x", padx=4, pady=(0, 12))

        scope_var = tk.StringVar(value="current")

        # Placeholders for widgets referenced in on_scope_change
        case_listbox = None
        load_cases_btn = None

        def on_scope_change():
            if case_listbox and load_cases_btn:
                if scope_var.get() == "specific":
                    case_listbox.configure(state="normal")
                    load_cases_btn.configure(state="normal")
                else:
                    case_listbox.configure(state="disabled")
                    load_cases_btn.configure(state="disabled")

        def scope_card(text, value, hint):
            frame = card(main_container)
            frame.pack(fill="x", padx=4, pady=(0, 10))
            ctk.CTkRadioButton(frame, text=text, variable=scope_var, value=value, font=FONTS["main_bold"],
                               command=on_scope_change).pack(anchor="w", padx=16, pady=(12, 2))
            muted(frame, hint).pack(anchor="w", padx=46, pady=(0, 12))
            return frame

        current_frame = scope_card("Current sheet only", "current", f"Test only: {self.current_sheet}")
        all_frame = scope_card("All sheets in file", "all", f"Test all {len(self.sheet_names)} sheets")
        selected_frame = scope_card("Selected sheets", "selected", "Choose specific sheets below")

        listbox_frame = ctk.CTkFrame(selected_frame, fg_color="transparent", height=150)
        listbox_frame.pack(fill="both", expand=True, padx=16, pady=(0, 6))

        scrollbar = ttk.Scrollbar(listbox_frame)
        scrollbar.pack(side="right", fill="y")
        sheet_listbox = tk.Listbox(listbox_frame, selectmode=tk.MULTIPLE, yscrollcommand=scrollbar.set, height=8)
        style_text_widget(sheet_listbox, mono=False)
        sheet_listbox.configure(font=(FONTS["main"][0], 10), selectbackground=c("primary_soft"), selectforeground=c("text"))
        sheet_listbox.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=sheet_listbox.yview)

        for sheet in self.sheet_names:
            sheet_listbox.insert(tk.END, f"{sheet}")

        quick_btn_frame = ctk.CTkFrame(selected_frame, fg_color="transparent")
        quick_btn_frame.pack(fill="x", padx=16, pady=(0, 12))
        button(quick_btn_frame, "Select all", lambda: sheet_listbox.selection_set(0, tk.END), "secondary", width=90).pack(side="left", padx=(0, 6))
        button(quick_btn_frame, "Clear all", lambda: sheet_listbox.selection_clear(0, tk.END), "secondary", width=90).pack(side="left")

        # ── Specific Cases Option ──────────────────────────────────────────────
        specific_frame = scope_card("Specific cases", "specific", "Choose specific test cases below")

        # Frame for sheet selection for cases
        case_sheet_frame = ctk.CTkFrame(specific_frame, fg_color="transparent")
        case_sheet_frame.pack(fill="x", padx=16, pady=(0, 6))

        ctk.CTkLabel(case_sheet_frame, text="Load from", font=FONTS["main"], text_color=COLORS["text_sub"]).pack(side="left", padx=(0, 8))
        case_sheet_var = tk.StringVar(value=self.current_sheet if self.current_sheet else self.sheet_names[0])
        case_sheet_combo = ctk.CTkComboBox(case_sheet_frame, values=self.sheet_names, variable=case_sheet_var, width=150, font=FONTS["main"])
        case_sheet_combo.pack(side="left", padx=(0, 10))

        test_cases_data = {}

        def load_test_cases():
            selected_sheet = case_sheet_var.get()
            try:
                if selected_sheet not in self.all_sheets_data:
                    data = self.excel_handler.load_excel(file_path, sheet_name=selected_sheet)
                    self.all_sheets_data[selected_sheet] = data
                else:
                    data = self.all_sheets_data[selected_sheet]

                case_listbox.configure(state="normal")
                case_listbox.delete(0, tk.END)
                test_cases_data.clear()

                for row in data:
                    tc_id = row.get('TC ID', '')
                    if tc_id:
                        case_listbox.insert(tk.END, str(tc_id))
                        test_cases_data[str(tc_id)] = row

                case_count_label.configure(text=f"   {len(test_cases_data)} cases loaded from '{selected_sheet}'")
            except Exception as e:
                messagebox.showerror("Error", f"Failed to load test cases: {str(e)}", parent=dialog)

        load_cases_btn = button(case_sheet_frame, "Load cases", load_test_cases, "secondary", width=100)
        load_cases_btn.pack(side="left")

        case_count_label = ctk.CTkLabel(specific_frame, text="Click 'Load cases' to see available test cases", text_color=COLORS["text_sub"], font=FONTS["small"], anchor="w")
        case_count_label.pack(anchor="w", padx=16, pady=(0, 6))

        case_listbox_frame = ctk.CTkFrame(specific_frame, fg_color="transparent", height=150)
        case_listbox_frame.pack(fill="both", expand=True, padx=16, pady=(0, 6))

        case_scrollbar = ttk.Scrollbar(case_listbox_frame)
        case_scrollbar.pack(side="right", fill="y")
        case_listbox = tk.Listbox(case_listbox_frame, selectmode=tk.EXTENDED, yscrollcommand=case_scrollbar.set, height=8, state="disabled")
        style_text_widget(case_listbox, mono=False)
        case_listbox.configure(font=(FONTS["main"][0], 10), selectbackground=c("primary_soft"), selectforeground=c("text"),
                               disabledforeground=c("text_faint"))
        case_listbox.pack(side="left", fill="both", expand=True)
        case_scrollbar.config(command=case_listbox.yview)

        case_quick_btn_frame = ctk.CTkFrame(specific_frame, fg_color="transparent")
        case_quick_btn_frame.pack(fill="x", padx=16, pady=(0, 12))

        button(case_quick_btn_frame, "Select all", lambda: case_listbox.selection_set(0, tk.END), "secondary", width=90).pack(side="left", padx=(0, 6))
        button(case_quick_btn_frame, "Clear all", lambda: case_listbox.selection_clear(0, tk.END), "secondary", width=90).pack(side="left")

        def run():
            scope = scope_var.get()
            specific_cases = None
            if scope == "current":
                sheets_to_test = [self.current_sheet]
            elif scope == "all":
                sheets_to_test = self.sheet_names
            elif scope == "selected":
                selected_indices = sheet_listbox.curselection()
                if not selected_indices:
                    messagebox.showwarning("No Selection", "Please select at least one sheet", parent=dialog)
                    return
                sheets_to_test = [self.sheet_names[i] for i in selected_indices]
            elif scope == "specific":
                selected_indices = case_listbox.curselection()
                if not selected_indices:
                    messagebox.showwarning("No Selection", "Please select at least one test case", parent=dialog)
                    return
                specific_cases = [case_listbox.get(i) for i in selected_indices]
                sheets_to_test = [case_sheet_var.get()]
            else:
                sheets_to_test = [self.current_sheet]

            dialog.destroy()
            self.execute_tests(sheets_to_test, specific_cases=specific_cases)

        button(button_frame, "Run tests", run, "primary", width=120).pack(side="right")
        button(button_frame, "Cancel", dialog.destroy, "secondary", width=100).pack(side="right", padx=(0, 8))

    def execute_tests(self, sheets_to_test, specific_cases=None):
        file_path = self.file_path_var.get()
        for sheet in sheets_to_test:
            if sheet not in self.all_sheets_data:
                try:
                    data = self.excel_handler.load_excel(file_path, sheet_name=sheet)
                    self.all_sheets_data[sheet] = data
                except Exception as e:
                    messagebox.showerror("Error", f"Failed to load sheet '{sheet}': {str(e)}")
                    return

        # Count total (filtered if needed)
        if specific_cases:
            total_tests = sum(
                1 for sheet in sheets_to_test
                for row in self.all_sheets_data[sheet]
                if str(row.get('TC ID', '')) in specific_cases
            )
            confirm_msg = f"Ready to execute {total_tests} specific test case(s)?"
        else:
            total_tests = sum(len(self.all_sheets_data[sheet]) for sheet in sheets_to_test)
            confirm_msg = f"Ready to execute {total_tests} tests across {len(sheets_to_test)} sheets?"

        if not messagebox.askyesno("Confirm Execution", confirm_msg):
            return

        if messagebox.askyesno("Custom Report", "Do you want to generate a custom report?"):
            self.show_custom_report_dialog()
            if not self.generate_custom_report:
                return
        else:
            self.generate_custom_report = False
            self.custom_report_sheets = []

        self.status_var.set(f"Executing {total_tests} tests...")

        result, message = validate_assertion_excel(self.all_sheets_data)
        if result:
            if not message:
                self.run_allure_tests_only(file_path, ", ".join(sheets_to_test), specific_cases)
            else:
                messagebox.showwarning("Warning", f"Extra columns: {message}")
                self.run_allure_tests_only(file_path, ", ".join(sheets_to_test), specific_cases)
        else:
            messagebox.showerror("Error", f"Missing columns: {message}")

    def run_allure_tests_only(self, file_path, sheets_to_test, specific_cases=None):
        try:
            os.environ[EnvVar.SOAP_EXCEL_FILE] = file_path
            os.environ[EnvVar.EXCEL_FILE_TEST_SHEETS] = sheets_to_test
            os.environ[EnvVar.SOAP_EXECUTION_MODE] = self.execution_mode.get()
            os.environ[EnvVar.SOAP_EXECUTION_SEQUENCE] = self.execution_sequence.get()
            step_delay = 0.0
            if self.execution_sequence.get() == "full_scenario":
                try:
                    step_delay = max(0.0, float(self.step_delay_var.get() or "0"))
                except ValueError:
                    step_delay = 0.0
            os.environ[EnvVar.SOAP_STEP_DELAY] = str(step_delay)
            os.environ[EnvVar.TARGET_ENVIRONMENT] = "pte"
            os.environ[EnvVar.NEW_TARGET_ENVIRONMENT] = self.new_target_env.get()
            os.environ[EnvVar.NEW_TARGET_URL] = self.new_target_url.get()

            # Set specific cases filter if provided
            if specific_cases:
                os.environ[EnvVar.SPECIFIC_TEST_CASES] = ",".join(specific_cases)
            else:
                if EnvVar.SPECIFIC_TEST_CASES in os.environ:
                    del os.environ[EnvVar.SPECIFIC_TEST_CASES]

            # Clear Rule ID filter (not used in assertion tab)
            if EnvVar.SPECIFIC_RULE_IDS in os.environ:
                del os.environ[EnvVar.SPECIFIC_RULE_IDS]

            if self.use_specific_login.get():
                os.environ[EnvVar.USE_SPECIFIC_LOGIN] = "true"
                os.environ[EnvVar.PROVIDER_VALUE] = self.provider_value.get()
                os.environ[EnvVar.PAYER_VALUE] = self.payer_value.get()
                os.environ[EnvVar.TPA_VALUE] = self.tpa_value.get()
                os.environ[EnvVar.PHARMACY_VALUE] = self.pharmacy_value.get()
            else:
                for key in (EnvVar.USE_SPECIFIC_LOGIN, EnvVar.PROVIDER_VALUE, EnvVar.PAYER_VALUE, EnvVar.TPA_VALUE, EnvVar.PHARMACY_VALUE):
                    if key in os.environ:
                        del os.environ[key]

            if self.use_custom_disposition_flag.get():
                os.environ[EnvVar.CUSTOM_DISPOSITION_FLAG] = self.custom_disposition_flag_value.get()
            else:
                if EnvVar.CUSTOM_DISPOSITION_FLAG in os.environ:
                    del os.environ[EnvVar.CUSTOM_DISPOSITION_FLAG]

            allure_dir = self.allure_results_dir.get()
            self._clear_allure_results(allure_dir)
            os.environ[EnvVar.DEPENDENCY_STATE_FILE] = str(Path(allure_dir).resolve() / '_dep_state.json')

            if getattr(sys, 'frozen', False):
                project_root = Path(sys.executable).parent
                python_exe = project_root / "python_runtime" / "python.exe"
            else:
                current_file = Path(__file__).resolve()
                project_root = current_file.parent.parent
                python_exe = sys.executable

            wrapper_path = project_root / "utils" / "assertion_allure_wrapper.py"

            cmd = [str(python_exe), "-m", "pytest", str(wrapper_path), "--alluredir", allure_dir, "--tb=short", "-v"]

            if self.enable_parallel.get():
                worker_count = self.worker_count.get()
                if worker_count == "auto":
                    cmd.extend(["-n", "auto"])
                else:
                    cmd.extend(["-n", worker_count])

            def on_finished(stdout, stderr, result_code):
                # Runs on the Tk main thread — dialogs must never be opened from the worker thread.
                try:
                    if result_code == 0 or result_code == 1:
                        self.status_var.set("Allure tests completed successfully")
                        if self.generate_custom_report and self.custom_report_sheets:
                            try:
                                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                                default_name = f"custom_report_{timestamp}.xlsx"
                                report_path = filedialog.asksaveasfilename(
                                    title="Save Custom Report",
                                    defaultextension=".xlsx",
                                    initialfile=default_name,
                                    filetypes=[("Excel files", "*.xlsx")]
                                )
                                if report_path:
                                    os.environ[EnvVar.SOAP_EXECUTION_MODE] = ExecutionMode.SYSTEM1_ONLY
                                    generate_custom_combined_report(
                                        allure_dir,
                                        report_path,
                                        self.custom_report_sheets,
                                        assert_error_text_enabled=False
                                    )
                                    self.last_custom_report_path = report_path
                                    self.last_allure_dir = allure_dir
                                    messagebox.showinfo("Excel Generated", f"Custom report generated at:\n{report_path}")
                                else:
                                    self.status_var.set("Custom report generation cancelled")
                            except Exception as e:
                                show_error_details(self.frame, "Excel Error", "Failed to generate Custom Report:", e)
                    else:
                        self.status_var.set(f"Tests completed with issues (exit code: {result_code})")

                    self.show_pytest_output(stdout, stderr)
                except Exception as e:
                    on_error(e)

            def on_error(e):
                self.status_var.set(f"Failed to run Allure tests: {str(e)}")
                messagebox.showerror("Execution Error", str(e))

            def run_pytest():
                try:
                    self.current_process = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                        text=True, cwd=str(project_root), creationflags=subprocess.CREATE_NO_WINDOW
                    )
                    stdout, stderr = self.current_process.communicate()
                    result_code = self.current_process.returncode
                    self.frame.after(0, lambda: on_finished(stdout, stderr, result_code))
                except Exception as e:
                    self.frame.after(0, lambda e=e: on_error(e))
                finally:
                    self.current_process = None
                    self.testing_active = False

            thread = threading.Thread(target=run_pytest)
            thread.daemon = True
            thread.start()

        except Exception as e:
            messagebox.showerror("Error", f"Failed to start Allure tests: {str(e)}")

    def show_custom_report_dialog(self):
        """Configure sheets and columns for the custom Excel report."""
        # Assertion testing always tags failures as "System 1 Failure" only —
        # there is no System 2 or comparison logic — so always use system1_only.
        available_columns = get_available_rules_summary_columns(ExecutionMode.SYSTEM1_ONLY, assert_error_text_enabled=False)

        s1_name = "Legacy System"
        is_system1_mode = True

        default_criteria = [f'{s1_name} Failure']

        editing_config = [{'name': 'Rules Summary', 'columns': list(available_columns), 'criteria': default_criteria}]

        dialog = ctk.CTkToplevel(self.frame)
        dialog.title("Custom Report Configuration")
        dialog.geometry("800x700")
        dialog.minsize(700, 600)
        dialog.transient(self.frame)
        dialog.grab_set()
        dialog.resizable(True, True)

        btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_frame.pack(fill="x", side="bottom", padx=20, pady=(8, 14))

        main_scroll_container = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        main_scroll_container.pack(fill="both", expand=True, padx=12, pady=(14, 0))

        page_header(main_scroll_container, "Custom report",
                    "Choose the sheets of the Excel report, which failures each one monitors, and its columns.").pack(fill="x", padx=4, pady=(0, 12))

        # === Sheet management ===
        top_frame = card(main_scroll_container)
        top_frame.pack(fill="x", padx=4, pady=(0, 12))
        card_title(top_frame, "Report sheets").pack(fill="x", padx=18, pady=(12, 8))

        sheet_list_frame = ctk.CTkFrame(top_frame, fg_color="transparent")
        sheet_list_frame.pack(fill="x", padx=18, pady=(0, 14))

        sheet_listbox = tk.Listbox(sheet_list_frame, height=5, exportselection=False)
        style_text_widget(sheet_listbox, mono=False)
        sheet_listbox.configure(font=(FONTS["main"][0], 10), selectbackground=c("primary_soft"), selectforeground=c("text"))
        sheet_listbox.pack(side="left", fill="both", expand=True)

        sheet_controls = ctk.CTkFrame(sheet_list_frame, fg_color="transparent")
        sheet_controls.pack(side="right", fill="y", padx=(10, 0))

        # === Criteria + Columns ===
        bottom_frame = card(main_scroll_container)
        bottom_frame.pack(fill="both", expand=True, padx=4, pady=(0, 6))

        criteria_frame = ctk.CTkFrame(bottom_frame, fg_color="transparent")
        criteria_frame.pack(fill="both", expand=True, padx=18, pady=(12, 4))
        card_title(criteria_frame, "Monitoring criteria", "a row is included when any criterion matches (OR)").pack(fill="x", pady=(0, 4))

        all_criteria_names = [
            f'{s1_name} Failure',
            'Failed - No Failure Tag',
            'No Failure',
            'Default Statistics',
            'Transactions Default Statistics',
        ]

        _EXCLUSIVE_STATS = {'Default Statistics', 'Transactions Default Statistics'}
        self.criteria_vars = {name: tk.BooleanVar() for name in all_criteria_names}
        self._criteria_checkboxes = {}

        criteria_scroll_frame = ctk.CTkScrollableFrame(criteria_frame, height=120, fg_color="transparent")
        criteria_scroll_frame.pack(fill="both", expand=True, padx=5, pady=5)

        def get_current_sheet_idx_ref():
            sel = sheet_listbox.curselection()
            return sel[0] if sel else None

        def set_columns_locked(locked):
            state = "disabled" if locked else "normal"
            listbox_avail.configure(state=state)
            listbox_sel.configure(state=state)
            for btn in col_buttons:
                btn.configure(state=state)

        def on_criteria_change(name):
            idx = get_current_sheet_idx_ref()
            if idx is None:
                return
            sheet_conf = editing_config[idx]
            current = sheet_conf.get('criteria', [])

            if name in _EXCLUSIVE_STATS:
                if self.criteria_vars[name].get():
                    for other, var in self.criteria_vars.items():
                        if other != name:
                            var.set(False)
                            if other in current:
                                current.remove(other)
                        cb = self._criteria_checkboxes.get(other)
                        if cb:
                            cb.configure(state="disabled")
                    if name not in current:
                        current.append(name)
                    set_columns_locked(True)
                else:
                    for other, var in self.criteria_vars.items():
                        if other == name:
                            continue
                        cb = self._criteria_checkboxes.get(other)
                        if cb:
                            cb.configure(state="normal")
                    if name in current:
                        current.remove(name)
                    set_columns_locked(False)
            else:
                for stat_name in _EXCLUSIVE_STATS:
                    if self.criteria_vars[stat_name].get():
                        self.criteria_vars[stat_name].set(False)
                        if stat_name in current:
                            current.remove(stat_name)
                for other in self.criteria_vars:
                    if other in _EXCLUSIVE_STATS:
                        continue
                    cb = self._criteria_checkboxes.get(other)
                    if cb:
                        cb.configure(state="normal")
                set_columns_locked(False)

                if self.criteria_vars[name].get():
                    if name not in current:
                        current.append(name)
                else:
                    if name in current:
                        current.remove(name)

            sheet_conf['criteria'] = current

        for name, var in self.criteria_vars.items():
            if name in ('Failed - No Failure Tag', 'Default Statistics'):
                sep = ctk.CTkFrame(criteria_scroll_frame, height=1, width=260, corner_radius=0, fg_color=COLORS["line"])
                sep.pack(anchor="w", padx=10, pady=4)
            cb = ctk.CTkCheckBox(criteria_scroll_frame, text=name, variable=var,
                                 command=lambda n=name: on_criteria_change(n), font=FONTS["main"])
            self._criteria_checkboxes[name] = cb
            cb.pack(anchor="w", padx=10, pady=5)

        # === Columns ===
        ctk.CTkFrame(bottom_frame, height=1, fg_color=COLORS["line"]).pack(fill="x", padx=18, pady=(4, 8))
        current_sheet_label = ctk.CTkLabel(bottom_frame, text="Columns Configuration", font=FONTS["sub_header"], anchor="w")
        current_sheet_label.pack(fill="x", padx=18, pady=(0, 6))

        cols_container = ctk.CTkFrame(bottom_frame, fg_color="transparent")
        cols_container.pack(fill="both", expand=True, padx=18, pady=(0, 14))

        def _col_listbox(parent):
            lb = tk.Listbox(parent, selectmode=tk.MULTIPLE, exportselection=False)
            style_text_widget(lb, mono=False)
            lb.configure(font=(FONTS["main"][0], 10), selectbackground=c("primary_soft"), selectforeground=c("text"),
                         disabledforeground=c("text_faint"))
            return lb

        left_frame = ctk.CTkFrame(cols_container, fg_color="transparent")
        left_frame.pack(side="left", fill="both", expand=True)
        section_label(left_frame, "Available columns").pack(fill="x", pady=(0, 4))
        listbox_avail = _col_listbox(left_frame)
        listbox_avail.pack(side="left", fill="both", expand=True)

        mid_frame = ctk.CTkFrame(cols_container, fg_color="transparent")
        mid_frame.pack(side="left", fill="y", padx=10, pady=(22, 0))

        right_frame = ctk.CTkFrame(cols_container, fg_color="transparent")
        right_frame.pack(side="left", fill="both", expand=True)
        section_label(right_frame, "Selected columns").pack(fill="x", pady=(0, 4))
        listbox_sel = _col_listbox(right_frame)
        listbox_sel.pack(side="left", fill="both", expand=True)

        def get_current_sheet_idx():
            sel = sheet_listbox.curselection()
            return sel[0] if sel else None

        def refresh_criteria_view():
            idx = get_current_sheet_idx()
            if idx is None:
                for var in self.criteria_vars.values():
                    var.set(False)
                return
            sheet_conf = editing_config[idx]
            current = sheet_conf.get('criteria', [])
            for name, var in self.criteria_vars.items():
                var.set(name in current)
            is_exclusive = any(s in current for s in _EXCLUSIVE_STATS)
            for name, cb in self._criteria_checkboxes.items():
                if name in _EXCLUSIVE_STATS and name in current:
                    continue
                cb.configure(state="disabled" if is_exclusive else "normal")
            set_columns_locked(is_exclusive)

        def refresh_columns_view():
            idx = get_current_sheet_idx()
            if idx is None:
                current_sheet_label.configure(text="No sheet selected")
                listbox_avail.delete(0, tk.END)
                listbox_sel.delete(0, tk.END)
                return
            sheet_conf = editing_config[idx]
            current_sheet_label.configure(text=f"Columns for '{sheet_conf['name']}'")
            selected_cols = sheet_conf['columns']
            listbox_avail.delete(0, tk.END)
            for col in available_columns:
                if col not in selected_cols:
                    listbox_avail.insert(tk.END, col)
            listbox_sel.delete(0, tk.END)
            for col in selected_cols:
                listbox_sel.insert(tk.END, col)
            refresh_criteria_view()

        sheet_listbox.bind('<<ListboxSelect>>', lambda e: refresh_columns_view())

        def refresh_sheet_list():
            sheet_listbox.delete(0, tk.END)
            for sheet in editing_config:
                sheet_listbox.insert(tk.END, sheet['name'])
            if editing_config:
                sheet_listbox.select_set(0)
                refresh_columns_view()

        def add_sheet():
            new_name = simpledialog.askstring("New Sheet", "Enter sheet name:", parent=dialog)
            if new_name:
                count = 1
                base_name = new_name
                existing = [s['name'] for s in editing_config]
                while new_name in existing:
                    new_name = f"{base_name}_{count}"
                    count += 1
                editing_config.append({'name': new_name, 'columns': list(available_columns), 'criteria': []})
                refresh_sheet_list()
                sheet_listbox.select_clear(0, tk.END)
                sheet_listbox.select_set(len(editing_config) - 1)
                refresh_columns_view()

        def remove_sheet():
            sel = sheet_listbox.curselection()
            if not sel:
                return
            if len(editing_config) <= 1:
                messagebox.showwarning("Warning", "Report must have at least one sheet.", parent=dialog)
                return
            del editing_config[sel[0]]
            refresh_sheet_list()

        def rename_sheet():
            sel = sheet_listbox.curselection()
            if not sel:
                return
            idx = sel[0]
            new_name = simpledialog.askstring("Rename Sheet", "Enter new sheet name:",
                                              initialvalue=editing_config[idx]['name'], parent=dialog)
            if new_name and new_name != editing_config[idx]['name']:
                existing = [s['name'] for i, s in enumerate(editing_config) if i != idx]
                if new_name in existing:
                    messagebox.showerror("Error", "Sheet name already exists.", parent=dialog)
                    return
                editing_config[idx]['name'] = new_name
                refresh_sheet_list()
                sheet_listbox.select_set(idx)

        button(sheet_controls, "Add sheet", add_sheet, "secondary", width=96).pack(pady=(0, 4))
        button(sheet_controls, "Rename", rename_sheet, "secondary", width=96).pack(pady=(0, 4))
        button(sheet_controls, "Remove", remove_sheet, "danger_outline", width=96).pack()

        def add_col():
            idx = get_current_sheet_idx()
            if idx is None:
                return
            for i in listbox_avail.curselection():
                editing_config[idx]['columns'].append(listbox_avail.get(i))
            refresh_columns_view()

        def remove_col():
            idx = get_current_sheet_idx()
            if idx is None:
                return
            to_remove = {listbox_sel.get(i) for i in listbox_sel.curselection()}
            editing_config[idx]['columns'] = [c for c in editing_config[idx]['columns'] if c not in to_remove]
            refresh_columns_view()

        def add_all():
            idx = get_current_sheet_idx()
            if idx is None:
                return
            editing_config[idx]['columns'] = list(available_columns)
            refresh_columns_view()

        def remove_all():
            idx = get_current_sheet_idx()
            if idx is None:
                return
            editing_config[idx]['columns'] = []
            refresh_columns_view()

        col_buttons = []
        col_buttons.append(button(mid_frame, "Add >", add_col, "secondary", width=96))
        col_buttons[-1].pack(pady=2)
        col_buttons.append(button(mid_frame, "< Remove", remove_col, "secondary", width=96))
        col_buttons[-1].pack(pady=2)
        col_buttons.append(button(mid_frame, "Add all >>", add_all, "secondary", width=96))
        col_buttons[-1].pack(pady=(12, 2))
        col_buttons.append(button(mid_frame, "<< Clear", remove_all, "secondary", width=96))
        col_buttons[-1].pack(pady=2)

        def save():
            for sheet in editing_config:
                if any(s in sheet.get('criteria', []) for s in _EXCLUSIVE_STATS):
                    continue
                if not sheet['columns']:
                    messagebox.showwarning("Warning", f"Sheet '{sheet['name']}' has no columns selected.", parent=dialog)
                    return
                if not sheet.get('criteria') or all(c == 'Group By Criteria' for c in sheet.get('criteria', [])):
                    if not messagebox.askyesno("Warning",
                                               f"Sheet '{sheet['name']}' has no failure monitoring criteria.\n"
                                               "All test cases will be shown.\n\nContinue?", parent=dialog):
                        return
            self.custom_report_sheets = editing_config
            self.generate_custom_report = True
            dialog.destroy()

        def cancel():
            self.generate_custom_report = False
            dialog.destroy()

        button(btn_frame, "Save & run", save, "primary", width=120).pack(side="right")
        button(btn_frame, "Cancel", cancel, "secondary", width=100).pack(side="right", padx=(0, 8))

        refresh_sheet_list()
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        self.frame.wait_window(dialog)

    def regenerate_custom_report(self):
        """Generate a custom report from the existing allure-results folder (no re-run needed)."""
        allure_dir = self.last_allure_dir or self.allure_results_dir.get()

        if not os.path.isdir(allure_dir):
            messagebox.showwarning(
                "No Allure Results",
                f"Allure results folder not found:\n{allure_dir}\n\nPlease run tests first."
            )
            return

        if not self.custom_report_sheets:
            self.show_custom_report_dialog()
            if not self.generate_custom_report:
                return

        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            default_name = f"custom_report_{timestamp}.xlsx"
            report_path = filedialog.asksaveasfilename(
                title="Save Custom Report",
                defaultextension=".xlsx",
                initialfile=default_name,
                initialdir=os.path.dirname(self.last_custom_report_path) if self.last_custom_report_path else None,
                filetypes=[("Excel files", "*.xlsx")]
            )
            if not report_path:
                self.status_var.set("Report generation cancelled")
                return

            self.status_var.set("Generating custom report...")
            os.environ[EnvVar.SOAP_EXECUTION_MODE] = ExecutionMode.SYSTEM1_ONLY
            generate_custom_combined_report(
                allure_dir,
                report_path,
                self.custom_report_sheets,
                assert_error_text_enabled=False
            )
            self.last_custom_report_path = report_path
            self.last_allure_dir = allure_dir
            self.status_var.set(f"Custom report generated: {os.path.basename(report_path)}")
            messagebox.showinfo("Excel Generated", f"Custom report generated at:\n{report_path}")

        except Exception as e:
            show_error_details(self.frame, "Excel Error", "Failed to generate Custom Report:", e)
            self.status_var.set("Report generation failed")

    def show_pytest_output(self, stdout, stderr):
        output_window = ctk.CTkToplevel(self.frame)
        output_window.title("Pytest Execution Output")
        output_window.geometry("800x600")

        page_header(output_window, "Pytest output").pack(fill="x", padx=16, pady=(14, 6))

        tabview = ctk.CTkTabview(output_window, fg_color=COLORS["bg_card"], border_width=1, border_color=COLORS["line"],
                                 segmented_button_selected_color=COLORS["primary"],
                                 segmented_button_selected_hover_color=COLORS["primary_hover"])
        tabview.pack(fill="both", expand=True, padx=16, pady=(0, 6))
        
        tabview.add("Standard Output")
        tabview.add("Error Output")

        stdout_text = ctk.CTkTextbox(tabview.tab("Standard Output"), font=FONTS["code"])
        stdout_text.pack(fill="both", expand=True)
        stdout_text.insert("1.0", stdout)
        stdout_text.configure(state='disabled')

        stderr_text = ctk.CTkTextbox(tabview.tab("Error Output"), font=FONTS["code"])
        stderr_text.pack(fill="both", expand=True)
        stderr_text.insert("1.0", stderr)
        stderr_text.configure(state='disabled')
        
        button(output_window, "Close", output_window.destroy, "secondary", width=100).pack(anchor="e", padx=16, pady=(4, 14))

    def _clear_allure_results(self, allure_dir):
        self.allure_report_generated = False
        try:
            if os.path.exists(allure_dir):
                shutil.rmtree(allure_dir)
            os.makedirs(allure_dir, exist_ok=True)
        except Exception as e:
            print(f"WARNING: Could not clear allure results: {e}")

    def load_sheet_data(self, sheet_name):
        file_path = self.file_path_var.get()
        try:
            self.status_var.set(f"Loading sheet '{sheet_name}'...")
            self.frame.update()

            if sheet_name in self.all_sheets_data:
                self.all_data = self.all_sheets_data[sheet_name]
            else:
                self.all_data = self.excel_handler.load_excel(file_path, sheet_name=sheet_name)
                self.all_sheets_data[sheet_name] = self.all_data

            if self.all_data:
                total_rows = len(self.all_data)
                rows_per_page_str = self.rows_per_page_var.get()

                if rows_per_page_str == "All":
                    self.rows_per_page = total_rows
                else:
                    self.rows_per_page = int(rows_per_page_str)

                self.total_pages = (total_rows + self.rows_per_page - 1) // self.rows_per_page
                self.current_page = 0

                if total_rows > 100:
                    self.pagination_frame.pack(fill="x", padx=18, pady=(0, 10), before=self.tree.master)
                else:
                    self.pagination_frame.pack_forget()

                self.display_current_page()
                status_msg = f"Loaded {total_rows} rows"
                self.status_var.set(status_msg)
            else:
                self.status_var.set("Loaded 0 rows")
                self.pagination_frame.pack_forget()

        except Exception as e:
            messagebox.showerror("Error", f"Failed to load sheet '{sheet_name}': {str(e)}")

    def display_current_page(self):
        for item in self.tree.get_children():
            self.tree.delete(item)

        if not self.all_data:
            return

        start_idx = self.current_page * self.rows_per_page
        end_idx = min(start_idx + self.rows_per_page, len(self.all_data))
        page_data = self.all_data[start_idx:end_idx]

        if not self.tree['columns']:
            columns = list(self.all_data[0].keys())
            self.tree['columns'] = columns
            for col in columns:
                self.tree.heading(col, text=col)
                self.tree.column(col, width=150)

        for row in page_data:
            columns = self.tree['columns']
            values = [row.get(col, '') for col in columns]
            self.tree.insert('', 'end', values=values)

        self.page_label.configure(text=f"Page {self.current_page + 1} of {self.total_pages} (Rows {start_idx + 1}-{end_idx} of {len(self.all_data)})")

    def on_rows_per_page_changed(self, event=None):
        rows_per_page_str = self.rows_per_page_var.get()
        if rows_per_page_str == "All":
            self.rows_per_page = len(self.all_data)
            self.pagination_frame.pack_forget()
        else:
            self.rows_per_page = int(rows_per_page_str)
            if len(self.all_data) > 100:
                self.pagination_frame.pack(fill="x", padx=18, pady=(0, 10), before=self.tree.master)

        self.total_pages = max(1, (len(self.all_data) + self.rows_per_page - 1) // self.rows_per_page)
        self.current_page = 0
        self.display_current_page()

    def go_to_first_page(self):
        if self.current_page != 0:
            self.current_page = 0
            self.display_current_page()

    def go_to_prev_page(self):
        if self.current_page > 0:
            self.current_page -= 1
            self.display_current_page()

    def go_to_next_page(self):
        if self.current_page < self.total_pages - 1:
            self.current_page += 1
            self.display_current_page()

    def go_to_last_page(self):
        if self.current_page != self.total_pages - 1:
            self.current_page = self.total_pages - 1
            self.display_current_page()

    def go_to_page(self, event=None):
        try:
            page_num = int(self.page_entry.get())
            if 1 <= page_num <= self.total_pages:
                self.current_page = page_num - 1
                self.display_current_page()
                self.page_entry.delete(0, tk.END)
            else:
                messagebox.showwarning("Invalid Page", f"Please enter a page between 1 and {self.total_pages}")
        except ValueError:
            messagebox.showwarning("Invalid Input", "Please enter a valid page number")

    def create_template(self):
        file_path = filedialog.asksaveasfilename(title="Save Template", defaultextension=".xlsx", filetypes=[("Excel files", "*.xlsx")])
        if file_path:
            try:
                create_excel_template(file_path)
                messagebox.showinfo("Success", f"Template created at {file_path}")
            except Exception as e:
                messagebox.showerror("Error", f"Failed to create template: {str(e)}")

    def save_allure_report(self):
        report_dir = "allure-report"
        results_dir = self.allure_results_dir.get()
        if not os.path.exists(results_dir):
            messagebox.showwarning("Error", "No test results found. Please run tests first.")
            return

        # Ask user for format preference
        save_single = messagebox.askyesno("Save Format", "Do you want to combine the report into a single HTML file?\n\nYes: Single .html file (easier to share)\nNo: Full folder (standard Allure format)")

        if save_single:
            # Allure natively supports single-file report generation
            # (allure generate --single-file), so no external dependency needed.
            allure_cmd = self._find_allure_executable()
            if not allure_cmd:
                messagebox.showerror("Error", "Allure not found.")
                return
            try:
                self.status_var.set("Generating single-file report...")
                self.frame.update()
                subprocess.run(
                    [allure_cmd, "generate", "--single-file", results_dir, "-o", report_dir, "--clean"],
                    capture_output=True, shell=False, check=True,
                )
                # This report_dir now holds the single-file variant, not the
                # regular multi-file report, so it must be regenerated next
                # time it's needed as a folder.
                self.allure_report_generated = False

                source_file = os.path.join(report_dir, "index.html")
                if os.path.exists(source_file):
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    default_name = f"allure-report_{timestamp}.html"

                    file_path = filedialog.asksaveasfilename(
                        title="Save Single HTML Report",
                        defaultextension=".html",
                        initialfile=default_name,
                        filetypes=[("HTML files", "*.html")]
                    )

                    if file_path:
                        shutil.copy2(source_file, file_path)
                        messagebox.showinfo("Success", f"Report saved to:\n{file_path}")
                        self.status_var.set("Report saved")
                    else:
                        self.status_var.set("Save cancelled")
                else:
                    messagebox.showerror("Error", "Failed to generate single file (index.html NOT found).")
                    self.status_var.set("Generation failed")

            except Exception as e:
                messagebox.showerror("Error", f"Failed to generate single-file report: {e}")
                self.status_var.set("Error generating report")

        else:
            # Regenerate HTML only if tests were run since the last generation
            if not self.allure_report_generated:
                allure_cmd = self._find_allure_executable()
                if not allure_cmd:
                    messagebox.showerror("Error", "Allure not found.")
                    return
                self.status_var.set("Generating HTML report from latest results...")
                self.frame.update()
                subprocess.run([allure_cmd, "generate", results_dir, "-o", report_dir, "--clean"], capture_output=True, shell=False)
                self.allure_report_generated = True

            destination = filedialog.askdirectory(title="Select Directory")
            if destination:
                try:
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    folder_name = f"allure-report_{timestamp}"
                    dest_path = os.path.join(destination, folder_name)
                    shutil.copytree(report_dir, dest_path)
                    if messagebox.askyesno("Zip Report", "Do you want to zip the report folder?"):
                        self.status_var.set("Zipping report...")
                        self.frame.update()
                        zip_path = shutil.make_archive(dest_path, 'zip', destination, folder_name)
                        shutil.rmtree(dest_path)
                        messagebox.showinfo("Success", f"Report saved and zipped to:\n{zip_path}")
                        self.status_var.set("Report saved and zipped")
                    else:
                        messagebox.showinfo("Success", f"Report saved to:\n{dest_path}")
                        self.status_var.set("Report saved")
                except Exception as e:
                    messagebox.showerror("Error", f"Failed to save: {e}")

    def open_allure_report(self):
        results_dir = os.path.abspath(self.allure_results_dir.get())
        if not os.path.exists(results_dir):
            messagebox.showwarning("Error", "No test results found.")
            return

        allure_cmd = self._find_allure_executable()
        if allure_cmd:
            subprocess.Popen([allure_cmd, "serve", results_dir], shell=False, cwd=tempfile.gettempdir())
        else:
            messagebox.showerror("Error", "Allure not found")

    def generate_allure_html_report_manual(self):
        self.generate_allure_html_report(self.allure_results_dir.get())

    def generate_allure_html_report(self, results_dir):
        allure_cmd = self._find_allure_executable()
        if not allure_cmd:
             messagebox.showerror("Error", "Allure not found")
             return
        
        report_dir = "allure-report"
        subprocess.run([allure_cmd, "generate", results_dir, "-o", report_dir, "--clean"], capture_output=True, shell=False)
        self.status_var.set(f"HTML report generated in {report_dir}")
        messagebox.showinfo("Success", "HTML generated")

    def _find_allure_executable(self):
        import shutil
        path = shutil.which("allure")
        if path: return path
        for name in ("allure.bat", "allure.cmd"):
            path = shutil.which(name)
            if path: return path
        return None

    def stop_tests(self):
        self.testing_active = False
        self.status_var.set("Stopping...")
        if self.current_process:
            self.current_process.terminate()