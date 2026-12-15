from unittest.mock import patch

from utils.curl_builder import CURL_ATTACHMENT_ID, attach_curl, build_curl
from utils.curl_parser import parse_curl


def test_soap_request_round_trips_through_parser():
    body = "<soap:Envelope><a attr='x'>it's</a></soap:Envelope>"
    headers = {"Content-Type": "text/xml; charset=utf-8", "SOAPAction": "https://ns/UploadTransaction"}
    req = parse_curl(build_curl("POST", "https://host/svc.asmx", headers, body, insecure=True))
    assert req.method == "POST"
    assert req.url == "https://host/svc.asmx"
    assert req.headers == headers
    assert req.data == body
    assert req.verify is False


def test_query_params_are_encoded_into_url():
    req = parse_curl(build_curl("get", "https://host/api", params={"q": "a b", "n": 1}))
    assert req.method == "GET"
    assert req.url == "https://host/api?q=a+b&n=1"
    assert req.data is None
    assert req.verify is True


def test_attach_curl_names_attachment_and_never_raises():
    with patch("utils.curl_builder.allure.attach") as attach:
        attach_curl("POST", "https://host", {}, "x")
    assert attach.call_args.kwargs["name"] == f"{CURL_ATTACHMENT_ID} - Request (cURL)"

    with patch("utils.curl_builder.allure.attach", side_effect=RuntimeError("boom")):
        attach_curl("POST", "https://host", {}, "x")
