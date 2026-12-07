"""
Clinical Light theme.

All colours used by the GUI live here. CTk widgets accept the (light, dark)
tuples directly; plain tk/ttk widgets need a single colour, so use c("key").

Usage rules and layouts: docs/ui-theme-guide.md
"""
import tkinter as tk
from tkinter import ttk
import customtkinter as ctk

# (light, dark). The app runs in light mode; the dark values keep the tokens
# usable if dark mode is switched on later.
COLORS = {
    # Surfaces
    "bg_main":        ("#eef1f4", "#14191f"),   # window / page background
    "bg_card":        ("#ffffff", "#1c232b"),   # cards and panels
    "bg_head":        ("#f1f4f7", "#222a33"),   # table headings, hovered rows, subtle fills
    "bg_field":       ("#f6f8fa", "#11161c"),   # entries, textboxes, code panels
    "line":           ("#d6dce3", "#2e3843"),   # borders and separators

    # Text
    "text":           ("#18222d", "#e6ebf0"),
    "text_sub":       ("#5f6c7b", "#94a1b0"),   # labels, hints, secondary text
    "text_faint":     ("#8a96a3", "#6b7785"),   # disabled text, placeholders

    # Accent
    "primary":        ("#0b6e87", "#2aa5c2"),
    "primary_hover":  ("#08566a", "#1f8aa4"),
    "primary_soft":   ("#e3f1f5", "#173640"),   # selection, highlighted rows
    "on_primary":     ("#ffffff", "#06141a"),

    # Status
    "success":        ("#1f8a4c", "#4cc27f"),
    "success_hover":  ("#176b3a", "#3aa86a"),
    "success_soft":   ("#e6f4ec", "#16301f"),
    "danger":         ("#c62f2f", "#ff7a7a"),
    "danger_hover":   ("#9f2323", "#e06060"),
    "danger_soft":    ("#fbe9e9", "#3a1d1f"),
    "warning":        ("#a85f00", "#f2b84b"),
    "warning_hover":  ("#844b00", "#d89c30"),
    "warning_soft":   ("#fdf1df", "#3a2c12"),
    "info":           ("#0b6e87", "#2aa5c2"),   # neutral status messages

    # Code / XML syntax colours (for tk.Text tags)
    "code_tag":       ("#0b5cad", "#82aaff"),
    "code_attr":      ("#8a3ffc", "#c792ea"),
    "code_value":     ("#1f8a4c", "#c3e88d"),
    "code_comment":   ("#8a96a3", "#6b7785"),
}

# Old key name kept so existing imports keep working.
COLORS["text_dim"] = COLORS["text_sub"]

_UI = "Segoe UI"
_UI_SEMI = "Segoe UI Semibold"
_MONO = "Consolas"

FONTS = {
    "main": (_UI, 13),
    "main_bold": (_UI_SEMI, 13),
    "button": (_UI_SEMI, 13),
    "sub_header": (_UI_SEMI, 14),
    "header": (_UI_SEMI, 18),
    "title": (_UI_SEMI, 22),
    "code": (_MONO, 13),
    "small": (_UI, 12),
    "small_bold": (_UI_SEMI, 12),
    "label": (_UI_SEMI, 11),            # uppercase section labels
    "code_bold": (_MONO, 13, "bold"),
}

RADIUS = 8


def c(key):
    """Single colour for the current appearance mode (for tk / ttk widgets)."""
    value = COLORS.get(key, key)
    if isinstance(value, tuple):
        return value[1] if ctk.get_appearance_mode() == "Dark" else value[0]
    return value


# ── Buttons ───────────────────────────────────────────────────────────────────

_BUTTON_VARIANTS = {
    # One per screen: the main action.
    "primary": dict(fg_color=COLORS["primary"], hover_color=COLORS["primary_hover"],
                    text_color=COLORS["on_primary"], border_width=0),
    # Everything else that is a normal action.
    "secondary": dict(fg_color=COLORS["bg_card"], hover_color=COLORS["bg_head"],
                      text_color=COLORS["text"], border_width=1, border_color=COLORS["line"]),
    # Low-emphasis actions, links, pagination.
    "ghost": dict(fg_color="transparent", hover_color=COLORS["primary_soft"],
                  text_color=COLORS["primary"], border_width=0),
    # Destructive or stopping actions.
    "danger": dict(fg_color=COLORS["danger"], hover_color=COLORS["danger_hover"],
                   text_color="#ffffff", border_width=0),
    "danger_outline": dict(fg_color=COLORS["bg_card"], hover_color=COLORS["danger_soft"],
                           text_color=COLORS["danger"], border_width=1, border_color=COLORS["danger"]),
    "success": dict(fg_color=COLORS["success"], hover_color=COLORS["success_hover"],
                    text_color="#ffffff", border_width=0),
    "warning": dict(fg_color=COLORS["warning"], hover_color=COLORS["warning_hover"],
                    text_color="#ffffff", border_width=0),
}


