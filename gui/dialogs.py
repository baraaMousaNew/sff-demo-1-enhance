"""
Themed replacements for tkinter.messagebox and tkinter.simpledialog.

The native Windows dialogs ignore the app theme, so these draw the same dialogs
with CTk widgets. The call signatures match tkinter's, so a tab can switch with:

    from . import dialogs as messagebox
    from . import dialogs as simpledialog

Safe to call from a worker thread: the dialog is run on the Tk thread and the
caller waits for the answer.
"""

import threading
import tkinter as tk

import customtkinter as ctk

from .theme import COLORS, FONTS, button, c

# kind -> (glyph, glyph colour, badge colour)
_ICONS = {
    "info":     ("i", COLORS["primary"], COLORS["primary_soft"]),
    "question": ("?", COLORS["primary"], COLORS["primary_soft"]),
    "warning":  ("!", COLORS["warning"], COLORS["warning_soft"]),
    "error":    ("✕", COLORS["danger"], COLORS["danger_soft"]),
}

# Above this the message goes in a scrollable, selectable box instead of a label
_LONG_MESSAGE_CHARS = 900
_LONG_MESSAGE_LINES = 16


def _is_shown(win):
    """True if win exists, is mapped on screen and is not minimized/withdrawn."""
    try:
        return bool(win.winfo_exists()) and bool(win.winfo_viewable()) and win.wm_state() not in ("iconic", "withdrawn")
    except (tk.TclError, AttributeError):
        return False


def _default_parent():
    root = tk._get_default_root()
    # Prefer the window that has focus, so a dialog opened from another dialog stays on top of it.
    # Only if that window is actually on screen: a dialog made transient to a hidden or minimized
    # window is hidden too, and its grab then freezes the whole app with nothing visible to click.
    try:
        focused = root.focus_get()
    except (KeyError, tk.TclError):
        focused = None
    if focused is not None:
        try:
            top = focused.winfo_toplevel()
        except tk.TclError:
            top = None
        if top is not None and _is_shown(top):
            return top
    return root


def _on_ui_thread(func):
    """Run func on the Tk thread and return its result, blocking the calling thread if needed."""
    if threading.current_thread() is threading.main_thread():
        return func()
    done = threading.Event()
    result = {}

    def run():
        try:
            result["value"] = func()
        finally:
            done.set()

    tk._get_default_root().after(0, run)
    done.wait()
    return result.get("value")


