import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app import main


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(main, "ensure_token", AsyncMock(return_value={"token": ""}))
    with main.db() as conn:
        conn.execute("""CREATE TABLE recording_targets (
            environment_id INTEGER PRIMARY KEY, version TEXT, base_url TEXT,
            recording_id INTEGER, name TEXT, status TEXT)""")
        conn.execute("INSERT INTO recording_targets VALUES(99,'old','',123,'old','cancelled')")
    conn.close()
    main.init_db()
    assert main.get_recording_target(99)["recording_id"] == "123"
    return main.list_environments()[0]["id"]


@pytest.mark.parametrize("mode", ["direct", "list", "ambiguous", "wrong_id", "wrong_status"])
def test_create_then_cancel(environment, monkeypatch, mode):
    fields = dict(recording_name="demo", store_id=300, start_time="2030-01-01 10:00:00",
                  end_time="2030-01-01 10:30:00")
    key = "0012e3" if mode == "list" else "001AaB42"
    item = dict(fields, recording_id=key)
    created = {} if mode in ("list", "ambiguous") else {"recording_id": key, "id": 5}
    rows = [dict(item, recording_id="other", store_id=301), item]
    if mode == "ambiguous":
        rows.append(dict(item, recording_id="duplicate"))
    cancelled = dict(recording_id="other" if mode == "wrong_id" else key,
                     recording_status="running" if mode == "wrong_status" else "cancelled",
                     video_status="cancelled", refund_apply={"success": False, "message": "no refund"})
    request = AsyncMock(side_effect=[httpx.Response(200, json={"code": 200, "data": data})
                                     for data in ([], {}, created, [], {"list": rows}, cancelled, {"data": []})])
    fields["voucher_code"] = "mock"
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    result = asyncio.run(main.run_create_recording_scenario(
        main.ScenarioRunIn(environment_id=environment, variables=fields, allow_write=True)))
    target = main.get_recording_target(environment)
    payload = main.RecordingCancellation(environment_id=environment, version=target["version"], allow_write=True)
    if mode == "ambiguous":
        assert target["status"] == "missing_id"
        assert result["state"] == "failed"
    else:
        assert result["variables"]["recording_id"] == target["recording_id"] == key
        assert target["status"] == "ready"
        outcome = asyncio.run(main.cancel_recording_scenario(payload))
        cancel = request.await_args_list[5]
        assert cancel.args[0] == "POST"
        assert cancel.args[1].endswith("/develop/recordings/cancel/" + key)
        assert cancel.kwargs["json"] == {"request_reason": "48156"}
        assert request.await_args_list[3].kwargs["params"]["end_time"] == "2030-01-31"
        assert outcome["refund_message"] == "no refund"
        failed = mode.startswith("wrong")
        assert outcome["status"] == ("failed" if failed else "passed")
        assert main.get_recording_target(environment)["status"] == ("check_required" if failed else "cancelled")
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.cancel_recording_scenario(payload))
    assert error.value.status_code == 409
    assert request.await_count == (5 if mode == "ambiguous" else 6 if mode.startswith("wrong") else 7)
