"""The Help tab's "Request Flows" page: every transaction type, what it sends in each execution sequence and which
Precondition prefixes it takes.

Its data is resources/help/request_flows.json, generated from the mappers by tools/flow_catalog.py (a test fails
when the file is out of date), so the page never has to import the mappers itself.
"""
import json
import pathlib
import sys

import customtkinter as ctk

from .theme import FONTS, COLORS, button, card, section_label, muted

_PATH = pathlib.Path("resources") / "help" / "request_flows.json"

RULES = (
    ("1 · Full scenario",
     "Sends every step of the chain in order, then the request under test. Values such as IDs, the member and the "
     "facility pass from step to step."),
    ("2 · Single API",
     "Sends only the request under test, from an isolated template that already holds the data. Some flows are full "
     "scenario only."),
    ("3 · Precondition column",
     "Shape any step with Prefix.path=value (Prefix[2]. for a repeated step). A prefix that isn't a step of the flow "
     "fails the row, in both modes."),
    ("4 · System",
     "Each flow runs in the system you pick: Old (1) the legacy 1.0 system, New (2) the 2.0 system, Dual (3) both, "
     "results compared, Dual old (4) legacy PTE and Production."),
)


def load_catalog():
    """The generated catalog, from the bundle when frozen, else from the project folder."""
    roots = [pathlib.Path(__file__).resolve().parent.parent]
    if getattr(sys, "frozen", False):
        roots = [pathlib.Path(getattr(sys, "_MEIPASS", "")), pathlib.Path(sys.executable).parent] + roots
    for root in roots:
        path = root / _PATH
        if path.is_file():
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    raise FileNotFoundError(f"{_PATH} not found: run python tools/flow_catalog.py")


def _matches(flow, query):
    text = " ".join([flow["name"], flow["request"], flow.get("note", ""), *flow["prefixes"],
                     *(step["name"] for step in flow["steps"])]).lower()
    return query.lower() in text


