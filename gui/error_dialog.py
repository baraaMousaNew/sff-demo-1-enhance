"""
Error dialog with the full, selectable error text and traceback plus a Copy button
(messagebox.showerror truncates long errors and can't be resized or copied from).
"""

import traceback

import customtkinter as ctk

from .theme import FONTS, COLORS, button
from .window_utils import allow_min_max


def show_error_details(parent, title, message, exc=None):
    """Show a resizable error window. Call from inside an except block to include the traceback."""
    details = message
    if exc is not None:
        details += "\n\n" + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    # Make invisible control characters visible (e.g. \x00 echoed back in a SOAP response)
    details = "".join(c if c in "\n\t" or ord(c) >= 32 else f"\\x{ord(c):02x}" for c in details)

    win = ctk.CTkToplevel(parent)
    win.title(title)
    win.geometry("800x450")
    win.minsize(400, 200)
    allow_min_max(win)
    win.grid_columnconfigure(0, weight=1)
    win.grid_rowconfigure(1, weight=1)

    ctk.CTkLabel(win, text=title, font=FONTS["sub_header"], text_color=COLORS["danger"],
                 anchor="w").grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 6))

    text = ctk.CTkTextbox(win, wrap="word", font=FONTS["code"], fg_color=COLORS["bg_card"])
    text.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 10))
    text.insert("1.0", details)
    # Read-only, but still selectable and copyable
    text.bind("<Key>", lambda e: None if (e.state & 0x4 and e.keysym.lower() in ("c", "a")) else "break")

    buttons = ctk.CTkFrame(win, fg_color="transparent")
    buttons.grid(row=2, column=0, sticky="e", padx=16, pady=(0, 14))

    def copy():
        win.clipboard_clear()
        win.clipboard_append(details)
        copy_btn.configure(text="Copied!")

    copy_btn = button(buttons, "Copy", copy, "secondary", width=90)
    copy_btn.pack(side="left", padx=(0, 8))
    button(buttons, "Close", win.destroy, "primary", width=90).pack(side="left")

    win.after(100, win.lift)
    win.after(150, win.focus_force)
