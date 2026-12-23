"""Persist scenario outcomes and API diagnostics. Reporting never calls the business API."""
import json
import logging
import os
import re
import shutil
import subprocess
import time
import uuid
from functools import wraps
from typing import Literal

from fastapi import BackgroundTasks, HTTPException
from pydantic import BaseModel, Field

from app.reports import connect, export_report, public_report, report_directory

from app.ordinary import TITLES, PAGE_STOPS

SCENARIOS = {
    **TITLES,
    "panel-point": "录像添加面板并打点",
    "create-highlight": "打点创建集锦",
    "view-highlight": "查看打点集锦",
    "create-live": "创建直播", "delete-live": "删除预约与直播",
    "create-recording": "创建录像", "cancel-recording": "取消录像",
    "create-venue": "添加球馆和场地", "delete-venue": "删除场地和球馆",
    "create-device": "创建设备并关联场地", "delete-device": "删除本次设备",
}
STATES = {"ready": "passed", "deleted": "passed", "check_required": "failed",
          "passed": "passed", "failed": "failed", "needs_input": "skipped"}
ALLURE = {"passed": "passed", "failed": "failed", "skipped": "skipped", "error": "broken"}


class Selection(BaseModel):
    environment_id: int
    run_ids: list[str] = Field(min_length=1, max_length=100)


class HistoryRemoval(BaseModel):
    environment_id: int
    ids: list[str] = Field(min_length=1)


def setup(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS smoke_runs(
        id TEXT PRIMARY KEY, environment_id INTEGER NOT NULL, started REAL NOT NULL,
        outcome TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS smoke_history ON smoke_runs(environment_id, started)")


def summarize(key, result, started, error):
    title = SCENARIOS[key]
    status = STATES.get(result.get("state", result.get("status")), "error")
    steps = []
    executed = result.get("steps") or ([result] if "http_status" in result else [])
    # The device deletion response also embeds its earlier creation step.
    if key == "delete-device":
        executed = executed[-1:]
    for step in executed:
        item = {"name": step.get("name", title), "status": STATES.get(step.get("status"), "error")}
        for field in ("duration_ms", "http_status", "business_code"):
            if type(step.get(field)) is int:
                item[field] = step[field]
        if isinstance(step.get("api"), dict):
            item["api"] = {k: step["api"][k] for k in
                           ("接口", "请求时间", "请求参数", "响应摘要", "响应正文", "请求标识")
                           if isinstance(step["api"].get(k), str)}
        steps.append(item)
    reason = error
    if status == "skipped":
        reason = error or "待补充参数或授权码"
    elif status == "failed":
        failed = next((s for s in steps if s["status"] != "passed"), None)
        if key == "page-query" and result.get("stop") in PAGE_STOPS:
            reason = PAGE_STOPS[result["stop"]] + f" · 已执行 {len(steps)}/{result['planned']}"
        elif failed:
            codes = [f"{label} {failed[k]}" for k, label in (("http_status", "HTTP"), ("business_code", "业务码"))
                     if k in failed]
            reason = " · ".join([failed["name"] + "未通过", *codes])
        else:
            reason = "场景关联或结果校验未通过"
    return dict(category="场景冒烟测试", name=title, method="POST", path=f"/api/scenarios/{key}/run",
                status=status, reason=reason, started=started, duration_ms=round((time.time()-started)*1000),
                request_response={"执行时间": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started)),
                                  "步骤": steps})


def save_run(database, env_id, key, result, started, error, run_id):
    # The session ID is a continuation credential. Keep it out of reports and history.
    entry = summarize(key, result, started, error)
    entry["id"] = run_id
    with connect(database) as conn:
        setup(conn)
        conn.execute("INSERT OR REPLACE INTO smoke_runs VALUES(?,?,?,?)",
                     (entry["id"], env_id, entry["started"], json.dumps(entry, ensure_ascii=False)))
    return entry


