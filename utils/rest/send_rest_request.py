"""One SendDualSystemRequest implementation for every REST transaction, driven by its registry definition."""
import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

import allure

from utils.request_sender.send_request import SendDualSystemRequest, _format_unused_live_data
from utils.rest.auth.auth_provider import AuthProvider
from utils.rest.auth.auth_provider_factory import create_auth_provider
from utils.rest.base_url_resolver import BaseUrlResolver, NEW_SYSTEM, OLD_SYSTEM, PRODUCTION_ENV, PTE_ENV
from utils.rest.registry import RestTransactionDefinition
from utils.rest.rest_client import RestClient

# Allure attachment IDs shared with the SOAP senders (CSV / Azure reports look these up).
_URL_IDS = {"old": "502a68", "new": "1dac54", "dual_new": "084971", "prod": "3c4909", "pte": "8d6142"}
_REQUEST_ID = "98efcb"
_FIRST_RESPONSE_ID = "33a829"
_SECOND_RESPONSE_ID = "a4b5d4"


@dataclass
class PreparedRestRequest:
    """Everything resolved for one send, except the base URL and auth (those depend on the system)."""
    body: Any = None
    path: str = ""
    headers: Mapping = field(default_factory=dict)
    query: Mapping = field(default_factory=dict)


def _pretty(content: Optional[str]):
    try:
        return json.dumps(json.loads(content), indent=2, ensure_ascii=False), allure.attachment_type.JSON
    except (TypeError, ValueError):
        return content or "", allure.attachment_type.TEXT


class SendRestRequest(SendDualSystemRequest):

    def __init__(self, definition: RestTransactionDefinition, prepared: PreparedRestRequest,
                 remaining_live_data: Optional[str] = None, client: Optional[RestClient] = None,
                 url_resolver: Optional[BaseUrlResolver] = None, auth_provider: Optional[AuthProvider] = None):
        super().__init__(prepared.body, remaining_live_data)
        self.definition = definition
        self.prepared = prepared
        self.client = client or RestClient()
        self.resolver = url_resolver or BaseUrlResolver(definition.service)
        self._auth = auth_provider

    # --- SendDualSystemRequest -----------------------------------------------------------------------------------
    def send_request_new_system(self):
        self._check_live_data_consumed()
        return self._send(NEW_SYSTEM, None, "New System", _URL_IDS["new"], _SECOND_RESPONSE_ID)

    def send_request_old_system(self):
        self._check_live_data_consumed()
        return self._send(OLD_SYSTEM, None, "Old System", _URL_IDS["old"], _FIRST_RESPONSE_ID)

    def send_request_dual_systems(self):
        self._check_live_data_consumed()
        self._require_system(OLD_SYSTEM)
        old = self._send(OLD_SYSTEM, None, "Old System", _URL_IDS["old"], _FIRST_RESPONSE_ID)
        new = self._send(NEW_SYSTEM, None, "New System", _URL_IDS["dual_new"], _SECOND_RESPONSE_ID)
        return [old, new]

    def send_request_dual_old_system(self):
        self._check_live_data_consumed()
        self._require_system(OLD_SYSTEM)
        prod = self._send(OLD_SYSTEM, PRODUCTION_ENV, "Old System Production", _URL_IDS["prod"], _FIRST_RESPONSE_ID)
        pte = self._send(OLD_SYSTEM, PTE_ENV, "Old System PTE", _URL_IDS["pte"], _SECOND_RESPONSE_ID)
        return [prod, pte]

    # --- internals -----------------------------------------------------------------------------------------------
    @property
    def auth(self) -> AuthProvider:
        if self._auth is None:
            self._auth = create_auth_provider(self.definition.service, self.resolver)
        return self._auth

    def _check_live_data_consumed(self):
        if self.variables:
            raise Exception("Live data not fully consumed. The following entries could not be matched to any field "
                            f"in the template:\n{_format_unused_live_data(self.variables)}")

    def _require_system(self, system_key):
        # Fail before anything is sent, instead of after the first system already received the request.
        self.resolver.base_url(system_key, PTE_ENV if system_key == OLD_SYSTEM else None)

    def _url(self, system_key, env):
        path = self.prepared.path or ""
        if path and not path.startswith("/"):
            path = "/" + path
        return self.resolver.base_url(system_key, env) + path

    def _headers(self, system_key):
        headers = dict(self.definition.service.default_headers)
        headers.update(self.prepared.headers or {})
        self.auth.apply(headers, system_key)
        return headers

    def _send(self, system_key, env, label, url_id, response_id):
        definition = self.definition
        with allure.step(f"Send {definition.name} Request - {label}"):
            url = self._url(system_key, env)
            allure.attach(f"URL: {url}\nMethod: {definition.method}", name=f"{url_id} - Request URL and action",
                          attachment_type=allure.attachment_type.TEXT)
            if self.prepared.body is not None:
                allure.attach(json.dumps(self.prepared.body, indent=2, ensure_ascii=False),
                              name=f"{_REQUEST_ID} - Request", attachment_type=allure.attachment_type.JSON)
            response = self._call(system_key, url)
            if response['status_code'] == 401 and self.auth.on_unauthorized(system_key):
                response = self._call(system_key, url)
            content, attachment_type = _pretty(response.get('content'))
            allure.attach(content, name=f"{response_id} - Response", attachment_type=attachment_type)
            return response

    def _call(self, system_key, url):
        service = self.definition.service
        return self.client.send(method=self.definition.method, url=url, headers=self._headers(system_key),
                                body=self.prepared.body, query=self.prepared.query, timeout=service.timeout,
                                verify=service.verify_tls)
