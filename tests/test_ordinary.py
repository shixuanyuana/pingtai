from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.ordinary import register


def client_for(responses, calls):
    async def login(env_id):
        return {"token": "test"}

    async def request(client, method, url, headers, **kwargs):
        calls.append((method, url.split("/develop/")[1], kwargs))
        data = responses.pop(0)
        return dict(status="passed", json={"data": data}, response="private", business_code=200)

    app = FastAPI()
    register(app, lambda key: lambda fn: fn, lambda env: {"base_url": "https://example.invalid"}, login, request)
    return TestClient(app)


@pytest.mark.parametrize("action,path,key,name", [
    ("delete-server", "servers", "id", "server_name"),
    ("delete-shop", "shops", "id", "name"),
    ("delete-highlight", "highlights", "highlights_id", "highlights_name"),
])
def test_delete(action, path, key, name):
    calls = []
    before = {"result": [{key: 7, name: "test"}]}
    client = client_for([before, before, before, {"result": []}], calls)
    url = f"/api/scenarios/{action}/run"
    payload = dict(environment_id=2, target_id=7, target_name="old", allow_write=True)
    assert client.post(url, json=payload).status_code == 409
    assert len(calls) == 1
    payload["target_name"] = "test"
    assert client.post(url, json=payload).json()["status"] == "passed"
    assert calls[2][:2] == ("DELETE", "highlights/7" if path == "highlights" else path)
    assert calls[2][2]["body"] == (None if path == "highlights" else {"ids": [7]})
    assert calls[-1][:2] == ("GET", path)


def test_create_server():
    calls = []
    client = client_for([[{"id": 8, "shop_id": 5}], {"server": {"id": 9}}, {"result": [{"id": 9}]}], calls)
    payload = dict(environment_id=2, shop_id=5, store_id=8, server_name="test", server_sn="sn")
    url = "/api/scenarios/create-server/run"
    assert client.post(url, json=payload).status_code == 403
    assert not calls
    result = client.post(url, json=dict(payload, allow_write=True)).json()
    assert result["server_id"] == 9
    assert calls[1][2]["body"] == dict(shop_id=5, store_id=8, server_name="test", server_sn="sn",
                                      is_overseas=False, is_test=0, is_clound=1)


def test_query():
    calls = []
    client = client_for(["private"] * 28, calls)
    result = client.post("/api/scenarios/page-query/run", json={"environment_id": 2})
    assert result.json()["status"] == "passed" and "private" not in result.text
    assert len(calls) == 28 and all(method == "GET" for method, _, _ in calls)
    assert [args["params"]["is_clound"] for _, path, args in calls if path == "servers"] == [1, 0]
