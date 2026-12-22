from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import sqlite3
from app import links, ordinary

from app.ordinary import register


def client_for(responses, calls):
    async def login(env_id):
        return {"token": "test", "username": "test"}

    async def request(client, method, url, headers, **kwargs):
        calls.append((method, url.split("/develop/")[1], kwargs))
        data = responses.pop(0)
        if isinstance(data, tuple):
            http, code = data
            return dict(status="failed", http_status=http, business_code=code if type(code) is int else None,
                        json={"code": code}, duration_ms=320, response="private")
        return dict(status="passed", json={"data": data}, response="private", business_code=200)

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    app = FastAPI()
    app.state.db = lambda: conn
    register(app, lambda key: lambda fn: fn, lambda env: {"base_url": "https://example.invalid"}, login, request, app.state.db)
    return TestClient(app)


@pytest.mark.parametrize("action,path,key,name", [
    ("delete-user", "auth/users", "id", "username"),
    ("delete-group", "groups", "groups_id", "groups_name"),
    ("delete-panel", "tag-panels", "tag_panels_id", "tag_panels_name"),
    ("delete-role", "roles", "roles_id", "slug"),
    ("delete-server", "servers", "id", "server_name"),
    ("delete-highlight", "highlights", "highlights_id", "highlights_name"),
])
def test_delete(action, path, key, name):
    calls = []
    before = {"result": [{key: 7, name: "test"}]}
    client = client_for([before, before, {"result": []}], calls)
    url = f"/api/scenarios/{action}/run"
    payload = dict(environment_id=2, target_id=7, target_name="old", allow_write=True)
    assert client.post(url, json=payload).status_code == 409
    assert not calls
    links.remember(client.app.state.db, (2, "https://example.invalid", "test"), action, 7, "test")
    rows = client.get(f"/api/ordinary/{action}/targets?environment_id=2").json()
    payload["version"] = rows[0]["version"]
    assert client.post(url, json=payload).status_code == 409
    payload["target_name"] = "test"
    assert client.post(url, json=payload).json()["status"] == "passed"
    assert client.post(url, json=payload).status_code == 409
    by_path = path in ("groups", "tag-panels", "highlights")
    assert calls[1][:2] == ("DELETE", path + "/7" if by_path else path)
    assert calls[1][2]["body"] == (None if by_path else {"ids": [7]})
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


@pytest.mark.parametrize("kind,key,field", [
    ("group", "groups_id", "groups_name"), ("panel", "tag_panels_id", "tag_panels_name"),
    ("role", "roles_id", "slug"), ("user", "id", "username"),
])
def test_created_target_is_scoped_and_consumed(kind, key, field):
    row = {key: 17, field: "same-name"}
    listing = {"result": [{key: 9, field: "same-name"}, row]}
    calls = []
    client = client_for([row, listing, listing, {}, {"result": [listing["result"][0]]}], calls)
    payload = dict(environment_id=2, allow_write=True)
    create = dict(payload, name="same-name", password="example", ids=[3])
    result = client.post(f"/api/scenarios/create-{kind}/run", json=create)
    assert result.json()["resource_id"] == 17
    url = f"/api/ordinary/delete-{kind}/targets"
    assert not client.get(url, params={"environment_id": 3}).json()
    target, = client.get(url, params={"environment_id": 2}).json()
    assert target["id"] == 17
    delete = dict(payload, target_name=target["name"], target_id=17, version=target["version"])
    assert client.post(f"/api/scenarios/delete-{kind}/run", json=delete).json()["status"] == "passed"
    assert not client.get(url, params={"environment_id": 2}).json()


def test_role_rejects_missing_permissions_before_post():
    calls = []
    client = client_for([], calls)
    result = client.post("/api/scenarios/create-role/run", json={
        "environment_id": 2, "allow_write": True, "name": "example", "ids": []})
    assert result.status_code == 422
    assert "权限" in result.json()["detail"]
    assert not calls


def test_query(monkeypatch):
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    sleep = AsyncMock()
    monkeypatch.setattr(ordinary, "asyncio", SimpleNamespace(sleep=sleep))
    calls = []
    client = client_for(["private"] * 28, calls)
    result = client.post("/api/scenarios/page-query/run", json={"environment_id": 2})
    assert result.json()["status"] == "passed" and "private" not in result.text
    assert len(calls) == 28 and all(method == "GET" for method, _, _ in calls)
    assert [args["params"]["is_clound"] for _, path, args in calls if path == "servers"] == [1, 0]
    assert sleep.await_count == 27
    assert all(call.args == (0.1,) for call in sleep.await_args_list)
    assert len({step["name"] for step in result.json()["steps"]}) == 28


@pytest.mark.parametrize("responses,reason", [
    ([(429, 400)], "limited"),
    ([(200, "429")], "limited"),
    ([(401, None)], "unauthorized"),
    ([(200, "40003")], "unauthorized"),
    ([(0, None), (502, None), (504, None)], "unavailable"),
])
def test_query_stop(responses, reason):
    calls = []
    client = client_for(responses.copy(), calls)
    response = client.post("/api/scenarios/page-query/run", json={"environment_id": 2, "page_interval_ms": 0})
    result = response.json()
    assert result["status"] == "failed" and result["stop"] == reason
    assert len(calls) == len(result["steps"]) == len(responses)
    assert result["planned"] == 28 and "private" not in response.text
    assert "320 ms" in result["message"]


def test_query_keeps_failures_and_checks_other_pages():
    calls = []
    client = client_for([(503, None), (0, None), (200, 400), (0, None)] + [None] * 24, calls)
    for invalid in (-1, 2001):
        assert client.post("/api/scenarios/page-query/run", json={
            "environment_id": 2, "page_interval_ms": invalid}).status_code == 422
    assert not calls
    result = client.post("/api/scenarios/page-query/run", json={"environment_id": 2, "page_interval_ms": 0}).json()
    assert result["status"] == "failed" and not result["stop"]
    assert "24/28" in result["message"] and len(calls) == 28