def _center(win, parent):
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    try:
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
    except tk.TclError:
        px = py = 0
        pw, ph = win.winfo_screenwidth(), win.winfo_screenheight()
    if pw < 50 or ph < 50:  # parent not mapped yet
        px = py = 0
        pw, ph = win.winfo_screenwidth(), win.winfo_screenheight()
    x = max(0, px + (pw - w) // 2)
    y = max(0, py + (ph - h) // 3)
    # wm_geometry takes real pixels; CTkToplevel.geometry would rescale them
    win.wm_geometry(f"{w}x{h}+{x}+{y}")


def _drop_topmost(win):
    try:
        win.attributes("-topmost", False)
    except tk.TclError:
        pass


def _show_modal(win, parent, focus_widget):
    # Tie the dialog to its parent only when the parent is visible. A transient window copies its
    # master's state, so if the parent is minimized (e.g. the app was minimized during a long run)
    # or hidden, the dialog would never appear while its grab blocks the rest of the app.
    parent_shown = _is_shown(parent)
    _center(win, parent if parent_shown else win)
    if parent_shown:
        try:
            win.transient(parent)
        except tk.TclError:
            pass
    win.deiconify()
    win.lift()
    if not parent_shown:
        # Nothing on screen to sit on top of: bring the dialog to the front on its own
        try:
            win.attributes("-topmost", True)
            win.after(300, lambda: _drop_topmost(win))
        except tk.TclError:
            pass

    def grab():
        try:
            win.grab_set()
            win.focus_force()
            focus_widget.focus_set()
        except tk.TclError:
            pass

    win.after(50, grab)
    win.wait_window()


def _dialog(kind, title, message, buttons, default, cancel, parent=None, detail=None):
    """
    buttons: list of (label, return value, variant), left to right.
    default: value returned by Enter; cancel: value returned by Escape / closing the window.
    """
    parent = parent or _default_parent()
    if detail:
        message = f"{message}\n\n{detail}" if message else detail
    message = "" if message is None else str(message)
    answer = {"value": cancel}

    win = ctk.CTkToplevel(parent, fg_color=COLORS["bg_card"])
    win.withdraw()
    win.title(title or "")
    win.resizable(False, False)

    def close(value):
        answer["value"] = value
        try:
            win.grab_release()
        except tk.TclError:
            pass
        win.destroy()

    body = ctk.CTkFrame(win, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=22, pady=(20, 18))
    body.grid_columnconfigure(1, weight=1)

    glyph, glyph_color, badge_color = _ICONS[kind]
    ctk.CTkLabel(body, text=glyph, width=36, height=36, corner_radius=18,
                 fg_color=badge_color, text_color=glyph_color,
                 font=(FONTS["sub_header"][0], 16)).grid(row=0, column=0, rowspan=2, sticky="n", padx=(0, 14))

    ctk.CTkLabel(body, text=title or "", font=FONTS["sub_header"], text_color=COLORS["text"],
                 anchor="w", justify="left").grid(row=0, column=1, sticky="w", pady=(6, 0))

    long_message = len(message) > _LONG_MESSAGE_CHARS or message.count("\n") > _LONG_MESSAGE_LINES
    if long_message:
        box = ctk.CTkTextbox(body, width=520, height=260, wrap="word", font=FONTS["small"])
        box.insert("1.0", message)
        # Read-only, but still selectable and copyable
        box.bind("<Key>", lambda e: None if (e.state & 0x4 and e.keysym.lower() in ("c", "a")) else "break")
        box.grid(row=1, column=1, sticky="nsew", pady=(8, 0))
    elif message:
        ctk.CTkLabel(body, text=message, font=FONTS["main"], text_color=COLORS["text_sub"],
                     anchor="w", justify="left", wraplength=400).grid(row=1, column=1, sticky="w", pady=(6, 0))

    ctk.CTkFrame(win, fg_color=COLORS["line"], height=1, corner_radius=0).pack(fill="x")
    footer = ctk.CTkFrame(win, fg_color=COLORS["bg_head"], corner_radius=0)
    footer.pack(fill="x")
    row = ctk.CTkFrame(footer, fg_color="transparent")
    row.pack(side="right", padx=16, pady=12)

    focus_widget = win
    for i, (label, value, variant) in enumerate(buttons):
        b = button(row, label, lambda v=value: close(v), variant, width=88, height=32)
        b.pack(side="left", padx=(8 if i else 0, 0))
        if value == default:
            focus_widget = b

    def copy_message(_event=None):
        win.clipboard_clear()
        win.clipboard_append(message)

    win.bind("<Return>", lambda e: close(default))
    win.bind("<KP_Enter>", lambda e: close(default))
    win.bind("<Escape>", lambda e: close(cancel))
    win.bind("<Control-c>", copy_message)
    win.protocol("WM_DELETE_WINDOW", lambda: close(cancel))

    _show_modal(win, parent, focus_widget)
    return answer["value"]


def _run(*args, **kwargs):
    return _on_ui_thread(lambda: _dialog(*args, **kwargs))


def _confirm_variant(icon):
    return "warning" if icon in ("warning", "error") else "primary"


# ── tkinter.messagebox API ───────────────────────────────────────────────────

def showinfo(title=None, message=None, parent=None, detail=None, **_):
    return _run("info", title, message, [("OK", "ok", "primary")], "ok", "ok", parent, detail)


def showwarning(title=None, message=None, parent=None, detail=None, **_):
    return _run("warning", title, message, [("OK", "ok", "primary")], "ok", "ok", parent, detail)


def showerror(title=None, message=None, parent=None, detail=None, **_):
    return _run("error", title, message, [("OK", "ok", "primary")], "ok", "ok", parent, detail)


def askyesno(title=None, message=None, parent=None, icon="question", detail=None, **_):
    buttons = [("No", False, "secondary"), ("Yes", True, _confirm_variant(icon))]
    return _run(icon if icon in _ICONS else "question", title, message, buttons, True, False, parent, detail)


def askokcancel(title=None, message=None, parent=None, icon="question", detail=None, **_):
    buttons = [("Cancel", False, "secondary"), ("OK", True, _confirm_variant(icon))]
    return _run(icon if icon in _ICONS else "question", title, message, buttons, True, False, parent, detail)


def askyesnocancel(title=None, message=None, parent=None, icon="question", detail=None, **_):
    buttons = [("Cancel", None, "secondary"), ("No", False, "secondary"), ("Yes", True, _confirm_variant(icon))]
    return _run(icon if icon in _ICONS else "question", title, message, buttons, True, None, parent, detail)


# ── tkinter.simpledialog API ─────────────────────────────────────────────────

def _ask_string(title, prompt, parent=None, initialvalue=None):
    parent = parent or _default_parent()
    answer = {"value": None}

    win = ctk.CTkToplevel(parent, fg_color=COLORS["bg_card"])
    win.withdraw()
    win.title(title or "")
    win.resizable(False, False)

    def close(value):
        answer["value"] = value
        try:
            win.grab_release()
        except tk.TclError:
            pass
        win.destroy()

    body = ctk.CTkFrame(win, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=22, pady=(18, 18))
    ctk.CTkLabel(body, text=title or "", font=FONTS["sub_header"], text_color=COLORS["text"],
                 anchor="w").pack(anchor="w")
    if prompt:
        ctk.CTkLabel(body, text=prompt, font=FONTS["main"], text_color=COLORS["text_sub"],
                     anchor="w", justify="left", wraplength=360).pack(anchor="w", pady=(4, 8))
    entry = ctk.CTkEntry(body, width=360, height=32, font=FONTS["main"])
    entry.pack(fill="x")
    entry._entry.configure(selectbackground=c("primary_soft"), selectforeground=c("text"))
    if initialvalue is not None:
        entry.insert(0, str(initialvalue))
        entry.select_range(0, "end")

    ctk.CTkFrame(win, fg_color=COLORS["line"], height=1, corner_radius=0).pack(fill="x")
    footer = ctk.CTkFrame(win, fg_color=COLORS["bg_head"], corner_radius=0)
    footer.pack(fill="x")
    row = ctk.CTkFrame(footer, fg_color="transparent")
    row.pack(side="right", padx=16, pady=12)
    button(row, "Cancel", lambda: close(None), "secondary", width=88, height=32).pack(side="left")
    button(row, "OK", lambda: close(entry.get()), "primary", width=88, height=32).pack(side="left", padx=(8, 0))

    win.bind("<Return>", lambda e: close(entry.get()))
    win.bind("<KP_Enter>", lambda e: close(entry.get()))
    win.bind("<Escape>", lambda e: close(None))
    win.protocol("WM_DELETE_WINDOW", lambda: close(None))

    _show_modal(win, parent, entry)
    return answer["value"]


def askstring(title, prompt, parent=None, initialvalue=None, **_):
    return _on_ui_thread(lambda: _ask_string(title, prompt, parent, initialvalue))
