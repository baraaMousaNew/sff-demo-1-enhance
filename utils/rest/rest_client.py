"""HTTP transport for REST/JSON calls. Sibling of utils.api_client.APIClient, returning the same response dict keys."""
import json
from datetime import datetime
from typing import Any, Mapping, Optional

import requests
import urllib3

from utils.curl_builder import attach_curl

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class RawBody(str):
    """A request body sent exactly as written, e.g. text that is not valid JSON (Test Data Rest.RawBody=...)."""


def serialize_body(body: Any) -> Optional[str]:
    if body is None:
        return None
    if isinstance(body, RawBody):
        return str(body)
    return json.dumps(body, ensure_ascii=False)


class RestClient:

    def send(self, method: str, url: str, headers: Mapping, body: Any = None, query: Optional[Mapping] = None,
             timeout: float = 30, verify: bool = False) -> dict:
        """Send one request. `body` is a JSON-serializable object (or None). Never raises on HTTP error statuses."""
        body_text = serialize_body(body)
        attach_curl(method, url, dict(headers), body_text, params=query, insecure=not verify)
        start_time = datetime.now()
        try:
            response = requests.request(
                method=method,
                url=url,
                params=dict(query) if query else None,
                data=body_text.encode("utf-8") if body_text is not None else None,
                headers=dict(headers),
                timeout=timeout,
                verify=verify,
            )
        except requests.exceptions.Timeout as e:
            raise Exception(f"Request timeout after {timeout} seconds: {e}") from None
        except requests.exceptions.ConnectionError as e:
            raise Exception(f"Connection error - check URL and network: {e}") from None
        except requests.exceptions.RequestException as e:
            raise Exception(f"Request failed: {e}") from None
        end_time = datetime.now()
        return {
            'status_code': response.status_code,
            'content': response.text,
            'response_time': (end_time - start_time).total_seconds() * 1000,
            'timestamp': end_time.strftime('%Y-%m-%d %H:%M:%S'),
            'success': 200 <= response.status_code < 300,
            'request_headers': dict(headers),
            'response_headers': dict(response.headers),
            'request_xml': body_text,        # kept for consumers that read APIClient's key
            'request_body': body_text,
            'url': response.url or url,
            'method': method,
        }
