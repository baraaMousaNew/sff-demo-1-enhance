"""
XML Encoder Tab - Base64 encoding/decoding for XML
"""

import tkinter as tk
from . import dialogs as messagebox
import customtkinter as ctk
import base64
from utils.xml_utils import format_xml
from .theme import FONTS, button, card, card_title, page_header
from .find_replace import FindReplaceBar


class EncoderTab:
    def __init__(self, parent):
        self.frame = ctk.CTkFrame(parent, fg_color="transparent")
        self.frame.pack(fill="both", expand=True)
        self.create_widgets()

    def create_widgets(self):
        """Create encoder widgets"""
        main_frame = ctk.CTkFrame(self.frame, fg_color="transparent")
        main_frame.pack(fill="both", expand=True)

        page_header(main_frame, "XML encoder",
                    "Encode raw XML to Base64 for request payloads, or decode a Base64 payload back to XML.",
                    wraplength=900).pack(fill="x", padx=2, pady=(0, 14))

        # Raw XML section
        raw_card = card(main_frame)
        raw_card.pack(fill="both", expand=True, pady=(0, 14))
        card_title(raw_card, "Raw XML", "input").pack(fill="x", padx=18, pady=(14, 8))
        self.raw_xml = ctk.CTkTextbox(raw_card, height=150, font=FONTS["code"])
        self.raw_xml.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        self.raw_find = FindReplaceBar.attach(self.raw_xml)

        # Buttons
        button_frame = ctk.CTkFrame(raw_card, fg_color="transparent")
        button_frame.pack(fill="x", padx=18, pady=(0, 14))

        button(button_frame, "Encode to Base64", self.encode_xml, "primary").pack(side="left", padx=(0, 8))
        button(button_frame, "Format XML", self.format_xml, "secondary").pack(side="left", padx=(0, 8))
        button(button_frame, "Copy to Clipboard", self.copy_raw_to_clipboard, "secondary").pack(side="left", padx=(0, 8))
        button(button_frame, "Find / Replace", lambda: self.raw_find.show(replace=True), "secondary").pack(side="left", padx=(0, 8))
        button(button_frame, "Clear", self.clear_all, "ghost", width=60).pack(side="left")

        # Base64 output section
        out_card = card(main_frame)
        out_card.pack(fill="both", expand=True)
        card_title(out_card, "Base64", "output").pack(fill="x", padx=18, pady=(14, 8))
        self.base64_output = ctk.CTkTextbox(out_card, height=150, font=FONTS["code"])
        self.base64_output.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        self.base64_find = FindReplaceBar.attach(self.base64_output)

        # Output buttons
        output_frame = ctk.CTkFrame(out_card, fg_color="transparent")
        output_frame.pack(fill="x", padx=18, pady=(0, 14))

        button(output_frame, "Decode from Base64", self.decode_xml, "secondary").pack(side="left", padx=(0, 8))
        button(output_frame, "Copy to Clipboard", self.copy_to_clipboard, "secondary").pack(side="left", padx=(0, 8))
        button(output_frame, "Find", lambda: self.base64_find.show(), "secondary").pack(side="left", padx=(0, 8))
        button(output_frame, "Clear", lambda: self.base64_output.delete("1.0", "end"), "ghost", width=60).pack(side="left")

    def encode_xml(self):
        """Encode XML to Base64"""
        raw_xml = self.raw_xml.get("1.0", "end").strip()

        if not raw_xml:
            messagebox.showwarning("Warning", "Please enter XML to encode")
            return

        try:
            encoded = base64.b64encode(raw_xml.encode('utf-8')).decode('utf-8')
            self.base64_output.delete("1.0", "end")
            self.base64_output.insert("1.0", encoded)

        except Exception as e:
            messagebox.showerror("Encoding Error", str(e))

    def decode_xml(self):
        """Decode Base64 to XML"""
        base64_content = self.base64_output.get("1.0", "end").strip()

        if not base64_content:
            messagebox.showwarning("Warning", "Please enter Base64 content to decode")
            return

        try:
            decoded = base64.b64decode(base64_content).decode('utf-8')
            self.raw_xml.delete("1.0", "end")
            self.raw_xml.insert("1.0", decoded)

        except Exception as e:
            messagebox.showerror("Decoding Error", str(e))

    def format_xml(self):
        """Format XML in raw input"""
        xml_content = self.raw_xml.get("1.0", "end").strip()

        if xml_content:
            formatted = format_xml(xml_content)
            if formatted:
                self.raw_xml.delete("1.0", "end")
                self.raw_xml.insert("1.0", formatted)

    def clear_all(self):
        """Clear all text areas"""
        self.raw_xml.delete("1.0", "end")
        self.base64_output.delete("1.0", "end")

    def copy_raw_to_clipboard(self):
        """Copy Raw XML input to clipboard"""
        content = self.raw_xml.get("1.0", "end").strip()
        if content:
            self.frame.clipboard_clear()
            self.frame.clipboard_append(content)
            messagebox.showinfo("Success", "Content copied to clipboard")
        else:
            messagebox.showwarning("Warning", "No content to copy")

    def copy_to_clipboard(self):
        """Copy Base64 output to clipboard"""
        content = self.base64_output.get("1.0", "end").strip()

        if content:
            self.frame.clipboard_clear()
            self.frame.clipboard_append(content)
            messagebox.showinfo("Success", "Content copied to clipboard")
        else:
            messagebox.showwarning("Warning", "No content to copy")
