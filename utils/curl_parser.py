"""
cURL Parser - Turns a curl command string into a request spec and executes it with `requests`.

Supports bash-style commands (`\\` line continuations, '...' / "..." / $'...' quoting)
and Windows cmd-style commands (`^` escapes and continuations, e.g. Chrome "Copy as cURL (cmd)").
"""

import base64
import codecs
import os
import re
import shlex
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote_plus, urlsplit, urlunsplit

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class CurlParseError(ValueError):
    pass


@dataclass
class CurlRequest:
    method: str = "GET"
    url: str = ""
    headers: dict = field(default_factory=dict)
    data: str | bytes | None = None
    form: list = field(default_factory=list)      # [(name, value_or_@path)]
    auth: tuple | None = None
    cookies: str | None = None
    verify: bool = True
    allow_redirects: bool = False
    timeout: float | None = None
    proxy: str | None = None
    cert: str | tuple | None = None
    head_only: bool = False
    ignored_flags: list = field(default_factory=list)


# Flags that take a value but have no effect on how we send the request.
_IGNORED_WITH_VALUE = {
    "-o", "--output", "-w", "--write-out", "--retry", "--retry-delay", "--retry-max-time",
    "-c", "--cookie-jar", "-D", "--dump-header", "--limit-rate", "--trace", "--trace-ascii",
    "--stderr", "--cacert", "--capath", "--resolve", "--interface",
}
_IGNORED_NO_VALUE = {
    "-s", "--silent", "-S", "--show-error", "-v", "--verbose", "-i", "--include",
    "--compressed", "-#", "--progress-bar", "-f", "--fail", "--http1.1", "--http2",
    "--http1.0", "-N", "--no-buffer", "-O", "--remote-name", "-g", "--globoff",
    "--no-progress-meter", "--location-trusted",
}


# ── Normalisation ─────────────────────────────────────────────────────────────

def _is_cmd_style(text: str) -> bool:
    return bool(re.search(r'\^"|\s\^\r?\n', text))


def _normalize_cmd(text: str) -> str:
    # Drop `^` line continuations, then un-escape `^X` -> `X`.
    text = re.sub(r"\^\r?\n", " ", text)
    return re.sub(r"\^(.)", r"\1", text)


def _replace_ansi_c_strings(text: str) -> str:
    """Convert bash $'...' strings into ordinary shlex-safe quoted strings."""
    def repl(m):
        decoded = codecs.decode(m.group(1).encode("latin-1", "backslashreplace"), "unicode_escape")
        return shlex.quote(decoded)
    return re.sub(r"\$'((?:[^'\\]|\\.)*)'", repl, text)


def tokenize(curl_text: str) -> list[str]:
    text = curl_text.strip()
    if not text:
        raise CurlParseError("cURL command is empty")
    if _is_cmd_style(text):
        text = _normalize_cmd(text)
    text = re.sub(r"\\\r?\n", " ", text)            # bash line continuations
    text = _replace_ansi_c_strings(text)
    text = text.replace("\r\n", " ").replace("\n", " ")
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError as exc:
        raise CurlParseError(f"Could not tokenize command: {exc}") from exc
    if not tokens or os.path.basename(tokens[0]).lower() not in ("curl", "curl.exe"):
        raise CurlParseError("Command must start with 'curl'")
    return tokens[1:]


# ── Parsing ───────────────────────────────────────────────────────────────────

def _read_data_value(value: str, base_dir: str | None, strip_newlines: bool) -> str:
    """Resolve curl's `@file` syntax for data arguments."""
    if not value.startswith("@"):
        return value
    path = value[1:]
    if base_dir and not os.path.isabs(path):
        path = os.path.join(base_dir, path)
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    return content.replace("\r", "").replace("\n", "") if strip_newlines else content


_SHORT_WITH_VALUE = set("XHdFubAemxEowcD")


def _expand_short_flags(tokens: list[str]) -> list[str]:
    """`-sSkL` -> ['-s', '-S', '-k', '-L']; `-XPOST` -> ['-X', 'POST']."""
    out = []
    for tok in tokens:
        if not tok.startswith("-") or tok.startswith("--") or len(tok) <= 2:
            out.append(tok)
            continue
        for pos, ch in enumerate(tok[1:], start=1):
            out.append("-" + ch)
            if ch in _SHORT_WITH_VALUE:
                rest = tok[pos + 1:]
                if rest:
                    out.append(rest)
                break
    return out


