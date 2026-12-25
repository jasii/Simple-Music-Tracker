"""The API answers JSON for bad requests and unknown paths, never a 500 or a page."""


def test_metadata_order_round_trip(client):
    res = client.get("/api/metadata/order")
    assert res.status_code == 200
    field = next(f for f in res.get_json()["fields"] if len(f["order"]) > 1)
    wanted = list(reversed(field["order"]))

    res = client.post("/api/metadata/order", json={"capability": field["key"], "keys": wanted})
    assert res.status_code == 200
    assert res.get_json()["order"] == wanted

    fields = client.get("/api/metadata/order").get_json()["fields"]
    assert next(f for f in fields if f["key"] == field["key"])["order"] == wanted


def test_json_body_that_is_not_an_object(client):
    for body in ("[]", '["a"]', '"x"', "1", "false"):
        res = client.post("/api/auth/login", data=body, content_type="application/json")
        assert res.status_code == 400, body
        assert res.get_json() == {"error": "expected a JSON object"}


def test_unknown_api_path_is_json_404(client):
    for method in (client.get, client.post, client.delete):
        res = method("/api/nope")
        assert res.status_code == 404
        assert res.is_json and res.get_json()["error"]


def test_wrong_method_is_json_405(client):
    res = client.delete("/api/metadata/order")
    assert res.status_code == 405
    assert res.is_json and res.get_json()["error"]
    assert "GET" in res.headers["Allow"]


def test_page_routes_keep_html_errors(client):
    res = client.post("/artists")
    assert res.status_code == 405
    assert res.mimetype == "text/html"
