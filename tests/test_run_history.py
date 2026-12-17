import asyncio
import gc
from unittest.mock import AsyncMock, patch

import httpx

from app import main


def test_metrics_include_last_result_beyond_history_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "metrics.db")
    main.init_db()
    with main.db() as conn:
        first, second = [r[0] for r in conn.execute("SELECT id FROM cases LIMIT 2")]
        conn.executemany("INSERT INTO runs(environment_id,case_id,status,duration_ms) VALUES(?,?,?,1)",
                         [(1, first, "failed"), (2, first, "passed")] + [(1, second, "passed")] * 101)
    assert len(main.list_runs(1)) == 100
    rows = main.list_runs(1, include_latest=True)
    assert len(rows) == 101
    assert rows[-1]["case_id"] == first and rows[-1]["status"] == "failed"


def test_environment_history_preserves_legacy_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "history.db")
    main.init_db()
    case = main.create_case(main.CaseIn(name="查询", method="GET", path="/query"))
    with main.db() as conn:
        conn.execute("DROP INDEX runs_by_env")
        conn.execute("ALTER TABLE runs DROP COLUMN environment_id")
        conn.execute("INSERT INTO runs(case_id,status,duration_ms) VALUES(?, 'passed', 1)", (case["id"],))
        conn.execute("UPDATE environments SET base_url='https://example.invalid'")
        first, second = [row[0] for row in conn.execute("SELECT id FROM environments LIMIT 2")]
    main.init_db()
    main.init_db()
    assert main.list_runs()[0]["environment_id"] is None
    assert main.list_runs(first) == []
    request = AsyncMock(return_value=httpx.Response(200, json={"code": 200}))
    with patch.object(httpx.AsyncClient, "request", request):
        result = asyncio.run(main.run_case(case["id"], first, authorization="mock"))
    request.assert_awaited_once()
    assert main.list_runs(first)[0]["id"] == result["id"]
    assert main.list_runs(second) == []
    assert len(main.list_runs()) == 2
    conn.close()
    gc.collect()


def test_home_assets():
    from fastapi.testclient import TestClient

    # Avoid running startup against the local database.
    client = TestClient(main.app)
    page = client.get("/").text
    for asset in ("platform.css", "cases.js", "smoke-reports.js", "platform.js"):
        path = "/assets/" + asset
        assert path in page
        assert client.get(path).status_code == 200
    assert client.get("/assets/index.html.before-pin-reservation.bak").status_code == 404
    client.close()
