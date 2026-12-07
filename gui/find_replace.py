"""
Find / Replace bar for CTkTextbox widgets.

Attach with ``FindReplaceBar.attach(textbox)``: Ctrl+F opens find, Ctrl+H opens
find + replace. Enter / Shift+Enter step through matches, Escape closes the bar.
"""

import tkinter as tk
import customtkinter as ctk
from .theme import COLORS, FONTS, button, c


class FindReplaceBar(ctk.CTkFrame):
    MATCH_TAG = "find_match"
    CURRENT_TAG = "find_current"

    def __init__(self, textbox):
        super().__init__(textbox.master, fg_color=COLORS["bg_head"], corner_radius=6)
        self.textbox = textbox
        self.text = textbox._textbox  # underlying tk.Text
        self.pack_info_kwargs = textbox.pack_info()
        self.matches = []
        self.current = -1
        self.visible = False

        self.find_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        self.case_var = tk.BooleanVar(value=False)
        self.find_var.trace_add("write", lambda *_: self.refresh(keep_position=False))
        self.case_var.trace_add("write", lambda *_: self.refresh(keep_position=False))

        self._build()
        self._configure_tags()

    @classmethod
    def attach(cls, textbox):
        """Create a bar for ``textbox`` and bind its keyboard shortcuts."""
        bar = cls(textbox)
        bar.text.bind("<Control-f>", lambda e: bar.show(replace=False))
        bar.text.bind("<Control-F>", lambda e: bar.show(replace=False))
        bar.text.bind("<Control-h>", lambda e: bar.show(replace=True))
        bar.text.bind("<Control-H>", lambda e: bar.show(replace=True))
        bar.text.bind("<Escape>", lambda e: bar.hide() if bar.visible else None, add="+")
        return bar

    # ── Layout ──────────────────────────────────────────────────────────────

    def _build(self):
        find_row = ctk.CTkFrame(self, fg_color="transparent")
        find_row.pack(fill="x", padx=8, pady=(6, 3))

        self.find_entry = ctk.CTkEntry(find_row, textvariable=self.find_var, placeholder_text="Find",
                                       font=FONTS["code"], height=28)
        self.find_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.count_label = ctk.CTkLabel(find_row, text="", font=FONTS["small"],
                                        text_color=COLORS["text_sub"], width=80)
        self.count_label.pack(side="left", padx=(0, 6))

        ctk.CTkCheckBox(find_row, text="Aa", variable=self.case_var, font=FONTS["small"],
                        width=20, checkbox_width=18, checkbox_height=18).pack(side="left", padx=(0, 6))
        button(find_row, "↑", self.find_prev, "secondary", width=30, height=28).pack(side="left", padx=(0, 4))
        button(find_row, "↓", self.find_next, "secondary", width=30, height=28).pack(side="left", padx=(0, 4))
        self.toggle_btn = button(find_row, "Replace", self._toggle_replace, "ghost", width=70, height=28,
                                 font=FONTS["small"])
        self.toggle_btn.pack(side="left", padx=(0, 4))
        button(find_row, "✕", self.hide, "ghost", width=28, height=28).pack(side="left")

        self.replace_row = ctk.CTkFrame(self, fg_color="transparent")
        self.replace_entry = ctk.CTkEntry(self.replace_row, textvariable=self.replace_var,
                                          placeholder_text="Replace with", font=FONTS["code"], height=28)
        self.replace_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        button(self.replace_row, "Replace", self.replace_current, "secondary", width=80, height=28,
               font=FONTS["small"]).pack(side="left", padx=(0, 4))
        button(self.replace_row, "Replace all", self.replace_all, "secondary", width=90, height=28,
               font=FONTS["small"]).pack(side="left")

        for entry in (self.find_entry, self.replace_entry):
            entry.bind("<Escape>", lambda e: self.hide())
        self.find_entry.bind("<Return>", lambda e: self.find_next())
        self.find_entry.bind("<Shift-Return>", lambda e: self.find_prev())
        self.replace_entry.bind("<Return>", lambda e: self.replace_current())

    def _configure_tags(self):
        self.text.tag_configure(self.MATCH_TAG, background=c("warning_soft"))
        self.text.tag_configure(self.CURRENT_TAG, background=c("warning"), foreground=c("bg_card"))
        self.text.tag_raise(self.CURRENT_TAG)

    # ── Show / hide ─────────────────────────────────────────────────────────

    def show(self, replace=False):
        if not self.visible:
            self.pack(fill="x", padx=self.pack_info_kwargs.get("padx", 0), pady=(0, 6),
                      before=self.textbox)
            self.visible = True
        self._set_replace_visible(replace or self.replace_row.winfo_ismapped())

        # Seed the search with the current selection, if any
        try:
            selected = self.text.get("sel.first", "sel.last")
            if selected and "\n" not in selected:
                self.find_var.set(selected)
        except tk.TclError:
            pass

        self._configure_tags()  # pick up appearance-mode changes
        self.refresh(keep_position=False)
        self.find_entry.focus_set()
        self.find_entry.select_range(0, "end")
        return "break"

    def hide(self):
        self.pack_forget()
        self.visible = False
        self._clear_tags()
        self.text.focus_set()
        return "break"

    def _toggle_replace(self):
        self._set_replace_visible(not self.replace_row.winfo_ismapped())

    def _set_replace_visible(self, visible):
        if visible and not self.replace_row.winfo_ismapped():
            self.replace_row.pack(fill="x", padx=8, pady=(0, 6))
        elif not visible and self.replace_row.winfo_ismapped():
            self.replace_row.pack_forget()

    # ── Searching ───────────────────────────────────────────────────────────

    def _clear_tags(self):
        self.text.tag_remove(self.MATCH_TAG, "1.0", "end")
        self.text.tag_remove(self.CURRENT_TAG, "1.0", "end")

    def _collect_matches(self):
        pattern = self.find_var.get()
        matches = []
        if not pattern:
            return matches
        count = tk.IntVar()
        index = "1.0"
        while True:
            index = self.text.search(pattern, index, stopindex="end", count=count,
                                     nocase=not self.case_var.get())
            if not index or count.get() == 0:
                break
            end = f"{index}+{count.get()}c"
            matches.append((index, self.text.index(end)))
            index = end
        return matches

    def refresh(self, keep_position=True):
        """Re-run the search and re-highlight all matches."""
        anchor = self.matches[self.current][0] if keep_position and 0 <= self.current < len(self.matches) else None
        self._clear_tags()
        self.matches = self._collect_matches()
        for start, end in self.matches:
            self.text.tag_add(self.MATCH_TAG, start, end)

        if not self.matches:
            self.current = -1
        else:
            # Pick the first match at/after the anchor (or the cursor)
            ref = anchor or self.text.index("insert")
            self.current = next((i for i, (s, _) in enumerate(self.matches)
                                 if self.text.compare(s, ">=", ref)), 0)
        self._show_current()

    def _show_current(self):
        self.text.tag_remove(self.CURRENT_TAG, "1.0", "end")
        if self.current >= 0:
            start, end = self.matches[self.current]
            self.text.tag_add(self.CURRENT_TAG, start, end)
            self.text.see(start)
            self.count_label.configure(text=f"{self.current + 1} of {len(self.matches)}",
                                       text_color=COLORS["text_sub"])
        elif self.find_var.get():
            self.count_label.configure(text="No results", text_color=COLORS["danger"])
        else:
            self.count_label.configure(text="")

    def find_next(self):
        if self.matches:
            self.current = (self.current + 1) % len(self.matches)
            self._show_current()
        return "break"

    def find_prev(self):
        if self.matches:
            self.current = (self.current - 1) % len(self.matches)
            self._show_current()
        return "break"

    # ── Replacing ───────────────────────────────────────────────────────────

    def replace_current(self):
        if self.current < 0:
            return "break"
        start, end = self.matches[self.current]
        self.text.delete(start, end)
        self.text.insert(start, self.replace_var.get())
        # Continue from just after the inserted text
        self.text.mark_set("insert", f"{start}+{len(self.replace_var.get())}c")
        self.matches = []
        self.refresh(keep_position=False)
        return "break"

    def replace_all(self):
        matches = self._collect_matches()
        replacement = self.replace_var.get()
        for start, end in reversed(matches):
            self.text.delete(start, end)
            self.text.insert(start, replacement)
        self.refresh(keep_position=False)
        if matches:
            self.count_label.configure(text=f"Replaced {len(matches)}", text_color=COLORS["success"])
        return "break"
