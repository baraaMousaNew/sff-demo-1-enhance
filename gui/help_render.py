"""Draws a Help page from structured content (gui/help_pages/*.py).

A page is a dict: id, title, group, hint, intro, sections. A section has a title, an optional lead and a list of
blocks, made with the small constructors below (text, cards, table, note, steps, pairs, chips, code, choice, link).

Text in any block may hold `code` spans in backticks; they are drawn in the code font and colour.
"""
import pathlib
import re
import sys
import tkinter as tk

import customtkinter as ctk

from .theme import COLORS, FONTS, c, button, card

_UI, _MONO = "Segoe UI", "Consolas"
_BODY = (_UI, 10)
_BODY_SMALL = (_UI, 9)
_CODE = (_MONO, 10)
_SPAN = re.compile(r"`([^`]+)`")


def project_file(relative):
    """A file or folder of the project, from the bundle when frozen; None when missing."""
    roots = [pathlib.Path(__file__).resolve().parent.parent]
    if getattr(sys, "frozen", False):
        roots = [pathlib.Path(getattr(sys, "_MEIPASS", "")), pathlib.Path(sys.executable).parent] + roots
    for root in roots:
        if (root / relative).exists():
            return root / relative
    return None


# ── Block constructors (used by the content modules) ─────────────────────────

def text(body):
    return {"type": "text", "body": body}


def cards(items, cols=2):
    """items: (title, body) pairs."""
    return {"type": "cards", "items": items, "cols": cols}


def table(headers, rows, weights=None, code_cols=(0,)):
    """rows: tuples of cell texts. code_cols are drawn in the code font."""
    return {"type": "table", "headers": headers, "rows": rows, "weights": weights or [1] * len(headers),
            "code_cols": code_cols}


def note(body, kind="info"):
    """kind: info (blue) or warn (amber)."""
    return {"type": "note", "body": body, "kind": kind}


def steps(items):
    """items: (title, detail) pairs, drawn as numbered steps."""
    return {"type": "steps", "items": items}


def pairs(items, label=None):
    """items: (code, explanation) pairs, one row each: a worked example taken apart."""
    return {"type": "pairs", "items": items, "label": label}


def chips(items, label=None):
    return {"type": "chips", "items": items, "label": label}


def code(body, label=None):
    return {"type": "code", "body": body, "label": label}


def choice(label, options):
    """options: (name, [blocks]) pairs; a row of buttons shows one option's blocks at a time."""
    return {"type": "choice", "label": label, "options": options}


def link(label, page):
    return {"type": "link", "label": label, "page": page}


def plain(value):
    """Searchable text of a block or page, backticks removed."""
    if isinstance(value, str):
        return value.replace("`", "")
    if isinstance(value, dict):
        return " ".join(plain(v) for k, v in value.items() if k not in ("type", "kind", "cols", "weights",
                                                                         "code_cols", "page", "id"))
    if isinstance(value, (list, tuple)):
        return " ".join(plain(v) for v in value)
    return ""


# ── Rich text ────────────────────────────────────────────────────────────────

class RichText(tk.Text):
    """Read-only wrapping text that is exactly as tall as its content. `code` spans use the code font."""

    def __init__(self, parent, body, bg="bg_card", fg="text", font=_BODY, mono=False):
        super().__init__(parent, wrap="word", height=1, width=1, borderwidth=0, highlightthickness=0,
                         padx=0, pady=0, bg=c(bg), fg=c(fg), font=_CODE if mono else font, cursor="arrow",
                         selectbackground=c("primary_soft"), selectforeground=c("text"),
                         spacing1=1, spacing3=1, insertwidth=0)
        self.tag_config("code", font=_CODE, foreground=c("code_tag"))
        self.tag_config("match", background=c("warning"), foreground=c("bg_card"))
        if mono:
            self.insert("end", body, "code")
        else:
            pos = 0
            for m in _SPAN.finditer(body):
                self.insert("end", body[pos:m.start()])
                self.insert("end", m.group(1), "code")
                pos = m.end()
            self.insert("end", body[pos:])
        self.configure(state="disabled")
        self._width = None
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event):
        if event.width != self._width:
            self._width = event.width
            self.after_idle(self._fit)

    def _fit(self):
        try:
            lines = self.count("1.0", "end-1c", "displaylines")
        except tk.TclError:
            return
        lines = max(1, (lines[0] if isinstance(lines, tuple) else lines or 0) + 1)
        if int(self.cget("height")) != lines:
            self.configure(height=lines)

    def highlight(self, query):
        self.tag_remove("match", "1.0", "end")
        if not query:
            return False
        pos = self.search(query, "1.0", stopindex="end", nocase=True)
        if pos:
            self.tag_add("match", pos, f"{pos}+{len(query)}c")
        return bool(pos)