def btn_style(variant="primary"):
    """kwargs for a CTkButton variant: ctk.CTkButton(parent, text=..., **btn_style("secondary"))."""
    style = dict(_BUTTON_VARIANTS[variant])
    style.setdefault("font", FONTS["button"])
    style["text_color_disabled"] = COLORS["text_faint"]
    return style


def button(parent, text, command=None, variant="primary", **kwargs):
    """Create a CTkButton in one of the standard variants. kwargs override the variant."""
    opts = btn_style(variant)
    opts.update(kwargs)
    return ctk.CTkButton(parent, text=text, command=command, **opts)


# ── Layout helpers ───────────────────────────────────────────────────────────

def card(parent, **kwargs):
    """White panel with a hairline border; the basic grouping block of every tab."""
    opts = dict(fg_color=COLORS["bg_card"], border_width=1, border_color=COLORS["line"],
                corner_radius=RADIUS)
    opts.update(kwargs)
    return ctk.CTkFrame(parent, **opts)


def card_title(parent, text, subtitle=None):
    """Bold card heading, with an optional muted line underneath. Returns the row frame."""
    row = ctk.CTkFrame(parent, fg_color="transparent")
    ctk.CTkLabel(row, text=text, font=FONTS["sub_header"], text_color=COLORS["text"],
                 anchor="w").pack(side="left")
    if subtitle:
        ctk.CTkLabel(row, text=subtitle, font=FONTS["small"], text_color=COLORS["text_sub"],
                     anchor="w").pack(side="left", padx=(10, 0))
    return row


def section_label(parent, text):
    """Small uppercase label used to split a card into groups."""
    return ctk.CTkLabel(parent, text=text.upper(), font=FONTS["label"],
                        text_color=COLORS["text_sub"], anchor="w")


def muted(parent, text, **kwargs):
    """Secondary text label."""
    opts = dict(font=FONTS["small"], text_color=COLORS["text_sub"], anchor="w", justify="left")
    opts.update(kwargs)
    return ctk.CTkLabel(parent, text=text, **opts)


def page_header(parent, title, description=None, wraplength=900):
    """Title and description at the top of a tab."""
    frame = ctk.CTkFrame(parent, fg_color="transparent")
    ctk.CTkLabel(frame, text=title, font=FONTS["header"], text_color=COLORS["text"],
                 anchor="w").pack(anchor="w")
    if description:
        ctk.CTkLabel(frame, text=description, font=FONTS["small"], text_color=COLORS["text_sub"],
                     anchor="w", justify="left", wraplength=wraplength).pack(anchor="w", pady=(2, 0))
    return frame


class Segmented(ctk.CTkSegmentedButton):
    """
    Segmented control bound to an existing tk variable, showing labels that
    differ from the stored values: Segmented(parent, var, [("pte", "PTE"), ...]).
    Values in danger_values turn the selected segment red (e.g. Production).
    """

    def __init__(self, parent, variable, options, command=None, danger_values=(), **kwargs):
        self._var = variable
        self._to_label = {v: label for v, label in options}
        self._to_value = {label: v for v, label in options}
        self._user_command = command
        self._danger_values = set(danger_values)
        opts = dict(font=FONTS["main"], height=30, dynamic_resizing=True)
        opts.update(kwargs)
        # Pad labels so segments don't hug their text
        self._to_label = {v: f"  {label}  " for v, label in options}
        self._to_value = {label: v for v, label in self._to_label.items()}
        super().__init__(parent, values=list(self._to_label.values()),
                         command=self._on_click, **opts)
        self._trace_id = self._var.trace_add("write", lambda *_: self._sync_from_var())
        self._sync_from_var()

    def _on_click(self, label):
        value = self._to_value[label]
        if self._var.get() != value:
            self._var.set(value)
        if self._user_command:
            self._user_command()

    def _sync_from_var(self):
        value = self._var.get()
        label = self._to_label.get(value)
        if label is not None and self.get() != label:
            self.set(label)
        danger = value in self._danger_values
        self.configure(selected_color=COLORS["danger"] if danger else COLORS["primary"],
                       selected_hover_color=COLORS["danger_hover"] if danger else COLORS["primary_hover"])
        self._recolor_text()

    def _recolor_text(self):
        # CTkSegmentedButton has one text colour; give the selected segment white text
        for label, b in self._buttons_dict.items():
            if label == self.get():
                b.configure(text_color=("#ffffff", "#ffffff"), text_color_disabled=("#ffffff", "#e6ebf0"))
            else:
                b.configure(text_color=COLORS["text"], text_color_disabled=COLORS["text_faint"])

    def configure(self, **kwargs):
        super().configure(**kwargs)
        if "state" in kwargs:
            self._recolor_text()

    def set(self, value, from_variable_callback=False, from_button_callback=False):
        super().set(value, from_variable_callback, from_button_callback)
        if hasattr(self, "_buttons_dict"):
            self._recolor_text()

    def destroy(self):
        try:
            self._var.trace_remove("write", self._trace_id)
        except tk.TclError:
            pass
        super().destroy()


