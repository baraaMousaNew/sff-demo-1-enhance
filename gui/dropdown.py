"""
Themed dropdown list for CTkOptionMenu and CTkComboBox.

CTk opens these as a native tk.Menu, which on Windows keeps the system border,
spacing and font. install() swaps it for a popup drawn in the app theme, so every
option menu and combobox in the app gets it without per-widget changes.
"""

import tkinter as tk

import customtkinter as ctk

from .theme import COLORS, FONTS, c

_ROW_HEIGHT = 30
_MAX_VISIBLE_ROWS = 10


class DropdownPopup:
    """Borderless list under a widget. Click outside or Escape closes it; arrows and Enter select."""

    _current = None  # only one popup open at a time

    def __init__(self, widget, values, command, selected=None):
        if DropdownPopup._current is not None:
            DropdownPopup._current.close()
        DropdownPopup._current = self

        self.widget = widget
        self.values = list(values)
        self.command = command
        self.selected = self.values.index(selected) if selected in self.values else -1
        self.index = -1
        self.rows = []

        self.win = tk.Toplevel(widget, bg=c("line"))
        self.win.withdraw()
        self.win.overrideredirect(True)
        try:
            self.win.attributes("-topmost", True)
        except tk.TclError:
            pass

        scroll = len(self.values) > _MAX_VISIBLE_ROWS
        if scroll:
            self.inner = ctk.CTkScrollableFrame(self.win, fg_color=COLORS["bg_card"], corner_radius=0,
                                                height=_MAX_VISIBLE_ROWS * _ROW_HEIGHT)
            self.inner.pack(fill="both", expand=True, padx=1, pady=1)
        else:
            outer = ctk.CTkFrame(self.win, fg_color=COLORS["bg_card"], corner_radius=0)
            outer.pack(fill="both", expand=True, padx=1, pady=1)
            self.inner = ctk.CTkFrame(outer, fg_color="transparent", corner_radius=0)
            self.inner.pack(fill="both", expand=True, padx=4, pady=4)

        for i, value in enumerate(self.values):
            row = ctk.CTkButton(self.inner, text=str(value), anchor="w", height=_ROW_HEIGHT - 2,
                                corner_radius=4, border_width=0,
                                font=FONTS["main_bold"] if i == self.selected else FONTS["main"],
                                fg_color="transparent", hover_color=COLORS["primary_soft"],
                                text_color=COLORS["text"],
                                command=lambda v=value: self.choose(v))
            row.pack(fill="x", pady=1)
            row.bind("<Enter>", lambda e, i=i: self._highlight(i), add="+")
            self.rows.append(row)
        self._highlight(self.selected)

        self._place(scroll)
        self.win.deiconify()
        self.win.bind("<Escape>", lambda e: self.close())
        self.win.bind("<Up>", lambda e: self._move(-1))
        self.win.bind("<Down>", lambda e: self._move(1))
        self.win.bind("<Return>", lambda e: self._choose_highlighted())
        self.win.bind("<KP_Enter>", lambda e: self._choose_highlighted())
        self.win.bind("<ButtonPress-1>", self._on_click, add="+")
        self.win.after(10, self._grab)

        self._anchor = (widget.winfo_rootx(), widget.winfo_rooty())
        self._watch()

    def _watch(self):
        """Close if the widget is destroyed, hidden, or its window moves."""
        try:
            if not self.win.winfo_exists():
                return
            gone = not self.widget.winfo_exists() or not self.widget.winfo_ismapped()
            moved = (self.widget.winfo_rootx(), self.widget.winfo_rooty()) != self._anchor
        except tk.TclError:
            gone, moved = True, False
        if gone or moved:
            self.close()
        else:
            self.win.after(200, self._watch)

    def _place(self, scroll):
        self.win.update_idletasks()
        width = max(self.win.winfo_reqwidth(), self.widget.winfo_width())
        height = self.win.winfo_reqheight()
        x = self.widget.winfo_rootx()
        below = self.widget.winfo_rooty() + self.widget.winfo_height() + 2
        if below + height > self.widget.winfo_screenheight() - 40:
            y = max(0, self.widget.winfo_rooty() - height - 2)  # not enough room: open upwards
        else:
            y = below
        x = min(x, self.widget.winfo_screenwidth() - width)
        self.win.geometry(f"{width}x{height}+{x}+{y}")
        if scroll and self.selected > 0:
            self.win.update_idletasks()
            self.inner._parent_canvas.yview_moveto(max(0, self.selected - 2) / len(self.values))

    def _grab(self):
        try:
            self.win.grab_set()
            self.win.focus_force()
        except tk.TclError:
            pass

    def _on_click(self, event):
        # With the grab on, clicks anywhere in the app arrive here; close if outside the popup
        x, y = event.x_root, event.y_root
        wx, wy = self.win.winfo_rootx(), self.win.winfo_rooty()
        if not (wx <= x < wx + self.win.winfo_width() and wy <= y < wy + self.win.winfo_height()):
            self.close()

    def _highlight(self, index):
        if 0 <= self.index < len(self.rows):
            self.rows[self.index].configure(fg_color="transparent")
        if 0 <= index < len(self.rows):
            self.rows[index].configure(fg_color=COLORS["primary_soft"])
        self.index = index

    def _move(self, step):
        if self.values:
            self._highlight((self.index + step) % len(self.values))

    def _choose_highlighted(self):
        if 0 <= self.index < len(self.values):
            self.choose(self.values[self.index])

    def choose(self, value):
        self.close()
        self.command(value)

    def close(self):
        if DropdownPopup._current is self:
            DropdownPopup._current = None
        try:
            self.win.grab_release()
            self.win.destroy()
        except tk.TclError:
            pass


def _open_dropdown(self):
    DropdownPopup(self, self._values, self._dropdown_callback, selected=self.get())


def install():
    """Route CTkOptionMenu and CTkComboBox dropdowns through DropdownPopup."""
    ctk.CTkOptionMenu._open_dropdown_menu = _open_dropdown
    ctk.CTkComboBox._open_dropdown_menu = _open_dropdown
