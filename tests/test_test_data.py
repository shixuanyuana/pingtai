import json
import time
from unittest.mock import AsyncMock

import pytest

from app import main
from app.test_data import TestDataContext as _TestDataContext, case_markers, is_exception_case, MissingPrecondition


@pytest.fixture
def context(tmp_path):
    main_db = tmp_path / "test-data.db"
    old_path = main.DB_PATH
    main.DB_PATH = main_db
    main.init_db()
    with main.db() as conn:
        conn.execute("UPDATE environments SET base_url=?,variables=? WHERE id=1",
                     ("http://local.test", json.dumps({"matches_name": "existing"})))
        conn.execute("""CREATE TABLE venue_targets (
            environment_id INTEGER PRIMARY KEY, version TEXT, base_url TEXT,
            shop_id INTEGER, store_id INTEGER, shop_name TEXT, store_name TEXT, status TEXT)""")
        conn.execute("INSERT INTO venue_targets VALUES(1,'v','http://local.test',10,20,'shop','store','ready')")
        conn.execute("""CREATE TABLE live_targets (
            environment_id INTEGER PRIMARY KEY, version TEXT, base_url TEXT,
            reservation_id INTEGER, match_id INTEGER, name TEXT, status TEXT)""")
        conn.execute("INSERT INTO live_targets VALUES(1,'v','http://local.test',30,40,'match','ready')")
        conn.execute("""CREATE TABLE IF NOT EXISTS recording_targets (
            environment_id INTEGER PRIMARY KEY, version TEXT, base_url TEXT,
            recording_id TEXT, name TEXT, status TEXT)""")
        conn.execute("INSERT INTO recording_targets VALUES(1,'v','http://local.test','rec-1','recording','ready')")
        conn.execute("""CREATE TABLE device_targets (
            run_id TEXT PRIMARY KEY, environment_id INTEGER, base_url TEXT,
            status TEXT, report TEXT, created_at REAL DEFAULT 1)""")
        conn.execute("INSERT INTO device_targets VALUES('run',1,'http://local.test','ready',?,1)",
                     (json.dumps({"device_id": 50}),))
        conn.execute("INSERT INTO auth_profiles(environment_id,username,password_hash,token,token_expires_at) VALUES(1,'u','h','stored',?)",
                     (int(time.time()) + 3600,))
        conn.execute("INSERT INTO cases(name,module,category,method,path,params,body) VALUES(?,?,?,?,?,?,?)",
                     ('关联查询', main.MODULE, '测试', 'GET', '/develop/matches/{{match_id}}', '{}', ''))
        conn.execute("INSERT INTO cases(name,module,category,method,path,params,body) VALUES(?,?,?,?,?,?,?)",
                     ('缺少设备', main.MODULE, '测试', 'GET', '/develop/devices/{{device_id}}', '{}', ''))
        conn.execute("INSERT INTO cases(name,module,category,method,path,params,body) VALUES(?,?,?,?,?,?,?)",
                     ('异常空值', main.MODULE, '测试', 'POST', '/develop/example', '{}', '{"value":""}'))
    try:
        yield _TestDataContext(str(main_db), 1, acquire_token=AsyncMock(return_value={"token": "new"}))
    finally:
        main.DB_PATH = old_path


def test_context_resolves_only_ready_related_data(context):
    import sqlite3
    with sqlite3.connect(context.database) as conn:
        case_id = conn.execute("SELECT id FROM cases WHERE path=?", ("/develop/matches/{{match_id}}",)).fetchone()[0]
    case = context.case(case_id)
    result = context.preflight(case)
    assert result.ok
    assert result.variables["match_id"] == 40
    assert result.sources["match_id"] == "live_targets（ready）"
    assert context.factory.get("start_time")


def test_missing_relation_is_explicit(context):
    import sqlite3
    with main.db() as conn:
        conn.execute("UPDATE device_targets SET status='check_required'")
    fresh = _TestDataContext(context.database, 1)
    with sqlite3.connect(context.database) as conn:
        case_id = conn.execute("SELECT id FROM cases WHERE path=?", ("/develop/devices/{{device_id}}",)).fetchone()[0]
    case = fresh.case(case_id)
    result = fresh.preflight(case)
    assert not result.ok
    assert "device_id" in result.reason


def test_token_manager_uses_stored_token_without_acquiring(context):
    token = __import__('asyncio').run(context.token_header())
    assert token == "Bearer stored"
    context.token_manager.acquire.assert_not_called()


def test_exception_case_is_preserved_and_markers_are_explicit():
    assert is_exception_case("校验非法状态", [{"type": "json_code", "expected": 400}])
    assert case_markers("GET", "/develop/matches") == ["readonly"]
    assert case_markers("POST", "/develop/devices/1/command") == ["device_control", "high_risk"]
    assert case_markers("DELETE", "/develop/recordings/1") == ["delete", "high_risk"]


def test_no_token_without_acquirer_is_not_fabricated(tmp_path, monkeypatch):
    db_path = tmp_path / "no-token.db"
    monkeypatch.setattr(main, "DB_PATH", db_path)
    main.init_db()
    with pytest.raises(MissingPrecondition, match="Token"):
        __import__('asyncio').run(_TestDataContext(str(db_path), 1).token_header())