def themed_tabview(parent, **kwargs):
    """CTkTabview in Clinical Light colours, with white text on the selected tab."""
    opts = dict(fg_color=COLORS["bg_card"], border_width=1, border_color=COLORS["line"],
                corner_radius=8,
                segmented_button_fg_color=COLORS["bg_head"],
                segmented_button_selected_color=COLORS["primary"],
                segmented_button_selected_hover_color=COLORS["primary_hover"],
                segmented_button_unselected_color=COLORS["bg_head"],
                segmented_button_unselected_hover_color=COLORS["line"],
                text_color=COLORS["text"])
    opts.update(kwargs)
    tabview = ctk.CTkTabview(parent, **opts)
    seg = tabview._segmented_button
    seg.configure(font=FONTS["main"])
    original_set = seg.set

    def recolor():
        for name, b in seg._buttons_dict.items():
            b.configure(text_color=COLORS["on_primary"] if name == seg.get() else COLORS["text"])

    def set_and_recolor(value, *args, **kw):
        original_set(value, *args, **kw)
        recolor()

    seg.set = set_and_recolor
    tabview.recolor_tabs = recolor
    return tabview


# ── App setup ────────────────────────────────────────────────────────────────

def _theme_overrides():
    C = COLORS
    return {
        "CTk": {"fg_color": C["bg_main"]},
        "CTkToplevel": {"fg_color": C["bg_main"]},
        "CTkFrame": {"corner_radius": RADIUS, "border_width": 0, "fg_color": C["bg_card"],
                     "top_fg_color": C["bg_card"], "border_color": C["line"]},
        "CTkButton": {"corner_radius": 6, "border_width": 0, "fg_color": C["primary"],
                      "hover_color": C["primary_hover"], "border_color": C["line"],
                      "text_color": C["on_primary"], "text_color_disabled": C["text_faint"]},
        "CTkLabel": {"corner_radius": 0, "fg_color": "transparent", "text_color": C["text"]},
        "CTkEntry": {"corner_radius": 6, "border_width": 1, "fg_color": C["bg_field"],
                     "border_color": C["line"], "text_color": C["text"],
                     "placeholder_text_color": C["text_faint"]},
        "CTkCheckBox": {"corner_radius": 4, "border_width": 2, "fg_color": C["primary"],
                        "border_color": ("#9aa6b2", "#5a6673"), "hover_color": C["primary_hover"],
                        "checkmark_color": ("#ffffff", "#ffffff"), "text_color": C["text"],
                        "text_color_disabled": C["text_faint"]},
        "CTkSwitch": {"corner_radius": 1000, "border_width": 3, "button_length": 0,
                      "fg_color": ("#c5ced8", "#3a4652"), "progress_color": C["primary"],
                      "button_color": ("#ffffff", "#e6ebf0"), "button_hover_color": ("#f1f4f7", "#ffffff"),
                      "text_color": C["text"], "text_color_disabled": C["text_faint"]},
        "CTkRadioButton": {"corner_radius": 1000, "border_width_checked": 6, "border_width_unchecked": 2,
                           "fg_color": C["primary"], "border_color": ("#9aa6b2", "#5a6673"),
                           "hover_color": C["primary_hover"], "text_color": C["text"],
                           "text_color_disabled": C["text_faint"]},
        "CTkProgressBar": {"corner_radius": 1000, "border_width": 0, "fg_color": ("#dde3e9", "#2a333d"),
                           "progress_color": C["primary"], "border_color": C["line"]},
        "CTkSlider": {"fg_color": ("#dde3e9", "#2a333d"), "progress_color": C["primary"],
                      "button_color": C["primary"], "button_hover_color": C["primary_hover"]},
        "CTkOptionMenu": {"corner_radius": 6, "fg_color": C["bg_field"], "button_color": C["bg_head"],
                          "button_hover_color": C["line"], "text_color": C["text"],
                          "text_color_disabled": C["text_faint"]},
        "CTkComboBox": {"corner_radius": 6, "border_width": 1, "fg_color": C["bg_field"],
                        "border_color": C["line"], "button_color": C["line"],
                        "button_hover_color": ("#b9c3ce", "#45515e"), "text_color": C["text"],
                        "text_color_disabled": C["text_faint"]},
        "CTkScrollbar": {"corner_radius": 1000, "border_spacing": 4, "fg_color": "transparent",
                         "button_color": ("#c5ced8", "#3a4652"), "button_hover_color": ("#9aa6b2", "#55626f")},
        "CTkSegmentedButton": {"corner_radius": 6, "border_width": 2, "fg_color": C["bg_head"],
                               "selected_color": ("#cfe6ed", "#1f4a57"), "selected_hover_color": ("#bddce5", "#26596a"),
                               "unselected_color": C["bg_head"], "unselected_hover_color": ("#e2e8ee", "#2c3640"),
                               "text_color": ("#18222d", "#e6ebf0"), "text_color_disabled": C["text_faint"]},
        "CTkTextbox": {"corner_radius": 6, "border_width": 1, "fg_color": C["bg_field"],
                       "border_color": C["line"], "text_color": C["text"],
                       "scrollbar_button_color": ("#c5ced8", "#3a4652"),
                       "scrollbar_button_hover_color": ("#9aa6b2", "#55626f")},
        "CTkScrollableFrame": {"label_fg_color": C["bg_head"]},
        "DropdownMenu": {"fg_color": C["bg_card"], "hover_color": C["primary_soft"], "text_color": C["text"]},
    }


