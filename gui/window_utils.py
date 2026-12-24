"""Window chrome for the app's dialogs.

On Windows, Tk strips the minimize and maximize buttons from a window made transient to another, and a
window that is not resizable gets no working maximize button. allow_min_max gives a dialog both buttons
and its own taskbar entry, so a minimized dialog can always be brought back.

Small alert boxes in dialogs.py stay transient on purpose: they are modal and quick to dismiss.
"""
import tkinter as tk

_WATCHED_MAIN_WINDOWS = set()


def _raise_grab_window(event):
    """When the main window is activated while a dialog holds the grab, put that dialog back on top.

    Without transient the OS lets the blocked main window cover its modal dialog, which looks like a freeze.
    """
    try:
        grab = event.widget.grab_current()
        if grab is None:
            return
        top = grab.winfo_toplevel()
        if top is event.widget.winfo_toplevel() or top.wm_state() in ("iconic", "withdrawn"):
            return
        top.lift()
        top.focus_force()
    except (tk.TclError, AttributeError, KeyError):
        pass


def allow_min_max(win, resizable=True):
    """Give win minimize and maximize buttons (call it instead of win.transient(...))."""
    if resizable:
        win.resizable(True, True)
    # A non-transient CTkToplevel can open behind the main window on Windows
    win.lift()
    win.after(150, lambda: _lift(win))
    try:
        main = win.master.winfo_toplevel()
    except (tk.TclError, AttributeError):
        return win
    if main is not win and str(main) not in _WATCHED_MAIN_WINDOWS:
        _WATCHED_MAIN_WINDOWS.add(str(main))
        main.bind("<FocusIn>", _raise_grab_window, add="+")
    return win


def _lift(win):
    try:
        if win.winfo_exists() and win.wm_state() != "iconic":
            win.lift()
    except tk.TclError:
        pass