def parse_curl(curl_text: str, base_dir: str | None = None) -> CurlRequest:
    """
    Parse a curl command into a CurlRequest.

    Args:
        curl_text: The curl command (single- or multi-line).
        base_dir: Directory used to resolve relative `@file` references.
    """
    tokens = tokenize(curl_text)
    req = CurlRequest()
    data_parts: list[str] = []
    urlencode_parts: list[str] = []
    explicit_method = None
    use_get = False

    tokens = _expand_short_flags(tokens)
    i = 0

    def next_value(flag):
        nonlocal i
        i += 1
        if i >= len(tokens):
            raise CurlParseError(f"Missing value for {flag}")
        return tokens[i]

    while i < len(tokens):
        tok = tokens[i]
        inline = None
        if tok.startswith("--") and "=" in tok:
            tok, inline = tok.split("=", 1)

        def val():
            return inline if inline is not None else next_value(tok)

        if tok in ("-X", "--request"):
            explicit_method = val().upper()
        elif tok in ("-H", "--header"):
            header = val()
            name, sep, value = header.partition(":")
            if not sep:
                raise CurlParseError(f"Invalid header: {header}")
            name, value = name.strip(), value.strip()
            if name.lower() == "cookie":
                req.cookies = value
            req.headers[name] = value
        elif tok in ("-d", "--data", "--data-ascii"):
            data_parts.append(_read_data_value(val(), base_dir, strip_newlines=True))
        elif tok == "--data-binary":
            data_parts.append(_read_data_value(val(), base_dir, strip_newlines=False))
        elif tok == "--data-raw":
            data_parts.append(val())
        elif tok == "--data-urlencode":
            urlencode_parts.append(val())
        elif tok == "--json":
            data_parts.append(_read_data_value(val(), base_dir, strip_newlines=False))
            req.headers.setdefault("Content-Type", "application/json")
            req.headers.setdefault("Accept", "application/json")
        elif tok in ("-F", "--form", "--form-string"):
            name, _, value = val().partition("=")
            req.form.append((name, value if tok != "--form-string" else value.lstrip("@<")))
        elif tok in ("-u", "--user"):
            user, _, pwd = val().partition(":")
            req.auth = (user, pwd)
        elif tok in ("-b", "--cookie"):
            req.cookies = val()
        elif tok in ("-A", "--user-agent"):
            req.headers["User-Agent"] = val()
        elif tok in ("-e", "--referer"):
            req.headers["Referer"] = val()
        elif tok in ("-k", "--insecure"):
            req.verify = False
        elif tok in ("-L", "--location"):
            req.allow_redirects = True
        elif tok in ("-I", "--head"):
            req.head_only = True
        elif tok in ("-G", "--get"):
            use_get = True
        elif tok in ("-m", "--max-time", "--connect-timeout"):
            req.timeout = float(val())
        elif tok in ("-x", "--proxy"):
            req.proxy = val()
        elif tok in ("-E", "--cert"):
            req.cert = val()
        elif tok == "--key":
            key = val()
            req.cert = (req.cert, key) if isinstance(req.cert, str) else key
        elif tok == "--url":
            req.url = val()
        elif tok in _IGNORED_WITH_VALUE:
            val()
            req.ignored_flags.append(tok)
        elif tok in _IGNORED_NO_VALUE:
            req.ignored_flags.append(tok)
        elif tok.startswith("-") and tok != "-":
            req.ignored_flags.append(tok)
        else:
            if req.url:
                raise CurlParseError(f"Unexpected argument (multiple URLs?): {tok}")
            req.url = tok
        i += 1

    if not req.url:
        raise CurlParseError("No URL found in cURL command")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", req.url):
        req.url = "http://" + req.url

    for part in urlencode_parts:
        # curl forms: "content", "=content", "name=content", "@file", "name@file"
        name, sep, content = part.partition("=")
        if not sep:
            name, sep, path = part.partition("@")
            content = _read_data_value("@" + path, base_dir, strip_newlines=False) if sep else part
            name = name if sep else ""
        data_parts.append(f"{name}={quote_plus(content)}" if name else quote_plus(content))

    body = "&".join(data_parts) if data_parts else None

    if use_get and body is not None:
        scheme, netloc, path, query, frag = urlsplit(req.url)
        query = f"{query}&{body}" if query else body
        req.url = urlunsplit((scheme, netloc, path, query, frag))
        body = None

    req.data = body

    if explicit_method:
        req.method = explicit_method
    elif req.head_only:
        req.method = "HEAD"
    elif use_get:
        req.method = "GET"
    elif body is not None or req.form:
        req.method = "POST"
    else:
        req.method = "GET"

    if body is not None and not req.form and not any(h.lower() == "content-type" for h in req.headers):
        req.headers["Content-Type"] = "application/x-www-form-urlencoded"

    return req


