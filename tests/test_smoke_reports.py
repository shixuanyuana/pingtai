import io
import json
import zipfile
from unittest.mock import AsyncMock

import httpx
from fastapi.testclient import TestClient

from app import main, smoke_reports


def test_smoke_export_does_not_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "test.db")
    main.init_db()
    client = TestClient(main.app)
    monkeypatch.setattr(main, "ensure_token", AsyncMock(return_value={"token": "private-value"}))
    request = AsyncMock(side_effect=[
        httpx.Response(200, json={"code": 200, "data": {"recording_id": "test123"}}),
        httpx.Response(200, json={"code": 200, "data": ["private-value"]}),
        httpx.Response(400, json={"code": 400}),
    ])
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    payload = {"environment_id": 1, "allow_write": True, "variables": {
        "recording_name": "private-value", "start_time": "10:00", "end_time": "10:30"}}
    for expected in ("passed", "failed"):
        result = client.post("/api/scenarios/create-recording/run", json=payload)
        assert result.json()["state"] == expected
    history = client.get("/api/smoke-reports?environment_id=1").json()
    assert "private-value" not in str(history)
    runs = history["runs"]
    assert [r["status"] for r in runs] == ["failed", "passed"]
    selection = {"run_ids": [r["id"] for r in runs], "environment_id": 2}
    assert client.post("/api/smoke-reports", json=selection).status_code == 409
    selection["environment_id"] = 1
    report = client.post("/api/smoke-reports", json=selection).json()
    path = "/api/reports/" + report["id"]
    info = client.get(path).json()
    assert info["status"] == "completed"
    assert info["passed_count"] == info["failed_count"] == 1
    assert client.get("/api/reports").json() == []
    assert "场景冒烟测试报告" in client.get(report["url"]).text
    if smoke_reports.shutil.which("allure"):
        assert info["allure_available"], info["error"]
        assert client.get(report["url"] + "/allure/index.html").is_success
    with zipfile.ZipFile(io.BytesIO(client.get(path + "/download?format=zip").content)) as archive:
        entries = [json.loads(archive.read(n)) for n in archive.namelist() if n.endswith("-result.json")]
        assert len(entries) == 2
        assert sorted(len(e["steps"]) for e in entries) == [1, 2]
        assert "private-value" not in str(entries)
    assert request.await_count == 3
    monkeypatch.setattr(smoke_reports.shutil, "which", lambda _: None)
    fallback = client.post("/api/smoke-reports", json=selection).json()
    assert "Allure CLI" in client.get(fallback["url"]).text
    assert client.get("/api/reports/" + fallback["id"] + "/download").is_success
    client.close()


def test_live_continuation_updates_one_record(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "live.db")
    main.init_db()
    monkeypatch.setattr(main, "ensure_token", AsyncMock(return_value={"token": "private-value"}))
    request = AsyncMock(side_effect=[httpx.Response(200, json={"code": 200, "data": data})
                                     for data in ({"reservation_id": 1}, {"id": 2}, [])])
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    client = TestClient(main.app)
    first = client.post("/api/scenarios/create-live/run", json={
        "environment_id": 1, "allow_write": True, "variables": {"start_time": "10:00", "end_time": "11:00"}
    }).json()
    assert first["state"] == "needs_input"
    url = "/api/smoke-reports?environment_id=1"
    paused = client.get(url).json()["runs"][0]
    assert paused["status"] == "skipped"
    final = client.post("/api/scenarios/create-live/continue", json={
        "session_id": first["session_id"], "allow_write": True, "variables": {"auth_code": "private-value"}
    }).json()
    assert final["state"] == "passed"
    runs = client.get(url).json()["runs"]
    assert len(runs) == 1 and runs[0]["id"] == paused["id"]
    assert runs[0]["status"] == "passed" and len(runs[0]["request_response"]["步骤"]) == 3
    assert first["session_id"] not in str(runs) and "private-value" not in str(runs)
    client.close()


def test_delete_venue_records_cleanup_history(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "venue.db")
    main.init_db()
    monkeypatch.setattr(main, "ensure_token", AsyncMock(return_value={"token": "private-value"}))
    request = AsyncMock(side_effect=[
        httpx.Response(200, json={"code": 200, "data": {"id": 901}}),
        httpx.Response(200, json={"code": 200, "data": {"id": 902, "shop_id": 901}}),
        httpx.Response(200, json={"code": 200}),
        httpx.Response(200, json={"code": 200}),
    ])
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    client = TestClient(main.app)
    created = client.post("/api/scenarios/create-venue/run", json={
        "environment_id": 1, "allow_write": True, "name": "报告球馆",
        "stores_name": "报告场地",
    }).json()
    assert created["status"] == "passed"
    target = client.get("/api/scenarios/delete-venue?environment_id=1").json()
    deleted = client.post("/api/scenarios/delete-venue/run", json={
        "environment_id": 1, "version": target["version"],
    }).json()
    assert deleted["status"] == "passed"
    history = client.get("/api/smoke-reports?environment_id=1").json()["runs"]
    assert [run["name"] for run in history[:2]] == ["删除场地和球馆", "添加球馆和场地"]
    assert all(run["status"] == "passed" for run in history[:2])
    assert request.await_count == 4
    client.close()


def test_device_summary_is_scoped_to_current_action():
    create = {"name": "创建设备", "status": "passed", "form": {"secret": "private-value"}}
    delete = {"name": "删除设备", "status": "failed", "body": {"ids": [1]}}
    for key, state, expected, steps in [
        ("create-device", "ready", "passed", [create]),
        ("delete-device", "check_required", "failed", [create, delete]),
        ("delete-device", "deleted", "passed", [create, dict(delete, status="passed")]),
    ]:
        entry = smoke_reports.summarize(key, {"status": state, "steps": steps}, 0, "")
        assert entry["status"] == expected
        assert entry["request_response"]["步骤"] == [{"name": steps[-1]["name"], "status": expected}]
        assert "private-value" not in str(entry)
