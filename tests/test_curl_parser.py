import pytest

from utils.curl_parser import parse_curl, CurlParseError


def test_bash_multiline_post_json():
    req = parse_curl("curl -X POST 'https://api.test/post' \\\n"
                     "  -H 'Content-Type: application/json' \\\n"
                     "  --data-raw '{\"a\": 1}'")
    assert req.method == "POST"
    assert req.url == "https://api.test/post"
    assert req.headers == {"Content-Type": "application/json"}
    assert req.data == '{"a": 1}'


def test_windows_cmd_style():
    req = parse_curl('curl ^"https://api.test/get?x=1^" ^\n  -H ^"accept: */*^" ^\n  --compressed')
    assert req.method == "GET"
    assert req.url == "https://api.test/get?x=1"
    assert req.headers == {"accept": "*/*"}


def test_combined_short_flags_and_auth():
    req = parse_curl("curl -sSkL -XPUT https://api.test/a -d a=1 -d b=2 -u me:pw")
    assert req.method == "PUT"
    assert req.data == "a=1&b=2"
    assert req.auth == ("me", "pw")
    assert req.verify is False and req.allow_redirects is True


def test_get_with_urlencoded_data_moves_to_query():
    req = parse_curl('curl -G https://api.test/s --data-urlencode "q=hello world"')
    assert req.method == "GET"
    assert req.url == "https://api.test/s?q=hello+world"
    assert req.data is None


def test_data_from_file(tmp_path):
    (tmp_path / "body.xml").write_text("<a>\n1</a>", encoding="utf-8")
    req = parse_curl("curl https://api.test --data-binary @body.xml", base_dir=str(tmp_path))
    assert req.data == "<a>\n1</a>"


@pytest.mark.parametrize("cmd", ["", "wget http://x", "curl -H", "curl -X POST"])
def test_invalid_commands(cmd):
    with pytest.raises(CurlParseError):
        parse_curl(cmd)
