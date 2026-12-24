"""
Help & Documentation Tab

A sidebar of pages, grouped by what the reader is doing. Pages are structured content (gui/help_pages/*.py) drawn
by gui/help_render.py, plus two browsers: request flows (gui/request_flows_view.py) and custom functions
(gui/help_functions_view.py).
"""

import tkinter as tk
import customtkinter as ctk
from .theme import FONTS, COLORS, button, card, page_header, muted
from .request_flows_view import RequestFlowsView
from .help_render import HelpPage
from .help_functions_view import FunctionsView
from .help_pages import (assertions, batch_vs_assertion, cicd, custom_report, db_queries, dependency,
                         failure_reasons, qa_bugs, rest, test_data, variables)

# (id, title, hint, content), by group, in sidebar order. Content is a page dict, or "flows" / "functions".
GROUPS = (
    ("Writing test cases", (
        ("testdata", "Test Data rules", "Change values in the request", test_data.PAGE),
        ("variables", "Global variables", "Values many cases share", variables.PAGE),
        ("functions", "Custom functions", "Every {{CUSTOM...}} function", "functions"),
        ("flows", "Request flows", "Every transaction and its steps", "flows"),
        ("rest", "REST transactions", "JSON data and checks", rest.PAGE),
        ("db_queries", "DB queries", "Change the database mid-chain", db_queries.PAGE),
    )),
    ("Checking results", (
        ("assertion_engine", "Objectives & assertions", "What each Objective checks", assertions.PAGE),
        ("batch_vs_assertion", "Batch or Assertion tab?", "Which tab to use", batch_vs_assertion.PAGE),
        ("failure_reasons", "Failure reasons", "What each failure tag means", failure_reasons.PAGE),
    )),
    ("Reports & automation", (
        ("custom_report", "Custom report", "Build a report from results", custom_report.PAGE),
        ("qa_bugs", "Update QA bugs", "Sync results with ADO bugs", qa_bugs.PAGE),
        ("cicd", "CI/CD integration", "Run from the command line", cicd.PAGE),
    )),
    ("Not in use", (
        ("dependency", "Dependency columns", "Code that never runs today", dependency.PAGE),
    )),
)


