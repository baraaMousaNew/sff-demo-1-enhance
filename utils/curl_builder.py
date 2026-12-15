"""Builds a copy-pasteable curl command for an outgoing request and attaches it to the current Allure step."""
from typing import Mapping, Optional

import requests

try:  # allure is excluded from the PyInstaller GUI build (main.spec), so it is optional here
    import allure
except ImportError:
    allure = None

# Allure attachment ID for the cURL version of a request (CSV / Azure reports key attachments by this prefix).
CURL_ATTACHMENT_ID = "5c7a1e"


def _quote(value: str) -> str:
    """POSIX single-quote a value (bash, zsh, Git Bash)."""
    return "'" + value.replace("'", "'\\''") + "'"


def build_curl(method: str, url: str, headers: Optional[Mapping] = None, body: Optional[str] = None,
               params: Optional[Mapping] = None, insecure: bool = False) -> str:
    """Return a multi-line curl command equivalent to the request `requests` would send."""
    if params:
        url = requests.Request(method=method, url=url, params=dict(params)).prepare().url
    parts = [f"curl -X {method.upper()} {_quote(url)}"]
    if insecure:
        parts.append("-k")
    for name, value in (headers or {}).items():
        parts.append(f"-H {_quote(f'{name}: {value}')}")
    if body is not None:
        if isinstance(body, bytes):
            body = body.decode("utf-8", errors="replace")
        parts.append(f"--data-raw {_quote(body)}")
    return " \\\n  ".join(parts)


def attach_curl(method: str, url: str, headers: Optional[Mapping] = None, body: Optional[str] = None,
                params: Optional[Mapping] = None, insecure: bool = False) -> None:
    """Attach the request as curl to the current Allure step. Never raises: logging must not break a send."""
    if allure is None:
        return
    try:
        allure.attach(build_curl(method, url, headers, body, params, insecure),
                      name=f"{CURL_ATTACHMENT_ID} - Request (cURL)",
                      attachment_type=allure.attachment_type.TEXT)
    except Exception:
        pass