def allure_result(run, env_name):
    start = round(run["started"] * 1000)
    stop = start + run["duration_ms"]
    steps = []
    cursor = start
    for step in run["request_response"]["步骤"]:
        end = min(stop, cursor + step.get("duration_ms", 0))
        params = [{"name": title, "value": str(step[key])} for key, title in
                  (("http_status", "HTTP"), ("business_code", "业务码"), ("duration_ms", "耗时 ms"))
                  if key in step]
        params.extend({"name": k, "value": v} for k, v in step.get("api", {}).items())
        steps.append(dict(name=step["name"], status=ALLURE[step["status"]], stage="finished",
                          start=cursor, stop=end, parameters=params))
        cursor = end
    return dict(uuid=run["id"], historyId=run["id"], fullName=run["path"], name=run["name"],
                status=ALLURE[run["status"]], statusDetails={"message": run["reason"]},
                stage="finished", start=start, stop=stop, steps=steps,
                labels=[{"name": "suite", "value": "场景冒烟测试"}, {"name": "feature", "value": run["name"]}],
                parameters=[{"name": "执行环境", "value": env_name},
                            {"name": "执行时间", "value": run["request_response"]["执行时间"]}])


def generate(database, report_id):
    directory = report_directory(database, report_id)
    status, error = "completed", ""
    try:
        with connect(database) as conn:
            data = public_report(conn.execute("SELECT * FROM test_reports WHERE id=?", (report_id,)).fetchone())
        results = directory / "allure-results"
        results.mkdir(parents=True, exist_ok=True)
        for run in data["results"]:
            (results / (run["id"] + "-result.json")).write_text(
                json.dumps(allure_result(run, data["environment_name"]), ensure_ascii=False), encoding="utf-8")
        config = directory / "allurerc.json"
        title = "场景冒烟测试报告"
        config.write_text(json.dumps({"name": title, "plugins": {"awesome": {"options": {
            "reportName": title, "reportLanguage": "zh"}}}}, ensure_ascii=False), encoding="utf-8")
        try:
            command = shutil.which("allure")
            if not command:
                raise FileNotFoundError()
            subprocess.run([command, "generate", str(results), "--config", str(config),
                            "--output", str(directory / "allure-report")],
                           cwd=directory, capture_output=True, check=True, timeout=120,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            if not any((directory / "allure-report" / file).is_file()
                       for file in ("awesome/index.html", "index.html")):
                raise RuntimeError("missing HTML")
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            error = f"Allure 网页未生成（{type(exc).__name__}），请检查 Allure CLI。ZIP 已保留原始结果。"
        (directory / "allure-generation.txt").write_text(error or "OK", encoding="utf-8")
        data.update(status=status, error=error)
        export_report(database, data)
    except Exception:
        logging.exception("Smoke report export failed")
        status, error = "error", "报告导出失败，请检查服务日志"
    with connect(database) as conn:
        conn.execute("UPDATE test_reports SET status=?, error=? WHERE id=?", (status, error, report_id))


def register(app, database_path, sessions):
    def track(key):
        def decorate(fn):
            # Keep the start handler when a continuation uses the same key.
            track.handlers.setdefault(key, fn)
            @wraps(fn)
            async def recorded(payload):
                session = sessions.get(getattr(payload, "session_id", None), {})
                env_id = getattr(payload, "environment_id", session.get("environment_id"))
                started = time.time()
                result, error = {}, ""
                try:
                    result = await fn(payload)
                    return result
                except HTTPException as exc:
                    error = f"场景请求失败 HTTP {exc.status_code}"
                    raise
                except Exception:
                    error = "场景执行异常，请检查服务日志"
                    raise
                finally:
                    # Delete/cleanup scenarios do not expose an allow_write
                    # field: reaching the endpoint already means the caller
                    # explicitly requested the cleanup. Keep their execution
                    # history instead of failing in the reporting wrapper
                    # after the business requests have completed.
                    if env_id is not None and getattr(payload, "allow_write", True):
                        try:
                            active = sessions.get(result.get("session_id"), session)
                            run_id = active.setdefault("report_run_id", uuid.uuid4().hex)
                            started = active.setdefault("report_started", started)
                            save_run(database_path(), env_id, key, result, started, error, run_id)
                        except Exception:
                            logging.exception("Could not save smoke run")
            return recorded
        return decorate

    @app.get("/api/smoke-reports")
    def history(environment_id: int):
        with connect(database_path()) as conn:
            setup(conn)
            runs = [json.loads(r[0]) for r in conn.execute(
                "SELECT outcome FROM smoke_runs WHERE environment_id=? ORDER BY started DESC LIMIT 100",
                (environment_id,))]
            reports = [dict(r) for r in conn.execute(
                """SELECT id,created_at,status,error,category FROM test_reports
                   WHERE environment_id=? AND id LIKE 'smoke-%' ORDER BY created_at DESC LIMIT 100""",
                (environment_id,))]
        for r in reports:
            r["allure_available"] = (report_directory(database_path(), r["id"]) /
                                     "allure-report" / "index.html").is_file()
        return {"runs": runs, "reports": reports}

    @app.get("/api/smoke-reports/history/{kind}")
    def removal_options(kind: Literal["runs", "reports"], environment_id: int):
        with connect(database_path()) as conn:
            setup(conn)
            if kind == "runs":
                query = """SELECT id, started, json_extract(outcome,'$.name') AS name,
                           json_extract(outcome,'$.status') AS status FROM smoke_runs
                           WHERE environment_id=? ORDER BY started DESC"""
            else:
                query = """SELECT id, created_at AS started, category AS name, status
                           FROM test_reports WHERE environment_id=? AND id LIKE 'smoke-%'
                           AND status IN ('completed','failed','error') ORDER BY created_at DESC"""
            return [dict(row) for row in conn.execute(query, (environment_id,))]

    @app.delete("/api/smoke-reports/history/{kind}")
    def remove_history(kind: Literal["runs", "reports"], payload: HistoryRemoval):
        database = database_path()
        directories = []
        with connect(database) as conn:
            setup(conn)
            query = "DELETE FROM smoke_runs WHERE environment_id=? AND id=?"
            if kind == "reports":
                query = """DELETE FROM test_reports WHERE environment_id=? AND id=?
                           AND status IN ('completed','failed','error')"""
                for report_id in payload.ids:
                    if not re.fullmatch(r"smoke-[0-9a-f]{32}", report_id):
                        raise HTTPException(400, "无效的冒烟报告编号")
                    path = report_directory(database, report_id)
                    if path.resolve() != path:
                        raise HTTPException(409, "报告目录异常，已停止删除")
                    directories.append(path)
            changed = conn.executemany(query, [(payload.environment_id, key) for key in payload.ids])
            if changed.rowcount != len(payload.ids):
                raise HTTPException(409, "所选记录已变化或不属于当前环境，请重新选择")
        failed = 0
        for directory in directories:
            try:
                if directory.exists():
                    shutil.rmtree(directory)
            except OSError:
                logging.exception("Could not remove smoke report files")
                failed += 1
        return {"deleted": len(payload.ids), "file_errors": failed}

    @app.post("/api/smoke-reports")
    def create(payload: Selection, background: BackgroundTasks):
        database = database_path()
        with connect(database) as conn:
            setup(conn)
            env = conn.execute("SELECT name FROM environments WHERE id=?", (payload.environment_id,)).fetchone()
            marks = ",".join("?" for _ in payload.run_ids)
            runs = [json.loads(r[0]) for r in conn.execute(
                f"SELECT outcome FROM smoke_runs WHERE environment_id=? AND id IN ({marks}) ORDER BY started",
                [payload.environment_id, *payload.run_ids])]
            if not env or len(runs) != len(payload.run_ids):
                raise HTTPException(409, "执行记录不属于当前环境或选择已变化，请刷新")
            report_id = "smoke-" + uuid.uuid4().hex
            conn.execute("""INSERT INTO test_reports
                (id,created_at,status,environment_id,environment_name,category,allow_write,cases,results,duration)
                VALUES(?,?,'running',?,?,?,0,?,?,?)""",
                (report_id, time.time(), payload.environment_id, env["name"], f"冒烟测试 · {len(runs)} 次执行",
                 json.dumps(payload.run_ids), json.dumps(runs, ensure_ascii=False),
                 sum(r["duration_ms"] for r in runs) / 1000))
        background.add_task(generate, database, report_id)
        return {"id": report_id, "url": "/reports/" + report_id}

    track.handlers = {}
    track.create_report = create
    return track