class HelpTab:
    def __init__(self, parent):
        self.frame = ctk.CTkFrame(parent, fg_color="transparent")
        self.frame.pack(fill="both", expand=True)
        self.create_widgets()

    def create_widgets(self):
        main_frame = ctk.CTkFrame(self.frame, fg_color="transparent")
        main_frame.pack(fill="both", expand=True)

        page_header(main_frame, "Help & documentation",
                    "Pick a page on the left, or search every page at once.",
                    wraplength=900).pack(fill="x", padx=2, pady=(0, 14))

        self._create_search_bar(main_frame)

        body = ctk.CTkFrame(main_frame, fg_color="transparent")
        body.pack(fill="both", expand=True)
        nav = card(body, width=240)
        nav.pack(side="left", fill="y", padx=(0, 14))
        nav.pack_propagate(False)
        self.content = ctk.CTkFrame(body, fg_color="transparent")
        self.content.pack(side="left", fill="both", expand=True)

        self.pages, self.nav_buttons, self.titles, self.structured = {}, {}, {}, {}
        self.page_ids = []
        for group, pages in GROUPS:
            ctk.CTkLabel(nav, text=group.upper(), font=FONTS["label"], text_color=COLORS["text_sub"],
                         anchor="w").pack(fill="x", padx=16, pady=(14, 4))
            for page_id, title, hint, source in pages:
                self.page_ids.append(page_id)
                self.titles[page_id] = title
                self.nav_buttons[page_id] = self._nav_button(nav, page_id, title, hint)
                self.pages[page_id] = self._build_page(page_id, source)
        self.current_page = None
        self.show_page("testdata")

    def _nav_button(self, nav, page_id, title, hint):
        """A sidebar row: the page title, with what it is for underneath."""
        row = ctk.CTkFrame(nav, fg_color="transparent", corner_radius=8)
        row.pack(fill="x", padx=8, pady=1)
        row.title = ctk.CTkLabel(row, text=title, font=FONTS["main"], text_color=COLORS["text"], anchor="w",
                                 height=18)
        row.title.pack(fill="x", padx=10, pady=(6, 0))
        row.hint = ctk.CTkLabel(row, text=hint, font=FONTS["small"], text_color=COLORS["text_sub"], anchor="w",
                                height=16)
        row.hint.pack(fill="x", padx=10, pady=(0, 6))

        def hover(on):
            if page_id != self.current_page:
                row.configure(fg_color=COLORS["bg_head"] if on else "transparent")

        for widget in (row, row.title, row.hint):
            widget.bind("<Button-1>", lambda e: self.show_page(page_id))
            widget.bind("<Enter>", lambda e: hover(True))
            widget.bind("<Leave>", lambda e: hover(False))
            widget.configure(cursor="hand2")
        return row

    def _build_page(self, page_id, source):
        if isinstance(source, dict):
            page = HelpPage(self.content, source, self.show_page)
            self.structured[page_id] = page
            return page
        frame = ctk.CTkFrame(self.content, fg_color="transparent")
        if source == "flows":
            self.flows_view = RequestFlowsView(frame)
            self.flows_view.pack(fill="both", expand=True)
        else:
            self.functions_view = FunctionsView(frame)
            self.functions_view.pack(fill="both", expand=True)
        return frame

    def show_page(self, page_id):
        if self.current_page == page_id:
            return
        if self.current_page:
            self.pages[self.current_page].pack_forget()
            old = self.nav_buttons[self.current_page]
            old.configure(fg_color="transparent")
            old.title.configure(text_color=COLORS["text"], font=FONTS["main"])
        self.pages[page_id].pack(fill="both", expand=True)
        row = self.nav_buttons[page_id]
        row.configure(fg_color=COLORS["primary_soft"])
        row.title.configure(text_color=COLORS["primary_hover"], font=FONTS["main_bold"])
        self.current_page = page_id

    # ── Search ────────────────────────────────────────────────────────────────

    def _create_search_bar(self, parent):
        search_card = card(parent)
        search_card.pack(fill="x", pady=(0, 14))
        search_frame = ctk.CTkFrame(search_card, fg_color="transparent")
        search_frame.pack(fill="x", padx=18, pady=14)

        ctk.CTkLabel(search_frame, text="Search docs", font=FONTS["main"],
                     text_color=COLORS["text_sub"]).pack(side="left", padx=(0, 10))

        self.search_var = tk.StringVar()
        search_entry = ctk.CTkEntry(search_frame, textvariable=self.search_var, width=320, height=32,
                                    font=FONTS["main"])
        search_entry.pack(side="left", padx=(0, 8))
        search_entry.bind("<Return>", lambda e: self._search_next())
        search_entry.bind("<Shift-Return>", lambda e: self._search_prev())
        search_entry.bind("<KeyRelease>", lambda e: self._on_search_text_changed())

        button(search_frame, "◀ Prev", self._search_prev, "secondary", width=80, height=32).pack(side="left", padx=(0, 8))
        button(search_frame, "Next ▶", self._search_next, "secondary", width=80, height=32).pack(side="left", padx=(0, 8))
        button(search_frame, "Clear", self._search_clear, "ghost", width=60, height=32).pack(side="left")

        self.search_status_label = muted(search_frame, "")
        self.search_status_label.pack(side="left", padx=(12, 0))

        self.search_matches = []
        self.search_current_index = -1
        self._last_searched_query = None

    def _run_search(self, query):
        """Matches are (page id, position): an anchor index on a structured page, a transaction or function name
        on the two browsers."""
        for page in self.structured.values():
            page.clear_highlight()
        self.search_matches = []
        self.search_current_index = -1
        self._last_searched_query = query
        if not query:
            self.search_status_label.configure(text="")
            return

        for page_id in self.page_ids:
            if page_id == "flows":
                self.search_matches += [(page_id, flow) for flow in self.flows_view.search(query)]
            elif page_id == "functions":
                self.search_matches += [(page_id, fn) for fn in self.functions_view.search(query)]
            else:
                self.search_matches += [(page_id, i) for i in self.structured[page_id].search(query)]

        if self.search_matches:
            self.search_current_index = self._closest_match_index_to_current_page()
            self._show_current_match()
        else:
            self.search_status_label.configure(text="No matches")

    def _closest_match_index_to_current_page(self):
        """Prefer a match on the page being viewed; otherwise the nearest page after it in sidebar order."""
        current_pos = self.page_ids.index(self.current_page)
        for offset in range(len(self.page_ids)):
            candidate = self.page_ids[(current_pos + offset) % len(self.page_ids)]
            for i, (page_id, _) in enumerate(self.search_matches):
                if page_id == candidate:
                    return i
        return 0

    def _show_current_match(self):
        page_id, pos = self.search_matches[self.search_current_index]
        self.show_page(page_id)
        where = f"{self.search_current_index + 1} of {len(self.search_matches)} in \"{self.titles[page_id]}\""
        if page_id == "flows":
            self.flows_view.select(pos)
            where += f": {pos}"
        elif page_id == "functions":
            self.functions_view.select(pos)
            where += f": {pos}"
        else:
            self.structured[page_id].show(pos, self._last_searched_query)
        self.search_status_label.configure(text=where)

    def _on_search_text_changed(self):
        query = self.search_var.get().strip()
        if query != self._last_searched_query:
            self._run_search(query)

    def _search_next(self):
        query = self.search_var.get().strip()
        if query != self._last_searched_query:
            self._run_search(query)
            return
        if not self.search_matches:
            return
        self.search_current_index = (self.search_current_index + 1) % len(self.search_matches)
        self._show_current_match()

    def _search_prev(self):
        query = self.search_var.get().strip()
        if query != self._last_searched_query:
            self._run_search(query)
            return
        if not self.search_matches:
            return
        self.search_current_index = (self.search_current_index - 1) % len(self.search_matches)
        self._show_current_match()

    def _search_clear(self):
        self.search_var.set("")
        self._run_search("")
