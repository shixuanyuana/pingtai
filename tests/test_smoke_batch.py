from types import SimpleNamespace
from typing import get_type_hints

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import main, smoke_batch, smoke_reports


def test_batch_dependencies_and_isolated_report(tmp_path, monkeypatch):
    database = tmp_path / "batch.db"
    monkeypatch.setattr(main, "DB_PATH", database)
    monkeypatch.setattr(smoke_reports.shutil, "which", lambda _: None)
    main.init_db()
    env = dict(kind="test", base_url="https://example.invalid")
    calls, names = {}, {}
    plan = smoke_batch.PLAN
    assert set(plan) == set(main.track_smoke.handlers) == set(smoke_reports.SCENARIOS)
    assert len(plan) == len(set(plan))

    async def login(_):
        return {"username": "tester"}

    async def choices(key, env_id):
        return [dict(required=True, id=9)]

    async def targets(key, env_id):
        return [dict(id=12, name="old", version="old"),
                dict(id=42, name=names[key], version="current")]

    def fake(key):
        async def handle(payload):
            calls[key] = payload
            if key.startswith("create-"):
                names[key.replace("create-", "delete-")] = (
                    getattr(payload, "name", "") or getattr(payload, "server_name", "")
                    or getattr(payload, "highlight_name", ""))
            return dict(status="passed", target_version=key, shop_id=2, store_id=3,
                        resource_id=42, server_id=42, run_id="this-device", highlight_id=42,
                        linked=dict(highlight_id=42, recording_tags_id=7))
        handle.__annotations__ = get_type_hints(main.track_smoke.handlers[key])
        return handle

    track = SimpleNamespace(handlers={k: fake(k) for k in plan}, create_report=main.track_smoke.create_report)
    app = FastAPI()
    smoke_batch.register(app, track, lambda: database, lambda _: env, login, choices, targets, {})
    client = TestClient(app)
    path = "/api/smoke-batches"
    data = dict(environment_id=1, base_url=env["base_url"], recording_id="archive", live_code="secret")
    assert client.post(path, json=data).status_code == 403
    data["allow_write"] = True
    env["kind"] = "prod"
    assert client.post(path, json=data).status_code == 403
    env["kind"] = "test"
    assert client.post(path, json=data).status_code == 202
    job = client.get(path + "/1").json()
    assert job["status"] == "completed"
    assert tuple(calls) == plan
    assert calls["delete-live"].version == "create-live"
    assert calls["cancel-recording"].version == "create-recording"
    assert calls["create-device"].venue_version == calls["delete-venue"].version == "create-venue"
    assert calls["delete-device"].run_id == "this-device"
    assert calls["create-server"].store_id == 3
    assert calls["create-user"].ids == calls["create-panel"].ids == [42]
    assert calls["view-highlight"].recording_tags_id == 7
    for key in names.keys() & calls.keys():
        if hasattr(calls[key], "target_id"):
            assert calls[key].version == "current"
    assert "secret" not in str(job)
    assert all(s["status"] == "passed" for s in job["steps"])

    async def fail(payload: main.VenueScenarioIn):
        return {"status": "failed"}

    track.handlers["create-venue"] = fail
    calls.clear()
    data["recording_id"] = ""
    assert client.post(path, json=data).status_code == 202
    second = client.get(path + "/1").json()
    assert second["url"] != job["url"]
    assert "delete-venue" not in calls and "create-device" not in calls
    assert "delete-highlight" not in calls and "delete-role" in calls
    assert any(step["status"] == "skipped" for step in second["steps"])
    with smoke_reports.connect(database) as conn:
        rows = conn.execute("SELECT * FROM test_reports").fetchall()
    assert len(rows) == 2
    for row in rows:
        assert row["status"] == "completed"
        assert "secret" not in row["results"]
        assert len(smoke_reports.public_report(row)["results"]) == len(plan)
