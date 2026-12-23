"""The Help tab's "Custom functions" page: every {{CUSTOM.name(args)}} function, filterable, with what it does,
its arguments and a real example.

Its content is gui/help_pages/functions_catalog.py; tests/test_help_pages.py fails when a function in
functions/custom_functions.py is missing there or its arguments differ.
"""
import customtkinter as ctk

from .help_pages.functions_catalog import FUNCTIONS, GROUPS
from .help_render import RichText
from .theme import COLORS, FONTS, button, card, muted, section_label

# Columns whose processor runs {{CUSTOM...}} (see the Test Data rules page for the other placeholders).
COLUMNS = ("Test Data", "Precondition", "Variable_Definitions", "Error Text", "Field Value", "Additional Reference",
           "Objective")
CHECK_COLUMNS = ("Error Text", "Field Value", "Additional Reference", "Objective")


def _matches(fn, query):
    text = " ".join([fn["name"], fn["does"], fn["note"], *(a for a, _ in fn["args"])]).lower()
    return query.lower() in text


class FunctionsView(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        self.functions = FUNCTIONS
        self.selected = None
        self._build_intro()
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        self._build_list(body)
        self.detail = ctk.CTkScrollableFrame(body, fg_color=COLORS["bg_card"], border_width=1,
                                             border_color=COLORS["line"], corner_radius=8)
        self.detail.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.select(next((f["name"] for f in self.functions if f["name"] == "generate_person_data"),
                         self.functions[0]["name"]))

    def _build_intro(self):
        box = card(self)
        box.pack(fill="x", pady=(0, 12))
        section_label(box, "Writing test cases").pack(fill="x", padx=20, pady=(16, 0))
        ctk.CTkLabel(box, text="Custom functions", font=FONTS["title"], text_color=COLORS["text"],
                     anchor="w").pack(fill="x", padx=20)
        RichText(box, "Write `{{CUSTOM.name(arg1,arg2)}}` in a cell. Arguments are plain text, without quotes; "
                      "`VAR.x` passes a variable. Pick a function to see what it gives and an example.",
                 fg="text_sub", font=("Segoe UI", 11)).pack(fill="x", padx=20, pady=(4, 16))

    def _build_list(self, parent):
        panel = card(parent, width=330)
        panel.pack(side="left", fill="y")
        panel.pack_propagate(False)
        public = [f for f in self.functions if f["group"] != "Internal"]
        section_label(panel, f"Functions · {len(public)}").pack(fill="x", padx=14, pady=(12, 4))
        self.filter_entry = ctk.CTkEntry(panel, height=32, font=FONTS["main"],
                                         placeholder_text="Filter by name or what it does")
        self.filter_entry.pack(fill="x", padx=12, pady=(0, 8))
        self.filter_entry.bind("<KeyRelease>", lambda e: self._apply_filter())
        self.list_frame = ctk.CTkScrollableFrame(panel, fg_color="transparent")
        self.list_frame.pack(fill="both", expand=True, padx=4, pady=(0, 8))
        self.no_match = muted(self.list_frame, "No function matches. Try a word such as date, licence or random.",
                              wraplength=260)
        self.rows, self.buttons = [], {}
        for group in GROUPS:
            items = [f for f in self.functions if f["group"] == group]
            if not items:
                continue
            self.rows.append((group, section_label(self.list_frame, group), None))
            for fn in items:
                row = self._list_row(fn)
                self.buttons[fn["name"]] = row
                self.rows.append((group, row, fn))
        self._apply_filter()

    def _list_row(self, fn):
        row = ctk.CTkFrame(self.list_frame, fg_color="transparent", corner_radius=6)
        name = ctk.CTkLabel(row, text=fn["name"], font=(FONTS["code"][0], 12), text_color=COLORS["text"],
                            anchor="w", justify="left", wraplength=270)
        name.pack(side="left", padx=(8, 4), pady=4)
        row.name_label = name

        def hover(on):
            if fn["name"] != self.selected:
                row.configure(fg_color=COLORS["bg_head"] if on else "transparent")

        for widget in (row, name):
            widget.bind("<Button-1>", lambda e, n=fn["name"]: self.select(n))
            widget.bind("<Enter>", lambda e: hover(True))
            widget.bind("<Leave>", lambda e: hover(False))
            widget.configure(cursor="hand2")
        return row

    def _apply_filter(self):
        query = self.filter_entry.get().strip()
        for _, widget, _ in self.rows:
            widget.pack_forget()
        self.no_match.pack_forget()
        shown = {fn["name"] for _, _, fn in self.rows if fn and (not query or _matches(fn, query))}
        groups = {g for g, _, fn in self.rows if fn and fn["name"] in shown}
        for group, widget, fn in self.rows:
            if fn is None and group in groups:
                widget.pack(fill="x", padx=8, pady=(12, 2))
            elif fn is not None and fn["name"] in shown:
                widget.pack(fill="x", padx=2, pady=1)
        if not shown:
            self.no_match.pack(fill="x", padx=8, pady=16)

    def search(self, query):
        """Names of the functions matching query, in list order."""
        order = {g: i for i, g in enumerate(GROUPS)}
        return [f["name"] for f in sorted(self.functions, key=lambda f: order.get(f["group"], len(order)))
                if query and _matches(f, query)]

    def select(self, name):
        if self.selected in self.buttons:
            old = self.buttons[self.selected]
            old.configure(fg_color="transparent")
            old.name_label.configure(text_color=COLORS["text"])
        self.selected = name
        if name in self.buttons:
            self.buttons[name].configure(fg_color=COLORS["primary_soft"])
            self.buttons[name].name_label.configure(text_color=COLORS["primary_hover"])
        fn = next(f for f in self.functions if f["name"] == name)
        for child in self.detail.winfo_children():
            child.destroy()
        self._render(fn)
        self.detail._parent_canvas.yview_moveto(0)

    def _label(self, text):
        section_label(self.detail, text).pack(fill="x", padx=20, pady=(16, 6))

    def _render(self, fn):
        head = ctk.CTkFrame(self.detail, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 0))
        section_label(head, fn["group"]).pack(anchor="w")
        title = ctk.CTkFrame(head, fg_color="transparent")
        title.pack(fill="x", pady=(2, 0))
        ctk.CTkLabel(title, text=fn["name"], font=(FONTS["code"][0], 18), text_color=COLORS["text"],
                     anchor="w").pack(side="left")
        RichText(self.detail, fn["does"], font=("Segoe UI", 11)).pack(fill="x", padx=20, pady=(8, 0))

        self._label("Arguments")
        if fn["args"]:
            grid = ctk.CTkFrame(self.detail, fg_color="transparent")
            grid.pack(fill="x", padx=20)
            grid.grid_columnconfigure(0, weight=2, uniform="args")
            grid.grid_columnconfigure(1, weight=5, uniform="args")
            for r, (arg, about) in enumerate(fn["args"]):
                RichText(grid, arg, mono=True).grid(row=r, column=0, sticky="ew", pady=3)
                RichText(grid, about, fg="text_sub").grid(row=r, column=1, sticky="ew", pady=3)
        else:
            muted(self.detail, "None: write it with empty brackets.").pack(fill="x", padx=20)

        boxes = ctk.CTkFrame(self.detail, fg_color="transparent")
        boxes.pack(fill="x", padx=20, pady=(16, 0))
        boxes.grid_columnconfigure((0, 1), weight=1, uniform="ex")
        for i, (label, value, copy) in enumerate((("Write", fn["example"], True),
                                                  ("Gives, for example", fn["result"], False))):
            box = ctk.CTkFrame(boxes, fg_color=COLORS["bg_field"], border_width=1, border_color=COLORS["line"],
                               corner_radius=8)
            box.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            top = ctk.CTkFrame(box, fg_color="transparent")
            top.pack(fill="x", padx=12, pady=(8, 0))
            section_label(top, label).pack(side="left")
            if copy:
                button(top, "Copy", lambda v=value: self._copy(v), "ghost", width=50, height=24).pack(side="right")
            RichText(box, value, bg="bg_field", mono=True).pack(fill="x", padx=12, pady=(4, 12))

        if fn["note"]:
            note = ctk.CTkFrame(self.detail, fg_color=COLORS["warning_soft"], corner_radius=8)
            note.pack(fill="x", padx=20, pady=(16, 0))
            RichText(note, fn["note"], bg="warning_soft").pack(fill="x", padx=14, pady=10)

        if fn["group"] == "Internal":
            return
        self._label("Works in")
        chips = ctk.CTkFrame(self.detail, fg_color="transparent")
        chips.pack(fill="x", padx=20, pady=(0, 8))
        for i, column in enumerate(COLUMNS):
            works = not (fn.get("number") and column in CHECK_COLUMNS)
            ctk.CTkLabel(chips, text=("✓ " if works else "✕ ") + column, font=FONTS["small"],
                         fg_color=COLORS["success_soft" if works else "danger_soft"],
                         text_color=COLORS["success" if works else "danger"], corner_radius=12, height=24).grid(
                row=i // 4, column=i % 4, sticky="w", padx=(0, 6), pady=(0, 6), ipadx=8)
        if fn.get("number"):
            muted(self.detail, "It gives a number, not text, and the check columns fail with a TypeError on a "
                               "number.", wraplength=600).pack(fill="x", padx=20, pady=(0, 20))

    def _copy(self, value):
        self.clipboard_clear()
        self.clipboard_append(value)