def setup_app_config():
    """Configure CTk appearance. Call this BEFORE creating the root window."""
    ctk.set_appearance_mode("Light")
    ctk.set_default_color_theme("blue")
    theme = ctk.ThemeManager.theme
    for widget, values in _theme_overrides().items():
        theme.setdefault(widget, {}).update({k: list(v) if isinstance(v, tuple) else v
                                             for k, v in values.items()})
    theme["CTkFont"].update({"family": _UI, "size": 13, "weight": "normal"})

    # Themed dropdown lists instead of the native Windows menu
    from .dropdown import install as install_dropdown
    install_dropdown()


def style_text_widget(widget, mono=True, size=10):
    """
    Colour a plain tk.Text / tk.Listbox to match the theme.
    Plain tk fonts render larger than CTk fonts at the same point size, hence the smaller default.
    """
    opts = dict(bg=c("bg_field"), fg=c("text"), insertbackground=c("text"),
                selectbackground=c("primary_soft"), selectforeground=c("text"),
                highlightthickness=1, highlightbackground=c("line"), highlightcolor=c("primary"),
                relief="flat", borderwidth=0)
    opts["font"] = (_MONO if mono else _UI, size)
    try:
        widget.configure(**opts)
    except tk.TclError:
        # Listbox and friends don't take every option
        for key in ("insertbackground",):
            opts.pop(key, None)
        widget.configure(**opts)
    return widget


def apply_styles(root=None):
    """Apply ttk styles (Treeview, scrollbars). Call this AFTER creating the root window."""
    style = ttk.Style(root)
    style.theme_use("clam")

    style.configure("Treeview",
                    background=c("bg_card"),
                    fieldbackground=c("bg_card"),
                    foreground=c("text"),
                    rowheight=28,
                    borderwidth=0,
                    relief="flat",
                    font=(_UI, 10))
    style.map("Treeview",
              background=[("selected", c("primary_soft"))],
              foreground=[("selected", c("text"))])
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])

    style.configure("Treeview.Heading",
                    background=c("bg_head"),
                    foreground=c("text_sub"),
                    relief="flat",
                    borderwidth=0,
                    padding=(8, 6),
                    font=(_UI_SEMI, 10))
    style.map("Treeview.Heading",
              background=[("active", ("#e2e8ee"))],
              foreground=[("active", c("text"))])

    for orient in ("Vertical", "Horizontal"):
        style.configure(f"{orient}.TScrollbar",
                        background=("#c5ced8"), troughcolor=c("bg_card"),
                        bordercolor=c("bg_card"), lightcolor=("#c5ced8"), darkcolor=("#c5ced8"),
                        arrowcolor=c("text_sub"), gripcount=0, relief="flat")
        style.map(f"{orient}.TScrollbar", background=[("active", "#9aa6b2")])

    # Tags tabs can use on Treeview rows
    return COLORS


def tag_rows(tree):
    """Standard row tags for result tables: passed / failed / warning / muted."""
    tree.tag_configure("passed", foreground=c("success"))
    tree.tag_configure("failed", foreground=c("danger"))
    tree.tag_configure("warning", foreground=c("warning"))
    tree.tag_configure("muted", foreground=c("text_sub"))
    tree.tag_configure("odd", background=c("bg_card"))
    tree.tag_configure("even", background=c("bg_field"))
