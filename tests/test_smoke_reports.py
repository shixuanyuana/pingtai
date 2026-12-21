import io
import json
import zipfile
from unittest.mock import AsyncMock

import httpx
from fastapi.testclient import TestClient

from app import main, smoke_reports


def test_store_options_use_current_account(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "stores.db")
    main.init_db()
    token = AsyncMock(return_value={"token": "mock"})
    monkeypatch.setattr(main, "ensure_token", token)
    request = AsyncMock(side_effect=[
        httpx.Response(200, json={"code": 200, "data": [
            {"id": 301, "name": "十二公", "shop_name": "球馆", "disabled_device": True},
            {"id": 302, "name": "二号场", "disabled": True}]}),
        httpx.Response(200, json={"code": 403})])
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    client = TestClient(main.app)
    path = "/api/scenarios/store-options?environment_id="
    rows = client.get(path + "1").json()
    assert rows[0] == dict(id=301, name="十二公", shop="球馆", disabled=False)
    assert rows[1]["disabled"]
    assert client.get(path + "2").status_code == 502
    token.assert_awaited_with(2)
    assert request.call_args.args == ("GET", main.get_environment(2)["base_url"].rstrip("/") + "/develop/stores-options")
    client.close()


def test_smoke_export_does_not_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "test.db")
    main.init_db()
    client = TestClient(main.app)
    monkeypatch.setattr(main, "ensure_token", AsyncMock(return_value={"token": "private-value"}))
    request = AsyncMock(side_effect=[
        httpx.Response(200, json={"code": 200}),
        httpx.Response(200, json={"code": 200}),
        httpx.Response(200, json={"code": 200, "data": {"recording_id": "test123"}}),
        httpx.Response(200, json={"code": 200}),
        httpx.Response(200, json={"code": 200, "data": ["private-value"]}),
        httpx.Response(400, json={"code": 400}),
    ])
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    payload = {"environment_id": 1, "allow_write": True, "variables": {
        "recording_name": "private-value", "voucher_code": "mock",
        "start_time": "2030-01-01 10:00:00", "end_time": "2030-01-01 10:30:00"}}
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
        assert sorted(len(e["steps"]) for e in entries) == [1, 5]
        assert "private-value" not in str(entries)
    assert request.await_count == 6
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
                                     for data in ({"reservation_id": 1}, {"id": 1, "store_id": 116,
                                         "auth_code": "private-value"}, {"id": 2}, [])])
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    client = TestClient(main.app)
    first = client.post("/api/scenarios/create-live/run", json={
        "environment_id": 1, "allow_write": True, "variables": {"start_time": "10:00", "end_time": "11:00", "voucher_code": "mock"}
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
    assert runs[0]["status"] == "passed" and len(runs[0]["request_response"]["步骤"]) == 4
    order, info, live, listing = request.await_args_list
    assert order.kwargs["json"]["store_id"] == 116
    assert order.kwargs["headers"]["Referer"].endswith("/reservation")
    assert live.kwargs["headers"]["Referer"].endswith("/match")
    assert info.kwargs["params"]["auth_code"] == live.kwargs["json"]["server_sn"]
    assert live.kwargs["json"]["stream_type"] == "h1_cloud_server"
    assert live.kwargs["json"]["start_time"] is None
    assert listing.kwargs["params"] == {"page_num": 1, "page_size": 20}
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


def test_live_cleanup_checks_association_and_removal(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "cleanup.db")
    main.init_db()
    monkeypatch.setattr(main, "ensure_token", AsyncMock(return_value={"token": "mock"}))
    with main.db() as conn:
        base = conn.execute("SELECT base_url FROM environments WHERE id=1").fetchone()[0]
    for linked, remaining, count in [(9, False, 2), (1, True, 4), (1, False, 5)]:
        main.save_live_target({"environment_id": 1, "environment": {"base_url": base},
                               "variables": {"created_reservation_id": 1, "matches_name": "demo"}}, 2)
        data = [{"match_id": 2, "status": "已结束"},
                {"total": 1, "result": [{"id": 2, "matches_status": "已结束", "live_reservation_id": linked}]},
                "", {"total": int(remaining), "result": [{"id": 1}] if remaining else []},
                {"total": 0, "result": []}]
        request = AsyncMock(side_effect=[httpx.Response(200, json={"code": 200, "data": d}) for d in data])
        monkeypatch.setattr(httpx.AsyncClient, "request", request)
        client = TestClient(main.app)
        payload = dict(environment_id=1, allow_write=True, version=main.get_live_target(1)["version"])
        result = client.post("/api/scenarios/delete-live/run", json=payload).json()
        assert result["status"] == ("passed" if count == 5 else "failed")
        assert [call.args[0] for call in request.await_args_list] == ["POST", "GET", "DELETE", "GET", "GET"][:count]
        if count > 2:
            assert request.await_args_list[2].kwargs["json"] == {"ids": [1]}
        assert client.post("/api/scenarios/delete-live/run", json=payload).status_code == 409
        assert request.await_count == count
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


def test_history_removal_is_scoped_and_independent(tmp_path, monkeypatch):
    db = tmp_path / "history.db"
    monkeypatch.setattr(main, "DB_PATH", db)
    main.init_db()
    report, other, busy = ["smoke-" + char * 32 for char in "abc"]
    with smoke_reports.connect(db) as conn:
        smoke_reports.setup(conn)
        conn.executemany("INSERT INTO smoke_runs VALUES(?,?,?,?)",
                         [(str(i), 1 if i < 105 else 2, i, '{}') for i in range(106)])
        conn.executemany("""INSERT INTO test_reports
            (id,environment_id,status,created_at,environment_name,allow_write,cases)
            VALUES(?,?,?,0,'test',0,'[]')""", [
                (report, 1, "completed"), (other, 2, "completed"),
                (busy, 1, "running"), ("normal", 1, "completed")])
    folder = smoke_reports.report_directory(db, report)
    folder.mkdir(parents=True)
    (folder / "index.html").write_text("test")
    client = TestClient(main.app)
    url = "/api/smoke-reports/history/"

    def remove(kind, ids):
        return client.request("DELETE", url + kind, json={"environment_id": 1, "ids": ids})

    assert remove("runs", []).status_code == 422
    assert remove("runs", ["1", "105"]).status_code == 409
    ids = [row["id"] for row in client.get(url + "runs?environment_id=1").json()]
    assert len(ids) == 105
    assert remove("runs", ids).json()["deleted"] == 105
    assert folder.exists()
    assert client.get(url + "runs?environment_id=2").json()[0]["id"] == "105"
    assert [r["id"] for r in client.get(url + "reports?environment_id=1").json()] == [report]
    assert remove("reports", [report, other]).status_code == 409
    assert remove("reports", [busy]).status_code == 409
    assert remove("reports", ["normal"]).status_code == 400
    assert remove("reports", ["smoke-../unsafe"]).status_code == 400
    assert folder.exists()
    assert remove("reports", [report]).json() == {"deleted": 1, "file_errors": 0}
    assert not folder.exists()
    with smoke_reports.connect(db) as conn:
        assert {row[0] for row in conn.execute("SELECT id FROM test_reports")} == {busy, other, "normal"}
    client.close()
