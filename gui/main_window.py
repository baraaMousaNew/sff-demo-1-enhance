"""
Main Window - top navigation with underline tabs (Clinical Light theme)
"""

import customtkinter as ctk
from .manual_tab import ManualTab
from .batch_tab import BatchTab
from .assertion_tab import AssertionTab
from .encoder_tab import EncoderTab
from .help_tab import HelpTab
from .database_tab import DatabaseTab
from .e2e_flows_tab import E2EFlowsTab
from .validator_tab import ValidatorTab
from .curl_tab import CurlTab
from .secrets_tab import SecretsTab
from .variables_tab import VariablesTab

from .theme import FONTS, COLORS

# (internal name, label shown in the nav bar)
TABS = [
    ("Manual Testing", "Manual"),
    ("Batch Testing", "Batch"),
    ("Assertion Testing", "Assertion"),
    ("E2E Flows", "E2E Flows"),
    ("XML Encoder", "Encoder"),
    ("XML Validator", "Validator"),
    ("cURL Runner", "cURL"),
    ("Database", "Database"),
    ("Variables", "Variables"),
    ("Secrets", "Secrets"),
    ("Help & Documentation", "Help"),
]


class NavTabs:
    """Header bar with underline tabs. Mirrors the bits of CTkTabview the app uses: add/tab/set/get."""

    def __init__(self, root, brand):
        self.header = ctk.CTkFrame(root, fg_color=COLORS["bg_card"], corner_radius=0, height=54)
        self.header.pack(fill="x", side="top")
        self.header.pack_propagate(False)
        ctk.CTkFrame(root, fg_color=COLORS["line"], corner_radius=0, height=1).pack(fill="x", side="top")

        ctk.CTkLabel(self.header, text=brand, font=FONTS["sub_header"],
                     text_color=COLORS["primary"]).pack(side="left", padx=(24, 28))
        self.tab_bar = ctk.CTkFrame(self.header, fg_color="transparent")
        self.tab_bar.pack(side="left", fill="y")

        self.body = ctk.CTkFrame(root, fg_color=COLORS["bg_main"], corner_radius=0)
        self.body.pack(fill="both", expand=True)

        self._frames = {}
        self._buttons = {}
        self._underlines = {}
        self._current = None

    def add(self, name, label=None):
        slot = ctk.CTkFrame(self.tab_bar, fg_color="transparent", width=1)
        slot.pack(side="left", fill="y", padx=(0, 6))
        b = ctk.CTkButton(slot, text=label or name, command=lambda n=name: self.set(n),
                          fg_color="transparent", hover_color=COLORS["bg_head"],
                          text_color=COLORS["text_sub"], font=FONTS["main"],
                          width=10, height=34, corner_radius=6)
        b.pack(side="top", expand=True, padx=4, pady=(8, 0))
        line = ctk.CTkFrame(slot, fg_color="transparent", width=1, height=3, corner_radius=0)
        line.pack(side="bottom", fill="x", padx=6)
        self._buttons[name] = b
        self._underlines[name] = line
        self._frames[name] = ctk.CTkFrame(self.body, fg_color="transparent", corner_radius=0)
        if self._current is None:
            self.set(name)
        return self._frames[name]

    def tab(self, name):
        return self._frames[name]

    def get(self):
        return self._current

    def set(self, name):
        if self._current == name:
            return
        if self._current is not None:
            self._frames[self._current].pack_forget()
            self._buttons[self._current].configure(text_color=COLORS["text_sub"], font=FONTS["main"])
            self._underlines[self._current].configure(fg_color="transparent")
        self._current = name
        self._frames[name].pack(fill="both", expand=True, padx=16, pady=(12, 12))
        self._buttons[name].configure(text_color=COLORS["text"], font=FONTS["main_bold"])
        self._underlines[name].configure(fg_color=COLORS["primary"])


class MainWindow:
    def __init__(self, root):
        self.root = root
        self.setup_window()
        self.create_tabs()

    def setup_window(self):
        """Configure main window"""
        self.root.title("SOAP API Testing Tool v2.1")
        self.root.configure(fg_color=COLORS["bg_main"])

    def create_tabs(self):
        """Create the navigation bar and all tabs"""
        self.tabview = NavTabs(self.root, "SOAP Test Tool")
        for name, label in TABS:
            self.tabview.add(name, label)

        # We pass the specific tab frame as the parent to the Tab classes
        self.manual_tab = ManualTab(self.tabview.tab("Manual Testing"))
        self.batch_tab = BatchTab(self.tabview.tab("Batch Testing"))
        self.assertion_tab = AssertionTab(self.tabview.tab("Assertion Testing"))
        self.encoder_tab = EncoderTab(self.tabview.tab("XML Encoder"))
        self.database_tab = DatabaseTab(self.tabview.tab("Database"))
        self.e2e_flows_tab = E2EFlowsTab(self.tabview.tab("E2E Flows"))
        self.validator_tab = ValidatorTab(self.tabview.tab("XML Validator"))
        self.curl_tab = CurlTab(self.tabview.tab("cURL Runner"))
        self.variables_tab = VariablesTab(self.tabview.tab("Variables"))
        self.secrets_tab = SecretsTab(self.tabview.tab("Secrets"))
        self.help_tab = HelpTab(self.tabview.tab("Help & Documentation"))