# ── Page ─────────────────────────────────────────────────────────────────────

class HelpPage(ctk.CTkScrollableFrame):
    """One structured Help page. navigate(page_id) is called by link blocks."""

    def __init__(self, parent, page, navigate):
        super().__init__(parent, fg_color="transparent")
        self.page, self.navigate = page, navigate
        self.texts = []          # every RichText, for search highlighting
        self.anchors = []        # (searchable text, widget to scroll to, reveal callback or None)
        self._build_intro()
        for number, section in enumerate(page["sections"], 1):
            self._build_section(number, section)

    # search ------------------------------------------------------------------

    def search(self, query):
        """Indexes into self.anchors whose text contains query."""
        q = query.lower()
        return [i for i, (txt, _, _) in enumerate(self.anchors) if q in txt.lower()]

    def show(self, index, query):
        txt, widget, reveal = self.anchors[index]
        if reveal:
            reveal()
        self.update_idletasks()
        for t in self.texts:
            t.highlight(query)
        self._scroll_to(widget, 24)

    def clear_highlight(self):
        for t in self.texts:
            t.highlight("")

    # layout ------------------------------------------------------------------

    def _rich(self, parent, body, **kw):
        widget = RichText(parent, body, **kw)
        self.texts.append(widget)
        return widget

    def _build_intro(self):
        box = card(self)
        box.pack(fill="x", padx=(0, 8), pady=(0, 12))
        ctk.CTkLabel(box, text=self.page["group"].upper(), font=FONTS["label"], text_color=COLORS["text_sub"],
                     anchor="w").pack(fill="x", padx=20, pady=(16, 0))
        ctk.CTkLabel(box, text=self.page["title"], font=FONTS["title"], text_color=COLORS["text"],
                     anchor="w").pack(fill="x", padx=20)
        intro = self._rich(box, self.page["intro"], fg="text_sub", font=(_UI, 11))
        intro.pack(fill="x", padx=20, pady=(4, 12))
        self.anchors.append((self.page["title"] + " " + plain(self.page["intro"]), box, None))
        toc = ctk.CTkFrame(box, fg_color="transparent")
        toc.pack(fill="x", padx=18, pady=(0, 16))
        self._section_frames = []
        for i, section in enumerate(self.page["sections"]):
            button(toc, section["title"], lambda i=i: self._jump(i), "secondary", height=28,
                   width=len(section["title"]) * 7 + 28, corner_radius=14, font=FONTS["small"]).grid(
                row=i // 5, column=i % 5, sticky="w", padx=(0, 6), pady=(0, 6))

    def _jump(self, i):
        self.update_idletasks()
        self._scroll_to(self._section_frames[i], 8)

    def _scroll_to(self, widget, margin):
        """Scroll so widget's top is just below the top of the view."""
        top = widget.winfo_rooty() - self.winfo_rooty()
        self._parent_canvas.yview_moveto(max(0.0, (top - margin) / max(1, self.winfo_height())))

    def _build_section(self, number, section):
        box = card(self)
        box.pack(fill="x", padx=(0, 8), pady=(0, 12))
        self._section_frames.append(box)
        head = ctk.CTkFrame(box, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))
        ctk.CTkLabel(head, text=str(number), width=24, height=24, corner_radius=12, fg_color=COLORS["primary_soft"],
                     text_color=COLORS["primary"], font=FONTS["small_bold"]).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(head, text=section["title"], font=FONTS["header"], text_color=COLORS["text"],
                     anchor="w").pack(side="left")
        self.anchors.append((section["title"] + " " + plain(section.get("lead", "")), box, None))
        if section.get("lead"):
            self._rich(box, section["lead"], fg="text_sub").pack(fill="x", padx=20, pady=(2, 4))
        body = ctk.CTkFrame(box, fg_color="transparent")
        body.pack(fill="x", padx=20, pady=(6, 18))
        self._blocks(body, section["blocks"])

    def _blocks(self, parent, blocks, reveal=None):
        for block in blocks:
            widget = getattr(self, "_b_" + block["type"])(parent, block, reveal)
            widget.pack(fill="x", pady=(0, 10))

    def _caption(self, parent, txt):
        return ctk.CTkLabel(parent, text=txt.upper(), font=FONTS["label"], text_color=COLORS["text_sub"],
                            anchor="w")

    def _index(self, value, widget, reveal):
        self.anchors.append((plain(value), widget, reveal))

    # blocks ------------------------------------------------------------------

    def _b_text(self, parent, b, reveal):
        widget = self._rich(parent, b["body"], bg="bg_card")
        self._index(b["body"], widget, reveal)
        return widget

    def _b_note(self, parent, b, reveal):
        warn = b["kind"] == "warn"
        bg = "warning_soft" if warn else "primary_soft"
        box = ctk.CTkFrame(parent, fg_color=COLORS[bg], corner_radius=8)
        self._rich(box, b["body"], bg=bg).pack(fill="x", padx=14, pady=10)
        self._index(b["body"], box, reveal)
        return box

    def _b_cards(self, parent, b, reveal):
        grid = ctk.CTkFrame(parent, fg_color="transparent")
        cols = b["cols"]
        for i in range(cols):
            grid.grid_columnconfigure(i, weight=1, uniform="cards")
        for i, (title, body) in enumerate(b["items"]):
            box = ctk.CTkFrame(grid, fg_color=COLORS["bg_card"], border_width=1, border_color=COLORS["line"],
                               corner_radius=8)
            box.grid(row=i // cols, column=i % cols, sticky="nsew", padx=(0 if i % cols == 0 else 6, 0), pady=(0, 8))
            ctk.CTkLabel(box, text=title, font=FONTS["main_bold"], text_color=COLORS["text"],
                         anchor="w").pack(fill="x", padx=14, pady=(10, 0))
            self._rich(box, body, fg="text_sub").pack(fill="x", padx=14, pady=(2, 12))
            self._index((title, body), box, reveal)
        return grid

    def _b_table(self, parent, b, reveal):
        box = ctk.CTkFrame(parent, fg_color=COLORS["bg_card"], border_width=1, border_color=COLORS["line"],
                           corner_radius=8)
        inner = ctk.CTkFrame(box, fg_color="transparent")
        inner.pack(fill="x", padx=1, pady=1)
        for i, w in enumerate(b["weights"]):
            inner.grid_columnconfigure(i, weight=w, uniform="col")
        for i, h in enumerate(b["headers"]):
            cell = ctk.CTkFrame(inner, fg_color=COLORS["bg_head"], corner_radius=0)
            cell.grid(row=0, column=i, sticky="nsew")
            ctk.CTkLabel(cell, text=h.upper(), font=FONTS["label"], text_color=COLORS["text_sub"],
                         anchor="w").pack(fill="x", padx=12, pady=6)
        for r, row in enumerate(b["rows"], 1):
            for i, value in enumerate(row):
                cell = ctk.CTkFrame(inner, fg_color="transparent", corner_radius=0)
                cell.grid(row=r, column=i, sticky="nsew")
                self._rich(cell, value, mono=i in b["code_cols"],
                           fg="text" if i in b["code_cols"] or i == 0 else "text_sub").pack(fill="x", padx=12, pady=7)
            if r < len(b["rows"]):
                ctk.CTkFrame(inner, height=1, fg_color=COLORS["line"], corner_radius=0).grid(
                    row=r, column=0, columnspan=len(row), sticky="sew")
            self._index(row, inner.grid_slaves(row=r, column=0)[-1], reveal)
        return box

    def _b_steps(self, parent, b, reveal):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        for n, (title, detail) in enumerate(b["items"], 1):
            row = ctk.CTkFrame(frame, fg_color="transparent")
            row.pack(fill="x", pady=(0, 8))
            ctk.CTkLabel(row, text=str(n), width=26, height=26, corner_radius=13, fg_color=COLORS["primary"],
                         text_color=COLORS["on_primary"], font=FONTS["small_bold"]).pack(side="left", anchor="n")
            col = ctk.CTkFrame(row, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True, padx=(12, 0))
            ctk.CTkLabel(col, text=title, font=FONTS["main_bold"], text_color=COLORS["text"],
                         anchor="w").pack(fill="x")
            if detail:
                self._rich(col, detail, fg="text_sub").pack(fill="x")
            self._index((title, detail), row, reveal)
        return frame

    def _b_pairs(self, parent, b, reveal):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        if b.get("label"):
            self._caption(frame, b["label"]).pack(fill="x", pady=(0, 6))
        for left, right in b["items"]:
            row = ctk.CTkFrame(frame, fg_color=COLORS["bg_card"], border_width=1, border_color=COLORS["line"],
                               corner_radius=8)
            row.pack(fill="x", pady=(0, 6))
            row.grid_columnconfigure(0, weight=2, uniform="pair")
            row.grid_columnconfigure(1, weight=3, uniform="pair")
            self._rich(row, left, mono=True).grid(row=0, column=0, sticky="ew", padx=(14, 8), pady=9)
            self._rich(row, right).grid(row=0, column=1, sticky="ew", padx=(8, 14), pady=9)
            self._index((left, right), row, reveal)
        return frame

    def _b_chips(self, parent, b, reveal, per_row=8):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        if b.get("label"):
            self._caption(frame, b["label"]).pack(fill="x", pady=(0, 6))
        grid = ctk.CTkFrame(frame, fg_color="transparent")
        grid.pack(fill="x")
        for i, item in enumerate(b["items"]):
            ctk.CTkLabel(grid, text=item, font=FONTS["code"], fg_color=COLORS["bg_field"], corner_radius=6,
                         text_color=COLORS["code_tag"], height=26).grid(
                row=i // per_row, column=i % per_row, sticky="w", padx=(0, 6), pady=(0, 6), ipadx=6)
        self._index(b["items"], frame, reveal)
        return frame

    def _b_code(self, parent, b, reveal):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        head = ctk.CTkFrame(frame, fg_color="transparent")
        head.pack(fill="x")
        if b.get("label"):
            self._caption(head, b["label"]).pack(side="left")
        box = ctk.CTkFrame(frame, fg_color=COLORS["bg_field"], border_width=1, border_color=COLORS["line"],
                           corner_radius=8)
        box.pack(fill="x", pady=(4, 0))
        self._rich(box, b["body"], bg="bg_field", mono=True).pack(side="left", fill="x", expand=True,
                                                                     padx=14, pady=10)
        button(box, "Copy", lambda: self._copy(b["body"]), "ghost", width=56, height=26).pack(
            side="right", anchor="n", padx=6, pady=6)
        self._index(b["body"], frame, reveal)
        return frame

    def _copy(self, value):
        self.clipboard_clear()
        self.clipboard_append(value)

    def _b_link(self, parent, b, reveal):
        return button(parent, b["label"] + "  →", lambda: self.navigate(b["page"]), "ghost", anchor="w")

    def _b_choice(self, parent, b, reveal):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        if b.get("label"):
            self._caption(frame, b["label"]).pack(fill="x", pady=(0, 6))
        bar = ctk.CTkFrame(frame, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 10))
        panels, buttons = {}, {}

        def pick(name):
            for n, p in panels.items():
                p.pack_forget()
                buttons[n].configure(**_chip_style(n == name))
            panels[name].pack(fill="x")

        for name, blocks in b["options"]:
            buttons[name] = button(bar, name, lambda n=name: pick(n), "secondary", height=30, corner_radius=15)
            buttons[name].pack(side="left", padx=(0, 6))
            panels[name] = ctk.CTkFrame(frame, fg_color="transparent")
            self._blocks(panels[name], blocks, reveal=lambda n=name: pick(n))
        pick(b["options"][0][0])
        return frame


def _chip_style(selected):
    if selected:
        return dict(fg_color=COLORS["primary"], hover_color=COLORS["primary_hover"], text_color=COLORS["on_primary"],
                    border_color=COLORS["primary"])
    return dict(fg_color=COLORS["bg_card"], hover_color=COLORS["bg_head"], text_color=COLORS["text"],
                border_color=COLORS["line"])
