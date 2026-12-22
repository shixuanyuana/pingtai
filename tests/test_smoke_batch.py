import asyncio
from types import SimpleNamespace
from typing import get_type_hints

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import main, smoke_batch, smoke_reports


@pytest.mark.parametrize("business", ["reservation_orders", "recordings"])
def test_auto_voucher(monkeypatch, business):
    from unittest.mock import AsyncMock
    session = dict(environment_id=2, environment={"base_url": "https://example.invalid"},
                   variables={}, steps=[], id="mock")
    monkeypatch.setattr(main, "ensure_token", AsyncMock(return_value={"token": "mock"}))
    rows = [{"voucher_code": "expired", "runtime_status": "expired"}, {"voucher_code": "usable"}]
    request = AsyncMock(return_value={"status": "passed", "json": {"data": {"vouchers": rows}}})
    monkeypatch.setattr(main, "scenario_request", request)
    assert asyncio.run(main.resolve_voucher(session, business)) is None
    assert request.await_args.kwargs["params"] == {"business_type": business}
    assert session["variables"]["voucher_code"] == "usable"
    assert asyncio.run(main.resolve_voucher(session, business)) is None
    assert request.await_count == 1
    session["variables"].clear()
    rows.clear()
    assert asyncio.run(main.resolve_voucher(session, business))["state"] == "failed"


@pytest.mark.parametrize("kind", ["test", "prod"])
def test_batch_dependencies_and_isolated_report(tmp_path, monkeypatch, kind):
    database = tmp_path / "batch.db"
    monkeypatch.setattr(main, "DB_PATH", database)
    monkeypatch.setattr(smoke_reports.shutil, "which", lambda _: None)
    main.init_db()
    env = dict(kind=kind, base_url="https://example.invalid")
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
                        linked=dict(highlight_id=42, recording_tags_id=7, panel=223, tag=955))
        handle.__annotations__ = get_type_hints(main.track_smoke.handlers[key])
        return handle

    track = SimpleNamespace(handlers={k: fake(k) for k in plan}, create_report=main.track_smoke.create_report)
    app = FastAPI()
    run_ci = smoke_batch.register(app, track, lambda: database, lambda _: env, login, choices, targets, {})
    client = TestClient(app)
    path = "/api/smoke-batches"
    data = dict(environment_id=1, base_url=env["base_url"], recording_id="archive", live_code="secret")
    assert client.post(path, json=data).status_code == 403
    data["allow_write"] = True
    if kind == "prod":
        assert client.post(path, json=data).status_code == 403
    other_kind = "test" if kind == "prod" else "prod"
    assert client.post(path, json=dict(data, confirmed_kind=other_kind)).status_code == 403
    data["confirmed_kind"] = kind
    data["page_interval_ms"] = 375
    assert client.post(path, json=dict(data, base_url="https://other.invalid")).status_code == 403
    assert client.post(path, json=dict(data, allow_write=False)).status_code == 403
    assert not calls
    assert client.post(path, json=data).status_code == 202
    job = client.get(path + "/1").json()
    assert job["status"] == "completed"
    if kind == "test":
        ci = asyncio.run(run_ci(smoke_batch.Batch(**data), "Jenkins #42"))
        assert len(ci["steps"]) == len(plan)
        assert ci["url"] != job["url"]
        with main.db() as conn:
            label = conn.execute("SELECT category FROM test_reports WHERE id=?",
                                 (ci["url"].split("/")[-1],)).fetchone()[0]
        assert label == f"Jenkins #42 · 场景通过 {len(plan)}/{len(plan)}"
    assert tuple(calls) == plan
    assert calls["page-query"].page_interval_ms == 375
    assert calls["delete-live"].version == "create-live"
    assert calls["cancel-recording"].version == "create-recording"
    assert calls["create-device"].venue_version == calls["delete-venue"].version == "create-venue"
    assert calls["delete-device"].run_id == "this-device"
    assert calls["create-server"].store_id == 3
    assert calls["create-user"].ids == calls["create-panel"].ids == [42]
    assert calls["create-highlight"].existing_tag == 7 and calls["create-highlight"].reuse_point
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
    assert len(rows) == (3 if kind == "test" else 2)
    for row in rows:
        assert row["status"] == "completed"
        assert "secret" not in row["results"]
        assert len(smoke_reports.public_report(row)["results"]) == len(plan)

    async def limited(payload):
        return dict(status="failed", planned=28, stop="limited",
                    steps=[dict(status="failed", name="GET /develop/stores-options", http_status=429)])

    limited.__annotations__ = get_type_hints(track.handlers["page-query"])
    track.handlers["page-query"] = limited
    calls.clear()
    stopped = asyncio.run(run_ci(smoke_batch.Batch(**data), "Jenkins #43"))
    assert not calls and len(stopped["steps"]) == len(plan)
    assert "1/28" in stopped["steps"][0]["reason"]
    assert all(s["status"] == "skipped" and "限流" in s["reason"] for s in stopped["steps"][1:])

    async def switch_environment(payload):
        env["kind"] = other_kind
        return {"status": "passed"}

    switch_environment.__annotations__ = get_type_hints(track.handlers["page-query"])
    track.handlers["page-query"] = switch_environment
    calls.clear()
    assert client.post(path, json=data).status_code == 202
    changed = client.get(path + "/1").json()
    assert not calls
    assert len(changed["steps"]) == len(plan)
    assert all(s["status"] == "skipped" for s in changed["steps"][1:])
