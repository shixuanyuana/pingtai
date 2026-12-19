"""HTTP success must never hide business failure, including legacy cases."""
import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main, catalog


@pytest.mark.parametrize("module", [main.MODULE, catalog.MODULE])
@pytest.mark.parametrize("body,status,expected", [
    ('{"code":200}', 200, "passed"),
    ('{"code":400,"message":"场地不存在或已被删除"}', 200, "failed"),
    ('{}', 200, "failed"), ('null', 200, "failed"),
    ('[]', 200, "failed"), ('not json', 200, "failed"),
    ('{"code":null}', 200, "failed"), ('{"code":"200"}', 200, "failed"),
    ('{"code":200}', 500, "failed"),
])
def test_run_requires_business_code(tmp_path, monkeypatch, module, body, status, expected):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "cases.db")
    with TestClient(main.app) as client:
        # Insert after startup to test the execution fallback for legacy writers.
        with main.db() as conn:
            case_id = conn.execute(
                "INSERT INTO cases(name,module,method,path,assertions) VALUES(?,?,'GET','/mock',?)",
                ("mock", module, '[{"type":"status","expected":200}]')).lastrowid
        monkeypatch.setattr(httpx.AsyncClient, "request", AsyncMock(
            return_value=httpx.Response(status, text=body)))
        run = client.post(f"/api/cases/{case_id}/run", headers={"Authorization": "Bearer mock"}).json()
        assert run["status"] == expected
        check = run["assertion_results"][0]
        assert check["type"] == "json_code" and "actual" in check
        if '"code":400' in body:
            assert check["actual"] == 400 and not check["passed"]
        with main.db() as conn:
            saved = conn.execute("SELECT * FROM runs WHERE id=?", (run["id"],)).fetchone()
            assert saved["status"] == expected
            assert json.loads(saved["assertion_results"]) == run["assertion_results"]


def test_migration_and_editor(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "migration.db")
    main.init_db()
    negative = [{"type": "json_code", "expected": 400}, {"type": "contains", "expected": "error"}]
    with main.db() as conn:
        conn.execute("UPDATE cases SET assertions='[]'")
        case_id = conn.execute("SELECT id FROM cases LIMIT 1").fetchone()[0]
        conn.execute("UPDATE cases SET assertions=? WHERE id=?", (json.dumps(negative), case_id))
    main.init_db()
    with main.db() as conn:
        assert main.migrate_business_assertions(conn) == 0
        checks = [json.loads(r[0]) for r in conn.execute("SELECT assertions FROM cases")]
        assert all(any(a["type"] == "json_code" for a in c) for c in checks)
        assert negative in checks
    case = main.create_case(main.CaseIn(name="editor", method="GET", path="/mock", assertions=[]))
    assert case["assertions"] == [{"type": "json_code", "expected": 200}]
    edited = main.update_case(case["id"], main.CaseIn(name="editor", method="GET", path="/mock",
                             assertions=[{"type": "status", "expected": 200}]))
    assert edited["assertions"] == case["assertions"]
    assert main.assertion_passed(negative[0], 200, '{"code":400}')


@pytest.mark.parametrize("body,expected", [('{"code":200}', "passed"),
    ('{"code":400}', "failed"), ('{}', "failed"), ('[]', "failed"), ('invalid', "failed")])
def test_scenario_requires_code(body, expected):
    client = AsyncMock()
    client.request.return_value = httpx.Response(200, text=body)
    result = asyncio.run(main.scenario_request(client, "GET", "https://example.invalid", {}))
    assert result["status"] == expected
