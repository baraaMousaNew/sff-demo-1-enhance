import pytest

from utils.rest.response import json_path
from utils.rest.response.json_path import JsonPathError


def doc():
    return {"requestId": "r1", "licenses": [{"n": "A"}, {"n": "B"}], "meta": {"tags": ["x", "y"]}}


@pytest.mark.parametrize("path,expected", [
    ("requestId", "r1"),
    ("licenses[2].n", "B"),
    ("licenses.n", "A"),                 # bare list key traverses into the 1st item
    ("licenses[1]", {"n": "A"}),
    ("meta.tags[2]", "y"),
    ("", None),
])
def test_get(path, expected):
    d = doc()
    assert json_path.get(d, path) == (d if path == "" else expected)


def test_get_root_list():
    assert json_path.get([{"u": 1}, {"u": 2}], "[2].u") == 2


@pytest.mark.parametrize("path", ["missing", "licenses[3].n", "requestId.x", "licenses[0].n", "a..b"])
def test_get_errors(path):
    with pytest.raises(JsonPathError):
        json_path.get(doc(), path)


def test_set_existing_and_new_key():
    d = doc()
    json_path.set_value(d, "licenses[2].n", "Z")
    json_path.set_value(d, "licenses[1].extra", 5)
    assert d["licenses"] == [{"n": "A", "extra": 5}, {"n": "Z"}]


def test_set_list_item_and_missing_parent():
    d = doc()
    json_path.set_value(d, "meta.tags[1]", "q")
    assert d["meta"]["tags"] == ["q", "y"]
    with pytest.raises(JsonPathError):
        json_path.set_value(d, "nope.child", 1)


def test_remove_key_and_item():
    d = doc()
    json_path.remove(d, "licenses[1]")
    json_path.remove(d, "requestId")
    assert d == {"licenses": [{"n": "B"}], "meta": {"tags": ["x", "y"]}}
    with pytest.raises(JsonPathError):
        json_path.remove(d, "requestId")


def test_repeat_inserts_copies_after_item():
    d = doc()
    json_path.repeat(d, "licenses[1]", 3)
    assert [x["n"] for x in d["licenses"]] == ["A", "A", "A", "B"]
    d["licenses"][1]["n"] = "changed"
    assert d["licenses"][0]["n"] == "A"          # deep copies


def test_repeat_with_fresh_item_zero_and_one():
    d = doc()
    json_path.repeat(d, "licenses", 2, fresh_item=lambda: {"n": "fresh"})
    assert [x["n"] for x in d["licenses"]] == ["A", "fresh", "B"]
    json_path.repeat(d, "licenses[3]", 1)        # only checks existence
    json_path.repeat(d, "licenses[2]", 0)
    assert [x["n"] for x in d["licenses"]] == ["A", "B"]
    with pytest.raises(JsonPathError):
        json_path.repeat(d, "licenses[5]", 1)


def test_repeat_on_plain_key():
    d = doc()
    json_path.repeat(d, "requestId", 1)
    json_path.repeat(d, "requestId", 0)
    assert "requestId" not in d
    with pytest.raises(JsonPathError):
        json_path.repeat(d, "meta", 2)
    with pytest.raises(JsonPathError):
        json_path.repeat(d, "requestId", 1)
    json_path.repeat(d, "licenses", 0)            # bare list key + 0 removes the whole key
    assert "licenses" not in d


def test_first_item_path():
    assert json_path.first_item_path("a[3].b[2].c") == "a[1].b[1].c"