class RequestFlowsView(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        try:
            data = load_catalog()
        except (OSError, ValueError) as error:
            muted(self, f"The request flows could not be loaded: {error}", wraplength=700).pack(padx=16, pady=16)
            self.flows, self.selected = [], None
            return
        self.flows = data["flows"]
        self.families = data["families"]
        self.coc_steps = data["coc_steps"]
        self.selected = None
        self._build_rules()
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._build_list(body)
        self.detail = ctk.CTkScrollableFrame(body, fg_color=COLORS["bg_card"], border_width=1,
                                             border_color=COLORS["line"], corner_radius=8)
        self.detail.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.select(next((f["name"] for f in self.flows if f["name"] == "claim checker"), self.flows[0]["name"]))

    # ── Layout ────────────────────────────────────────────────────────────────

    def _build_rules(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=(8, 12))
        for i, (title, text) in enumerate(RULES):
            row.grid_columnconfigure(i, weight=1, uniform="rules")
            box = card(row)
            box.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            ctk.CTkLabel(box, text=title.upper(), font=FONTS["label"], text_color=COLORS["primary"],
                         anchor="w").pack(fill="x", padx=14, pady=(10, 2))
            label = ctk.CTkLabel(box, text=text, font=FONTS["small"], text_color=COLORS["text"], anchor="w",
                                 justify="left", wraplength=250)
            label.pack(fill="x", padx=14, pady=(0, 10))

    def _build_list(self, parent):
        panel = card(parent, width=350)
        panel.pack(side="left", fill="y")
        panel.pack_propagate(False)
        section_label(panel, f"Transaction type · {len(self.flows)}").pack(fill="x", padx=14, pady=(12, 4))
        # No textvariable: CTkEntry hides its placeholder when it has one.
        self.filter_entry = ctk.CTkEntry(panel, height=32, font=FONTS["main"],
                                         placeholder_text="Filter by name, step or prefix")
        self.filter_entry.pack(fill="x", padx=12, pady=(0, 8))
        self.filter_entry.bind("<KeyRelease>", lambda e: self._apply_filter())
        self.list_frame = ctk.CTkScrollableFrame(panel, fg_color="transparent")
        self.list_frame.pack(fill="both", expand=True, padx=4, pady=(0, 8))
        self.no_match = muted(self.list_frame, "No transaction matches. Try a step such as remittance or a prefix "
                                               "such as ClaimSubmission.", wraplength=260)
        self.rows = []      # (family, header label or None, flow name or None, widget), in display order
        self.buttons = {}
        for family in self.families:
            flows = [f for f in self.flows if f["family"] == family]
            if not flows:
                continue
            header = section_label(self.list_frame, family)
            self.rows.append((family, header, None))
            for flow in flows:
                row = self._list_row(flow)
                self.buttons[flow["name"]] = row
                self.rows.append((family, row, flow))
        self._apply_filter()

    def _list_row(self, flow):
        """One transaction in the list: its name (wrapped when long) and a tag for full-only or REST flows."""
        row = ctk.CTkFrame(self.list_frame, fg_color="transparent", corner_radius=6)
        name = ctk.CTkLabel(row, text=flow["name"], font=FONTS["main"], text_color=COLORS["text"], anchor="w",
                            justify="left", wraplength=220)
        name.pack(side="left", padx=(8, 4), pady=4)
        tag, color = ("FULL ONLY", "warning") if flow["single"] is None and flow["kind"] != "assertion" else (
            ("", "text_sub") if flow["protocol"] == "SOAP" else (flow["protocol"], "text_sub"))
        if tag:
            ctk.CTkLabel(row, text=tag, font=(FONTS["label"][0], 10), text_color=COLORS[color]).pack(
                side="right", padx=(0, 8))
        row.name_label = name

        def hover(on):
            if flow["name"] != self.selected:
                row.configure(fg_color=COLORS["bg_head"] if on else "transparent")

        for widget in (row, name, *row.winfo_children()):
            widget.bind("<Button-1>", lambda e, n=flow["name"]: self.select(n))
            widget.bind("<Enter>", lambda e: hover(True))
            widget.bind("<Leave>", lambda e: hover(False))
            widget.configure(cursor="hand2")
        return row

    def _apply_filter(self):
        query = self.filter_entry.get().strip()
        for _, widget, _ in self.rows:
            widget.pack_forget()
        self.no_match.pack_forget()
        shown = {r[2]["name"] for r in self.rows if r[2] and (not query or _matches(r[2], query))}
        families = {r[0] for r in self.rows if r[2] and r[2]["name"] in shown}
        for family, widget, flow in self.rows:
            if flow is None and family in families:
                widget.pack(fill="x", padx=8, pady=(12, 2))
            elif flow is not None and flow["name"] in shown:
                widget.pack(fill="x", padx=2, pady=1)
        if not shown:
            self.no_match.pack(fill="x", padx=8, pady=16)

    # ── Search (the Help tab's search bar) ───────────────────────────────────

    def search(self, query):
        """The names of the transactions that match `query`, in display order."""
        order = {family: i for i, family in enumerate(self.families)}
        flows = sorted(self.flows, key=lambda f: order.get(f["family"], len(order)))
        return [f["name"] for f in flows if query and _matches(f, query)]

    # ── Detail ────────────────────────────────────────────────────────────────

    def select(self, name):
        if self.selected in self.buttons:
            old = self.buttons[self.selected]
            old.configure(fg_color="transparent")
            old.name_label.configure(text_color=COLORS["text"], font=FONTS["main"])
        self.selected = name
        if name in self.buttons:
            row = self.buttons[name]
            row.configure(fg_color=COLORS["primary_soft"])
            row.name_label.configure(text_color=COLORS["primary_hover"], font=FONTS["main_bold"])
        flow = next(f for f in self.flows if f["name"] == name)
        for child in self.detail.winfo_children():
            child.destroy()
        self._render(flow)
        self.detail._parent_canvas.yview_moveto(0)

    def _section(self, title):
        section_label(self.detail, title).pack(fill="x", padx=20, pady=(18, 6))

    def _render(self, flow):
        full_only = flow["single"] is None
        head = ctk.CTkFrame(self.detail, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 0))
        section_label(head, flow["family"]).pack(anchor="w")
        title = ctk.CTkFrame(head, fg_color="transparent")
        title.pack(fill="x", pady=(2, 0))
        ctk.CTkLabel(title, text=flow["name"], font=(FONTS["code"][0], 18), text_color=COLORS["text"],
                     anchor="w").pack(side="left")
        button(title, "Copy name", lambda: self._copy(flow["name"]), "ghost", width=90, height=28).pack(
            side="left", padx=(8, 0))
        badges = ctk.CTkFrame(head, fg_color="transparent")
        badges.pack(anchor="w", pady=(6, 0))
        self._badge(badges, flow["protocol"], "bg_head", "text")
        if flow["kind"] == "assertion":
            self._badge(badges, "Assertion tab only", "warning_soft", "warning")
        elif full_only:
            self._badge(badges, "Full scenario only", "warning_soft", "warning")
        else:
            self._badge(badges, "Full scenario + Single API", "success_soft", "success")

        if flow["kind"] == "coc":
            self._section("Build the chain in the name")
            muted(self.detail, f"Example: {flow['example']}", font=FONTS["code"]).pack(fill="x", padx=20)

        self._section({"coc": "Full scenario sends (for the example)", "assertion": "Sends"}.get(
            flow["kind"], "Full scenario sends"))
        self._chain(flow)

        if flow["kind"] != "assertion":
            self._section("Single API sends")
            if full_only:
                self._box("Not supported: the run fails with \"Please use full scenario for this transaction type\".",
                          "warning_soft", "warning")
            elif flow["steps"]:
                self._box(f"{flow['single']}\nNo steps are sent; their Precondition entries are accepted and not "
                          "used.", "bg_field", "text")
            else:
                self._box(f"{flow['single']}\nThe same as full scenario: nothing runs before this transaction.",
                          "bg_field", "text")

        self._section("Precondition column accepts")
        if flow["kind"] == "assertion":
            self._box("A list of lines, not prefixes. The last line names the transaction to run first; the lines "
                      "above it are that transaction's own Precondition.", "bg_field", "text")
        elif not flow["prefixes"]:
            self._box("Leave it empty. Nothing runs before this transaction, so any entry fails the row.",
                      "bg_field", "text")
        else:
            grid = ctk.CTkFrame(self.detail, fg_color="transparent")
            grid.pack(fill="x", padx=20)
            steps = [s["name"] for s in flow["steps"]]
            for i, prefix in enumerate(flow["prefixes"]):
                grid.grid_columnconfigure(i % 2, weight=1, uniform="prefix")
                step = "your steps in brackets" if prefix == "Coc<Step>" else (steps[i] if i < len(steps) else "")
                cell = card(grid, fg_color=COLORS["bg_card"])
                cell.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0, 6), pady=3)
                ctk.CTkLabel(cell, text=f"{prefix}.<path>=<value>", font=FONTS["code"],
                             text_color=COLORS["primary"], anchor="w").pack(side="left", padx=10, pady=6)
                muted(cell, step).pack(side="right", padx=10)

        if flow["kind"] == "coc":
            self._section("Steps you can put in brackets")
            grid = ctk.CTkFrame(self.detail, fg_color="transparent")
            grid.pack(fill="x", padx=20)
            for i, step in enumerate(self.coc_steps):
                grid.grid_columnconfigure(i % 3, weight=1, uniform="coc")
                cell = ctk.CTkFrame(grid, fg_color="transparent")
                cell.grid(row=i // 3, column=i % 3, sticky="w", pady=2)
                ctk.CTkLabel(cell, text=step["name"], font=FONTS["code"], text_color=COLORS["text"]).pack(side="left")
                muted(cell, f"  {step['prefix']}.").pack(side="left")

        if flow["kind"] == "assertion":
            self._section("Copied from the transaction run first")
            muted(self.detail, flow["copies"], font=FONTS["main"], text_color=COLORS["text"],
                  wraplength=620).pack(fill="x", padx=20)

        self._section("Example Excel row")
        self._example(flow)

        if flow.get("note"):
            self._section("Good to know")
            self._box(flow["note"], "warning_soft", "text")
        ctk.CTkFrame(self.detail, fg_color="transparent", height=16).pack()

    def _chain(self, flow):
        frame = ctk.CTkFrame(self.detail, fg_color="transparent")
        frame.pack(fill="x", padx=20)
        for i, step in enumerate(flow["steps"], 1):
            row = card(frame, fg_color=COLORS["bg_field"])
            row.pack(fill="x", pady=0)
            ctk.CTkLabel(row, text=str(i), width=26, height=26, corner_radius=13, fg_color=COLORS["bg_head"],
                         font=FONTS["small_bold"], text_color=COLORS["text_sub"]).pack(side="left", padx=(10, 10),
                                                                                        pady=8)
            ctk.CTkLabel(row, text=step["name"], font=FONTS["main"], text_color=COLORS["text"],
                         anchor="w").pack(side="left")
            prefix = f"{step['prefix']}." if step["prefix"] else "its own lines"
            ctk.CTkLabel(row, text=prefix, font=FONTS["code"], text_color=COLORS["primary"], fg_color=COLORS[
                "primary_soft"], corner_radius=4).pack(side="right", padx=10)
            ctk.CTkLabel(frame, text="↓", font=FONTS["main"], text_color=COLORS["text_faint"], height=18).pack()
        last = ctk.CTkFrame(frame, fg_color=COLORS["primary"], corner_radius=8)
        last.pack(fill="x")
        ctk.CTkLabel(last, text="Request under test", font=FONTS["small"], text_color=COLORS["on_primary"],
                     anchor="w").pack(side="left", padx=(12, 10), pady=9)
        ctk.CTkLabel(last, text=flow["request"], font=FONTS["main_bold"], text_color=COLORS["on_primary"],
                     anchor="w").pack(side="left")
        ctk.CTkLabel(last, text="takes the row's Test Data", font=FONTS["small"], text_color=COLORS["on_primary"]
                     ).pack(side="right", padx=12)

    def _example(self, flow):
        if flow["kind"] == "coc":
            name, precondition = flow["example"], "CocSubmitted.<path>=<value>"
        elif flow["kind"] == "assertion":
            name, precondition = flow["name"], "PersonRegister.<path>=<value>\nprior authorization"
        else:
            name = flow["name"]
            precondition = f"{flow['prefixes'][0]}.<path>=<value>" if flow["prefixes"] else "(empty)"
        table = card(self.detail)
        table.pack(fill="x", padx=20)
        for col, (head, value) in enumerate((("Transaction Type", name), ("Precondition", precondition),
                                             ("Test Data", "<path>=<value>"))):
            table.grid_columnconfigure(col, weight=1, uniform="example")
            ctk.CTkLabel(table, text=head, font=FONTS["small_bold"], text_color=COLORS["text_sub"], anchor="w",
                         fg_color=COLORS["bg_head"]).grid(row=0, column=col, sticky="ew", padx=1, pady=(1, 0),
                                                         ipadx=8, ipady=4)
            ctk.CTkLabel(table, text=value, font=FONTS["code"], anchor="nw", justify="left", wraplength=290,
                         text_color=COLORS["primary"] if col == 1 else COLORS["text"]).grid(
                row=1, column=col, sticky="new", padx=9, pady=8)

    def _badge(self, parent, text, bg, fg):
        ctk.CTkLabel(parent, text=f"  {text}  ", font=FONTS["small_bold"], fg_color=COLORS[bg], text_color=COLORS[fg],
                     corner_radius=10, height=24).pack(side="left", padx=(0, 6))

    def _box(self, text, bg, fg):
        box = ctk.CTkFrame(self.detail, fg_color=COLORS[bg], corner_radius=8)
        box.pack(fill="x", padx=20)
        ctk.CTkLabel(box, text=text, font=FONTS["main"], text_color=COLORS[fg], anchor="w", justify="left",
                     wraplength=640).pack(fill="x", padx=12, pady=9)

    def _copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)