# ── Execution ─────────────────────────────────────────────────────────────────

def _parse_cookie_string(cookie_str: str) -> dict:
    cookies = {}
    for part in cookie_str.split(";"):
        name, sep, value = part.strip().partition("=")
        if sep:
            cookies[name.strip()] = value.strip()
    return cookies


def execute_curl(req: CurlRequest, timeout_override: float | None = None,
                 verify_override: bool | None = None,
                 redirects_override: bool | None = None) -> dict:
    """
    Execute a parsed CurlRequest. Returns a dict describing the exchange.
    Raises requests.RequestException on transport failures.
    """
    headers = dict(req.headers)
    cookies = None
    if req.cookies:
        if "=" in req.cookies:
            # Sent via the Cookie header already if it came from -H; avoid duplicates.
            if not any(h.lower() == "cookie" for h in headers):
                cookies = _parse_cookie_string(req.cookies)
        # A bare filename for -b (cookie file) is not supported and silently ignored.

    files = None
    form_data = None
    opened = []
    if req.form:
        files, form_data = [], []
        for name, value in req.form:
            if value.startswith("@"):
                path = value[1:].split(";", 1)[0]
                fh = open(path, "rb")
                opened.append(fh)
                files.append((name, (os.path.basename(path), fh)))
            elif value.startswith("<"):
                with open(value[1:], "r", encoding="utf-8") as f:
                    form_data.append((name, f.read()))
            else:
                form_data.append((name, value))
        files = files or None

    data = req.data.encode("utf-8") if isinstance(req.data, str) else req.data
    if form_data is not None:
        data = form_data

    proxies = {"http": req.proxy, "https": req.proxy} if req.proxy else None
    timeout = timeout_override if timeout_override is not None else (req.timeout or 60)
    verify = req.verify if verify_override is None else verify_override
    allow_redirects = req.allow_redirects if redirects_override is None else redirects_override

    started = datetime.now()
    try:
        resp = requests.request(
            method=req.method,
            url=req.url,
            headers=headers,
            data=data,
            files=files,
            auth=req.auth,
            cookies=cookies,
            verify=verify,
            allow_redirects=allow_redirects,
            timeout=timeout,
            proxies=proxies,
            cert=req.cert,
        )
    finally:
        for fh in opened:
            fh.close()
    elapsed_ms = (datetime.now() - started).total_seconds() * 1000

    content_type = resp.headers.get("Content-Type", "")
    is_text = _looks_textual(content_type, resp.content)
    body_text = resp.text if is_text else None

    sent = resp.request
    sent_body = sent.body
    if isinstance(sent_body, bytes):
        try:
            sent_body = sent_body.decode("utf-8")
        except UnicodeDecodeError:
            sent_body = f"<{len(sent.body)} bytes of binary data>"

    return {
        "timestamp": started.strftime("%Y-%m-%d %H:%M:%S"),
        "request": {
            "method": sent.method,
            "url": sent.url,
            "headers": dict(sent.headers),
            "body": sent_body,
        },
        "response": {
            "status_code": resp.status_code,
            "reason": resp.reason,
            "elapsed_ms": round(elapsed_ms, 1),
            "size_bytes": len(resp.content),
            "headers": dict(resp.headers),
            "content_type": content_type,
            "body": body_text,
            "body_base64": None if is_text else base64.b64encode(resp.content).decode("ascii"),
            "redirects": [f"{r.status_code} {r.url}" for r in resp.history],
        },
    }


def _looks_textual(content_type: str, content: bytes) -> bool:
    ct = content_type.lower()
    if any(t in ct for t in ("text/", "json", "xml", "html", "javascript", "x-www-form-urlencoded")):
        return True
    if not content:
        return True
    try:
        content[:4096].decode("utf-8")
        return b"\x00" not in content[:4096]
    except UnicodeDecodeError:
        return False
