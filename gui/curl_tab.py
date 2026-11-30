"""
cURL Tab - Paste or load a curl command, execute it, inspect and save the request/response.

Layout:
  Left : cURL input (paste / load file) + execution options
  Right: Response viewer (Body / Headers / Request Sent) + save actions
"""

import base64
import json
import os
import threading
from datetime import datetime
from tkinter import filedialog
from . import dialogs as messagebox
from xml.dom import minidom

import customtkinter as ctk

from gui.theme import FONTS, COLORS, button, card, card_title, page_header, themed_tabview
from utils.curl_parser import parse_curl, execute_curl, CurlParseError


_SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


class CurlTab:

    def __init__(self, parent):
        self._parent = parent
        self._exchange: dict | None = None     # last executed (or loaded) exchange
        self._curl_base_dir: str | None = None # dir of the loaded curl file, for @file refs
        self._pretty = True
        self._spinner_idx = 0
        self._spinner_job = None
        self._build_ui(parent)

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self, parent):
        page_header(parent, "cURL runner",
                    "Paste a curl command or load it from a file, execute it, then inspect and save "
                    "the request and response.",
                    wraplength=900).pack(fill="x", padx=2, pady=(0, 14))

        content = ctk.CTkFrame(parent, fg_color="transparent")
        content.pack(fill="both", expand=True)
        content.grid_columnconfigure(0, weight=2)
        content.grid_columnconfigure(1, weight=3)
        content.grid_rowconfigure(0, weight=1)

        input_card = card(content)
        input_card.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        self._build_input_panel(input_card)

        response_card = card(content)
        response_card.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        self._build_response_panel(response_card)

    def _build_input_panel(self, card):
        card.grid_rowconfigure(1, weight=1)
        card.grid_columnconfigure(0, weight=1)

        header_row = ctk.CTkFrame(card, fg_color="transparent")
        header_row.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 8))
        card_title(header_row, "cURL command").pack(side="left")
        button(header_row, "Load File", self._load_file, "secondary",
               width=90, height=28).pack(side="right", padx=(8, 0))
        button(header_row, "Save cURL", self._save_curl, "secondary",
               width=90, height=28).pack(side="right", padx=(8, 0))
        button(header_row, "Clear", self._clear_curl, "ghost",
               width=60, height=28).pack(side="right")

        self._curl_box = ctk.CTkTextbox(card, font=FONTS["code"], fg_color=COLORS["bg_field"],
                                        text_color=COLORS["text"], wrap="word", corner_radius=6)
        self._curl_box.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 10))

        options = ctk.CTkFrame(card, fg_color="transparent")
        options.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 10))
        ctk.CTkLabel(options, text="Timeout (s)", font=FONTS["small"],
                     text_color=COLORS["text_sub"]).pack(side="left", padx=(0, 6))
        self._timeout_entry = ctk.CTkEntry(options, width=70, font=FONTS["main"],
                                           placeholder_text="60")
        self._timeout_entry.pack(side="left", padx=(0, 16))
        self._insecure_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(options, text="Skip SSL verify (-k)", variable=self._insecure_var,
                        font=FONTS["small"]).pack(side="left", padx=(0, 16))
        self._redirects_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(options, text="Follow redirects (-L)", variable=self._redirects_var,
                        font=FONTS["small"]).pack(side="left")

        self._execute_btn = button(card, "Execute", self._on_execute, "primary", height=40)
        self._execute_btn.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 6))

        self._info_label = ctk.CTkLabel(card, text="Paste a curl command or load it from a file.",
                                        font=FONTS["small"], text_color=COLORS["text_sub"],
                                        anchor="w", justify="left", wraplength=500)
        self._info_label.grid(row=4, column=0, sticky="ew", padx=18, pady=(0, 12))

    def _build_response_panel(self, card):
        card.grid_rowconfigure(2, weight=1)
        card.grid_columnconfigure(0, weight=1)

        header_row = ctk.CTkFrame(card, fg_color="transparent")
        header_row.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 8))
        card_title(header_row, "Response").pack(side="left")
        button(header_row, "Load Saved", self._load_exchange, "secondary",
               width=100, height=28).pack(side="right")

        self._status_label = ctk.CTkLabel(card, text="No response yet", font=FONTS["main_bold"],
                                          text_color=COLORS["text_sub"], anchor="w")
        self._status_label.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 4))

        self._views = themed_tabview(card, fg_color=COLORS["bg_field"], corner_radius=6)
        self._views.grid(row=2, column=0, sticky="nsew", padx=18, pady=(0, 10))
        self._text_boxes = {}
        for name in ("Body", "Headers", "Request Sent"):
            tab = self._views.add(name)
            box = ctk.CTkTextbox(tab, font=FONTS["code"], fg_color=COLORS["bg_field"],
                                 text_color=COLORS["text"], wrap="none", border_width=0)
            box.pack(fill="both", expand=True)
            self._text_boxes[name] = box
        self._views.recolor_tabs()

        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 14))
        self._pretty_btn = button(actions, "Show Raw", self._toggle_pretty, "secondary", width=110)
        self._pretty_btn.pack(side="left", padx=(0, 8))
        button(actions, "Copy Body", self._copy_body, "secondary",
               width=110).pack(side="left", padx=(0, 8))
        button(actions, "Save Request & Response", self._save_exchange,
               "secondary").pack(side="right")
        button(actions, "Save Response Body", self._save_body,
               "secondary").pack(side="right", padx=(0, 8))

    # ── Input actions ─────────────────────────────────────────────────────────

    def _get_curl(self) -> str:
        return self._curl_box.get("1.0", "end").strip()

    def _set_curl(self, text: str):
        self._curl_box.delete("1.0", "end")
        self._curl_box.insert("1.0", text)

    def _load_file(self):
        path = filedialog.askopenfilename(
            title="Select cURL file",
            filetypes=[("cURL / text files", "*.txt *.sh *.curl *.bat *.cmd"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                self._set_curl(f.read())
            self._curl_base_dir = os.path.dirname(path)
            self._set_info(f"Loaded {os.path.basename(path)}", COLORS["text_sub"])
        except Exception as exc:
            self._set_info(f"Could not read file: {exc}", COLORS["danger"])

    def _save_curl(self):
        curl = self._get_curl()
        if not curl:
            messagebox.showwarning("Warning", "No cURL command to save")
            return
        path = filedialog.asksaveasfilename(
            title="Save cURL command", defaultextension=".txt",
            initialfile=f"curl_{datetime.now():%Y%m%d_%H%M%S}.txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if path:
            self._write_file(path, curl)

    def _clear_curl(self):
        self._curl_box.delete("1.0", "end")
        self._curl_base_dir = None
        self._set_info("", COLORS["text_sub"])

    # ── Execution ─────────────────────────────────────────────────────────────

    def _on_execute(self):
        curl = self._get_curl()
        if not curl:
            self._set_info("Paste or load a cURL command first.", COLORS["danger"])
            return
        try:
            req = parse_curl(curl, base_dir=self._curl_base_dir)
        except (CurlParseError, OSError) as exc:
            self._set_info(f"Parse error: {exc}", COLORS["danger"])
            return

        timeout_text = self._timeout_entry.get().strip()
        try:
            timeout = float(timeout_text) if timeout_text else None
        except ValueError:
            self._set_info("Timeout must be a number.", COLORS["danger"])
            return

        verify = False if self._insecure_var.get() else req.verify
        redirects = True if self._redirects_var.get() else req.allow_redirects

        info = f"{req.method} {req.url}"
        if req.ignored_flags:
            info += f"\nIgnored flags: {' '.join(sorted(set(req.ignored_flags)))}"
        self._set_info(info, COLORS["text_sub"])

        self._execute_btn.configure(state="disabled")
        self._start_spinner()
        threading.Thread(target=self._execute_worker,
                         args=(curl, req, timeout, verify, redirects), daemon=True).start()

    def _execute_worker(self, curl, req, timeout, verify, redirects):
        try:
            exchange = execute_curl(req, timeout_override=timeout,
                                    verify_override=verify, redirects_override=redirects)
            exchange["curl"] = curl
            self._parent.after(0, lambda: self._on_execute_done(exchange))
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            self._parent.after(0, lambda: self._on_execute_failed(msg))

    def _on_execute_done(self, exchange):
        self._stop_spinner()
        self._show_exchange(exchange)

    def _on_execute_failed(self, msg):
        self._stop_spinner()
        self._exchange = None
        self._status_label.configure(text="Request failed", text_color=COLORS["danger"])
        self._fill("Body", msg)
        self._fill("Headers", "")
        self._fill("Request Sent", "")

    # ── Response display ──────────────────────────────────────────────────────

    def _show_exchange(self, exchange):
        self._exchange = exchange
        resp = exchange["response"]
        code = resp["status_code"]
        color = (COLORS["success"] if 200 <= code < 300
                 else COLORS["warning"] if code < 400 else COLORS["danger"])
        self._status_label.configure(
            text=f"{code} {resp.get('reason') or ''}   ·   {resp['elapsed_ms']:.0f} ms   ·   "
                 f"{_human_size(resp['size_bytes'])}   ·   {exchange.get('timestamp', '')}",
            text_color=color)

        header_lines = [f"{k}: {v}" for k, v in resp["headers"].items()]
        if resp.get("redirects"):
            header_lines += ["", "Redirect chain:"] + [f"  {r}" for r in resp["redirects"]]
        self._fill("Headers", "\n".join(header_lines))

        req = exchange["request"]
        sent = [f"{req['method']} {req['url']}", ""]
        sent += [f"{k}: {v}" for k, v in req["headers"].items()]
        if req.get("body"):
            sent += ["", _pretty_format(req["body"], "")]
        self._fill("Request Sent", "\n".join(sent))

        self._render_body()
        self._views.set("Body")

    def _render_body(self):
        if not self._exchange:
            return
        resp = self._exchange["response"]
        if resp.get("body") is None:
            self._fill("Body", f"<binary content, {_human_size(resp['size_bytes'])}, "
                               f"{resp.get('content_type') or 'unknown type'}>\n"
                               "Use 'Save Response Body' to write it to a file.")
            return
        body = resp["body"]
        self._fill("Body", _pretty_format(body, resp.get("content_type", "")) if self._pretty else body)

    def _toggle_pretty(self):
        self._pretty = not self._pretty
        self._pretty_btn.configure(text="Show Raw" if self._pretty else "Show Pretty")
        self._render_body()

    def _fill(self, view, text):
        box = self._text_boxes[view]
        box.delete("1.0", "end")
        box.insert("1.0", text)

    # ── Saving / loading ──────────────────────────────────────────────────────

    def _copy_body(self):
        body = self._text_boxes["Body"].get("1.0", "end").strip()
        if not body:
            messagebox.showwarning("Warning", "No content to copy")
            return
        self._parent.clipboard_clear()
        self._parent.clipboard_append(body)
        self._set_info("Response body copied to clipboard.", COLORS["success"])

    def _save_body(self):
        if not self._exchange:
            messagebox.showwarning("Warning", "Execute a request first")
            return
        resp = self._exchange["response"]
        ext = _guess_extension(resp.get("content_type", ""), resp.get("body"))
        path = filedialog.asksaveasfilename(
            title="Save response body", defaultextension=ext,
            initialfile=f"response_{datetime.now():%Y%m%d_%H%M%S}{ext}",
            filetypes=[("All files", "*.*")])
        if not path:
            return
        if resp.get("body") is None:
            self._write_file(path, base64.b64decode(resp["body_base64"]), binary=True)
        else:
            body = _pretty_format(resp["body"], resp.get("content_type", "")) if self._pretty else resp["body"]
            self._write_file(path, body)

    def _save_exchange(self):
        if not self._exchange:
            messagebox.showwarning("Warning", "Execute a request first")
            return
        path = filedialog.asksaveasfilename(
            title="Save request & response", defaultextension=".json",
            initialfile=f"curl_exchange_{datetime.now():%Y%m%d_%H%M%S}.json",
            filetypes=[("JSON (can be re-loaded)", "*.json"), ("Readable text", "*.txt")])
        if not path:
            return
        if path.lower().endswith(".txt"):
            self._write_file(path, _exchange_to_text(self._exchange))
        else:
            self._write_file(path, json.dumps(self._exchange, indent=2, ensure_ascii=False))

    def _load_exchange(self):
        path = filedialog.askopenfilename(
            title="Load saved request & response",
            filetypes=[("Saved exchange", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                exchange = json.load(f)
            if "request" not in exchange or "response" not in exchange:
                raise ValueError("not a saved cURL exchange file")
        except Exception as exc:
            messagebox.showerror("Load Error", f"Could not load {os.path.basename(path)}:\n{exc}")
            return
        self._set_curl(exchange.get("curl", ""))
        self._curl_base_dir = None
        self._show_exchange(exchange)
        self._set_info(f"Loaded saved exchange {os.path.basename(path)}", COLORS["text_sub"])

    def _write_file(self, path, content, binary=False):
        try:
            if binary:
                with open(path, "wb") as f:
                    f.write(content)
            else:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
            self._set_info(f"Saved to {path}", COLORS["success"])
        except Exception as exc:
            messagebox.showerror("Save Error", str(exc))

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _set_info(self, text, color):
        self._info_label.configure(text=text, text_color=color)

    def _start_spinner(self):
        self._spinner_idx = 0
        self._animate_spinner()

    def _animate_spinner(self):
        frame = _SPINNER_FRAMES[self._spinner_idx % len(_SPINNER_FRAMES)]
        self._execute_btn.configure(text=f"{frame}  Executing…")
        self._spinner_idx += 1
        self._spinner_job = self._parent.after(80, self._animate_spinner)

    def _stop_spinner(self):
        if self._spinner_job:
            self._parent.after_cancel(self._spinner_job)
            self._spinner_job = None
        self._execute_btn.configure(text="Execute", state="normal")


def _pretty_format(text: str, content_type: str) -> str:
    """Pretty-print JSON or XML; return the text unchanged if it is neither."""
    stripped = text.strip()
    ct = (content_type or "").lower()
    if "json" in ct or stripped[:1] in ("{", "["):
        try:
            return json.dumps(json.loads(stripped), indent=2, ensure_ascii=False)
        except ValueError:
            pass
    if "xml" in ct or stripped.startswith("<"):
        try:
            pretty = minidom.parseString(stripped.encode("utf-8")).toprettyxml(indent="  ")
            return "\n".join(line for line in pretty.splitlines() if line.strip())
        except Exception:
            pass
    return text


def _guess_extension(content_type: str, body: str | None) -> str:
    ct = (content_type or "").lower()
    for key, ext in (("json", ".json"), ("xml", ".xml"), ("html", ".html"), ("pdf", ".pdf"),
                     ("zip", ".zip"), ("png", ".png"), ("jpeg", ".jpg"), ("csv", ".csv")):
        if key in ct:
            return ext
    return ".txt" if body is not None else ".bin"


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1024 or unit == "MB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _exchange_to_text(ex: dict) -> str:
    req, resp = ex["request"], ex["response"]
    sep = "=" * 80
    lines = [sep, f"cURL EXCHANGE — {ex.get('timestamp', '')}", sep, "",
             "cURL COMMAND:", ex.get("curl", ""), "",
             sep, "REQUEST", sep, f"{req['method']} {req['url']}"]
    lines += [f"{k}: {v}" for k, v in req["headers"].items()]
    if req.get("body"):
        lines += ["", req["body"]]
    lines += ["", sep, "RESPONSE", sep,
              f"Status: {resp['status_code']} {resp.get('reason') or ''}",
              f"Time:   {resp['elapsed_ms']:.0f} ms",
              f"Size:   {_human_size(resp['size_bytes'])}", ""]
    lines += [f"{k}: {v}" for k, v in resp["headers"].items()]
    lines += [""]
    if resp.get("body") is not None:
        lines.append(_pretty_format(resp["body"], resp.get("content_type", "")))
    else:
        lines.append(f"<binary content, {_human_size(resp['size_bytes'])} — base64 kept in .json saves only>")
    return "\n".join(lines)
