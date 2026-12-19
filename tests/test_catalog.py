from unittest.mock import AsyncMock

import httpx
from fastapi.testclient import TestClient

from app import main, catalog


def test_live_match_contract(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "live.db")
    main.init_db()
    with main.db() as conn:
        conn.execute("""UPDATE cases SET assertions='[{"type":"status","expected":200}]'
                        WHERE name='校验服务器资源'""")
        conn.execute("UPDATE cases SET assertions='[]' WHERE name='查询直播详情'")
    main.init_db()
    cases = {c["name"]: c for c in main.list_cases(category="直播列表")}
    check = cases["校验服务器资源"]
    assert not all(main.assertion_passed(a, 200, '{"code":404}') for a in check["assertions"])
    assert cases["查询直播详情"]["assertions"] == [{"type": "json_code", "expected": 200}]
    assert "{{server_sn}}" in check["body"]
    assert "{{auth_code}}" in cases["按预约授权码创建非公开云直播"]["body"]
    assert cases["添加直播-可用设备"]["params"] == {"status": 1}
    assert cases["按名称和场地查询直播"]["params"]["stores_id"] == "{{store_id}}"


def test_import_is_additive(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "catalog.db")
    main.init_db()
    with main.db() as conn:
        conn.execute("DELETE FROM cases WHERE module=?", (catalog.MODULE,))
        conn.execute("UPDATE cases SET assertions='[]' WHERE name='创建球馆'")
        conn.execute("""INSERT INTO cases(name,method,path,category)
                        VALUES('local','GET','/develop/tag-panels/{{panel_id}}','custom')""")
        before = [{k: r[k] for k in r.keys() if k != "assertions"}
                  for r in conn.execute("SELECT * FROM cases ORDER BY id")]
    main.init_db()
    with main.db() as conn:
        assert catalog.supplement(conn) == 0
        assert [{k: r[k] for k in r.keys() if k != "assertions"}
                for r in conn.execute("SELECT * FROM cases WHERE module!=? ORDER BY id",
                                      (catalog.MODULE,))] == before
    with TestClient(main.app) as client:
        items = client.get("/api/catalog").json()
        assert len(items) == 415 and len({d["group"] for d in items}) == 49
        assert len({d["case_id"] for d in items}) == 414
        assert all(d["case_id"] for d in items)
        removed = {
            "横幅",
            "文件夹",
            "支付回调",
            "比赛控制",
            "后台 / 小程序客服",
            "后台 / 小程序常见问题",
            "后台 / 小程序产品",
            "后台 / 小程序商务线索",
            "后台 / 球局管理",
            "后台 / 设备命令",
            "后台 / 球局推流",
            "后台 / 球局录制控制",
            "后台 / 安装包管理",
            "后台 / 服务器任务",
        }
        assert removed.isdisjoint(d["group"] for d in items)
        assert any(d["group"] == "球局管理" for d in items)
        panels = [d for d in items if d["group"] == "标签面板"]
        assert len(panels) == 6
        assert next(d for d in panels if d["name"] == "标签面板详情")["local"]
        new = next(d for d in panels if d["name"] == "创建标签面板")
        mock = AsyncMock(return_value=httpx.Response(201, json={"code": 200}))
        monkeypatch.setattr(httpx.AsyncClient, "request", mock)
        url = f"/api/cases/{new['case_id']}/run"
        assert client.post(url).status_code == 403
        args = {"tag_panels_name": "private-test", "layout_type": 1}
        response = client.post(url + "?allow_write=true", headers={"Authorization": "Bearer mock"}, json=args)
        assert response.json()["status"] == "passed"
        assert "private-test" in response.json()["request_body"]
        assert mock.await_args.kwargs["json"] == args
        assert "private-test" not in client.get("/api/runs").text
        listing = next(d for d in items if d["path"] == "/develop/highlight/list")
        mock.return_value = httpx.Response(200, json={"code": 403, "msg": "denied",
                                                     "data": [{"access_token": "private-token"}]})
        run = client.post(f"/api/cases/{listing['case_id']}/run", headers={"Authorization": "Bearer mock"},
                          json={"page_num": 2, "page_size": 10}).json()
        assert run["status"] == "failed" and run["response_status"] == 200
        assert run["assertion_results"][-1]["actual"] == 403
        assert mock.await_args.kwargs["params"] == {"page_num": 2, "page_size": 10}
        assert "page_num" in run["request_params"] and "denied" in run["response_body"]
        assert "private-token" not in str(run) and "Bearer mock" not in str(run)


def test_observed_page_queries(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "pages.db")
    main.init_db()
    snapshot = json.loads((main.ROOT / "web/assets/page-observations.json").read_text(encoding="utf-8"))
    assert len(snapshot["links"]) == 16
    with main.db() as conn:
        existing = catalog.index_cases(conn)
    for path in snapshot["schema"]:
        assert catalog.key("GET", path) in existing
    for page, path, fields in [
        ("直播订单", "/develop/recording-order", {"order_number", "matches_name"}),
        ("录像订单", "/develop/recording-orders", {"order_no", "recording_name"}),
        ("直播列表", "/develop/matches", {"matches_name"}),
    ]:
        observed = set(snapshot["links"][page][path]["筛选"])
        assert observed == fields | {"page_num", "page_size"}
        cases = [c for c in main.list_cases(module=main.MODULE, category=page) if c["path"] == path]
        assert observed <= set().union(*(c["params"] for c in cases))


def test_unified_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "directory.db")
    main.init_db()
    with main.db() as conn:
        conn.executemany("INSERT INTO cases(name,module,category,method,path) VALUES(?,?,?,?,?)", [
            ("fallback", catalog.MODULE, "录像管理", "GET", "/example/{id}"),
            ("first", main.MODULE, "核心", "GET", "/example/{{key}}/"),
            ("second", main.MODULE, "核心", "GET", "/example/{{key}}"),
            ("write", catalog.MODULE, "录像管理", "POST", "/example/{id}"),
        ])
    cases = [c for c in main.list_cases() if c["path"].startswith("/example/")]
    assert {c["name"] for c in cases} == {"first", "second", "write"}
    assert any(c["name"] == "write" for c in main.list_cases(category="录像列表"))
    with main.db() as conn:
        assert conn.execute("SELECT count(*) FROM cases WHERE name='fallback'").fetchone()[0] == 1


def test_cases_put_get_first_and_mark_super_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "ordering.db")
    main.init_db()
    with main.db() as conn:
        conn.execute("INSERT INTO cases(name,module,category,method,path) VALUES(?,?,?,?,?)",
                     ("普通写入", main.MODULE, "排序", "POST", "/develop/sort/post"))
        conn.execute("INSERT INTO cases(name,module,category,method,path) VALUES(?,?,?,?,?)",
                     ("普通查询", main.MODULE, "排序", "GET", "/develop/sort/get"))
        conn.execute("INSERT INTO cases(name,module,category,method,path) VALUES(?,?,?,?,?)",
                     ("权限查询", main.MODULE, "排序", "GET", "/develop/permission-audit-logs"))
    cases = main.list_cases(category="排序")
    assert [case["method"] for case in cases] == ["GET", "GET", "POST"]
    assert next(case for case in cases if case["name"] == "权限查询")["permission_label"] == "超管权限"
