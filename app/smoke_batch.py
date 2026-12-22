"""Run the registered scenarios serially and export only this batch's outcomes."""
import asyncio
import logging
import secrets
import time
import uuid
from datetime import datetime, timedelta
from typing import Literal, get_type_hints

from fastapi import BackgroundTasks, HTTPException
from pydantic import Field

from app import smoke_reports as reports
from app.ordinary import PageQuery, PAGE_STOPS


class Batch(PageQuery):
    base_url: str
    confirmed_kind: Literal["test", "prod"] = "test"
    allow_write: bool = False
    live_store: int = Field(116, gt=0)
    recording_store: int = Field(301, gt=0)
    live_code: str = Field("", repr=False)
    recording_code: str = Field("", repr=False)
    recording_id: str = Field("", pattern=r"^[A-Za-z0-9_-]*$", max_length=255)
    panel: int = Field(0, ge=0)
    account_panel: int = Field(0, ge=0)
    tag: int = Field(0, ge=0)
    second: int = Field(14, ge=0)


PLAN = (
    "page-query", "create-live", "delete-live", "create-recording", "cancel-recording",
    "panel-point", "create-highlight", "view-highlight", "delete-highlight",
    "create-venue", "create-device", "delete-device", "create-server", "delete-server", "delete-venue",
    "create-group", "create-panel", "delete-panel", "delete-group",
    "create-role", "create-user", "delete-user", "delete-role",
)


class Skip(Exception):
    pass


def serial():
    return "02:" + secrets.token_bytes(5).hex(":").upper()


async def parameters(key, cfg, results, suffix, choices, targets):
    env = cfg.environment_id

    def need(step, field):
        value = results.get(step, {}).get(field)
        if not value:
            raise Skip(reports.SCENARIOS[step] + "未返回本轮有效关联信息")
        return value

    if key == "page-query":
        return {"page_interval_ms": cfg.page_interval_ms}
    if key in ("create-live", "create-recording"):
        live = key == "create-live"
        start = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=30 if live else 60)
        store_id = cfg.live_store if live else cfg.recording_store
        voucher_code = cfg.live_code if live else cfg.recording_code
        values = dict(store_id=store_id,
                      voucher_code=voucher_code,
                      start_time=str(start), end_time=str(start + timedelta(minutes=20)))
        values["matches_name" if live else "recording_name"] = "冒烟" + suffix
        return dict(variables=values)
    if key in ("delete-live", "cancel-recording", "delete-venue"):
        return dict(version=need("create-" + key.split("-")[1], "target_version"))
    if key == "panel-point":
        if not cfg.recording_id:
            raise Skip("未提供可剪辑的历史录像 ID")
        return dict(recording_id=cfg.recording_id, panel=cfg.panel, account_panel=cfg.account_panel,
                    tag=cfg.tag, second=cfg.second)
    if key == "create-highlight":
        point = need("panel-point", "linked")
        return dict(recording_id=cfg.recording_id, highlight_name="冒烟集锦" + suffix,
                    recording_tag_panels_id=point["panel"], tag_id=point["tag"], video_time=cfg.second,
                    existing_tag=point["recording_tags_id"], reuse_point=True,
                    duration_start=5, duration_end=5, extra_points=[])
    if key == "view-highlight":
        link = need("create-highlight", "linked")
        return dict(recording_id=cfg.recording_id, highlight_name="冒烟集锦" + suffix,
                    highlight_id=link.get("highlight_id"), recording_tags_id=link["recording_tags_id"])
    if key == "create-venue":
        return dict(name="冒烟球馆" + suffix, stores_name="冒烟场地" + suffix)
    if key == "create-device":
        return dict(venue_version=need("create-venue", "target_version"),
                    device_name="冒烟设备" + suffix, device_sn=serial())
    if key == "delete-device":
        return dict(run_id=need("create-device", "run_id"))
    if key == "create-server":
        return dict(shop_id=need("create-venue", "shop_id"), store_id=need("create-venue", "store_id"),
                    server_name="冒烟服务器" + suffix, server_sn=serial(), is_test=1)
    if key.startswith("delete-"):
        kind = key.split("-")[1]
        if kind == "highlight":
            rid = need("view-highlight", "highlight_id")
        else:
            rid = need("create-" + kind, "server_id" if kind == "server" else "resource_id")
        rows = [row for row in await targets(key, env)
                if row["id"] == rid and row["name"].endswith(suffix)]
        if len(rows) != 1:
            raise Skip("本轮创建的 ID、名称与账号关联记录不匹配")
        return dict(target_id=rid, version=rows[0]["version"], target_name=rows[0]["name"])
    if key == "create-role":
        rules = await choices(key, env)
        ids = [int(r["id"]) for r in rules if r.get("required") or
               r["name"] == "直播管理 / 直播预约 / 预约列表-查询"]
        if not ids:
            raise Skip("未找到可分配的基础查询权限")
        return dict(name="testrole" + suffix, ids=ids)
    if key == "create-user":
        return dict(name="test" + suffix, nickname="冒烟用户" + suffix,
                    password="Aa9!" + secrets.token_hex(9), ids=[need("create-role", "resource_id")])
    if key == "create-panel":
        return dict(name="冒烟面板" + suffix, ids=[need("create-group", "resource_id")])
    if key == "create-group":
        return dict(name="冒烟群组" + suffix)
    raise ValueError(key)


def register(app, track, database, environment, login, choices, targets, sessions):
    jobs = {}

    async def execute(cfg, job, account):
        results, ids = {}, []
        env = cfg.environment_id
        suffix = secrets.token_hex(4)
        blocked = ""

        async def check_context():
            current = environment(env)
            if (current["base_url"] != cfg.base_url or current["kind"] != cfg.confirmed_kind
                    or (await login(env))["username"] != account):
                raise Skip("环境或账号已变化，请核查已创建的资源")

        try:
            for key in PLAN:
                job["current"] = reports.SCENARIOS[key]
                started = time.time()
                error, result = "", {}
                try:
                    if blocked:
                        raise Skip(blocked)
                    await check_context()
                    args = await parameters(key, cfg, results, suffix, choices, targets)
                    if key in ("create-role", "delete-server", "delete-group", "delete-panel",
                               "delete-role", "delete-user", "delete-highlight"):
                        # These parameter lookups await remote choices or cleanup targets.
                        await check_context()
                    handler = track.handlers[key]
                    model = get_type_hints(handler)["payload"]
                    payload = model(environment_id=env, allow_write=True, **args)
                    result = await handler(payload)
                    if key == "page-query" and result.get("stop") in PAGE_STOPS:
                        blocked = "网页查询中止，未执行写入 · " + PAGE_STOPS[result["stop"]]
                    if key in ("create-live", "create-recording"):
                        # A batch never resumes a session. Discard temporary credentials.
                        sessions.pop(result.get("session_id"), None)
                        if result.get("state") == "needs_input":
                            error = ("已提交预约但缺少授权码，请人工核查订单" if result.get("steps")
                                     else "未读取到凭证码，请填写对应场地的凭证")
                    if key == "view-highlight":
                        for delay in (3, 6, 10, 15, 20):
                            if result["status"] == "passed":
                                break
                            await asyncio.sleep(delay)
                            await check_context()
                            result = await handler(payload)
                except Skip as exc:
                    result, error = {"state": "needs_input"}, str(exc)
                except HTTPException as exc:
                    error = f"请求失败 HTTP {exc.status_code}，请核对账号、参数与关联记录"
                    if key == "page-query":
                        blocked = "网页查询未完成，未执行写入 · " + error
                except Exception:
                    logging.exception("Batch step failed: %s", key)
                    error = "场景异常，请检查服务日志"
                    if key == "page-query":
                        blocked = "网页查询异常中断，未执行写入"
                run_id = uuid.uuid4().hex
                entry = reports.save_run(database(), env, key, result, started, error, run_id)
                ids.append(run_id)
                job["steps"].append({k: entry[k] for k in ("name", "status", "reason", "duration_ms")})
                if entry["status"] == "passed":
                    results[key] = result
                elif result.get("target_version"):
                    # A final GET may fail after creation. The delete endpoint
                    # still validates the exact version, IDs and readiness.
                    results[key] = {"target_version": result["target_version"]}
            job["current"] = "生成报告"
            background = BackgroundTasks()
            report = track.create_report(reports.Selection(environment_id=env, run_ids=ids), background)
            if job.get("ci_label"):
                passed = sum(s["status"] == "passed" for s in job["steps"])
                label = f'{job["ci_label"]} · 场景通过 {passed}/{len(PLAN)}'
                with reports.connect(database()) as conn:
                    conn.execute("UPDATE test_reports SET category=? WHERE id=?", (label, report["id"]))
            await background()
            with reports.connect(database()) as conn:
                row = conn.execute("SELECT status FROM test_reports WHERE id=?", (report["id"],)).fetchone()
            if not row or row["status"] != "completed":
                raise RuntimeError("Report export failed")
            job.update(status="completed", url=report["url"])
        except Exception:
            logging.exception("Batch failed")
            job.update(status="error", error="执行或导出中断，请查看冒烟记录并核查未清理的资源")
        finally:
            job["current"] = ""

    @app.post("/api/smoke-batches", status_code=202)
    async def start(cfg: Batch, background: BackgroundTasks):
        env = environment(cfg.environment_id)
        if not cfg.allow_write or cfg.confirmed_kind != env["kind"] or cfg.base_url != env["base_url"]:
            raise HTTPException(403, "请重新核对当前环境类型、地址并确认写入和清理本轮数据")
        account = (await login(cfg.environment_id))["username"]
        previous = jobs.get(cfg.environment_id)
        if previous and previous["status"] == "running":
            raise HTTPException(409, "当前环境正在执行一键冒烟测试")
        job = dict(status="running", steps=[], total=len(PLAN), current="准备执行")
        jobs[cfg.environment_id] = job
        background.add_task(execute, cfg, job, account)
        return job

    @app.get("/api/smoke-batches/{environment_id}")
    async def progress(environment_id: int):
        return jobs.get(environment_id, {"status": "idle"})

    async def run_ci(cfg, label):
        if len(set(PLAN)) != len(PLAN) or set(PLAN) != set(track.handlers):
            raise RuntimeError("冒烟场景注册与执行计划不一致，请核对新增场景")
        tasks = BackgroundTasks()
        job = await start(cfg, tasks)
        job["ci_label"] = label
        await tasks()
        if job["status"] != "completed":
            raise RuntimeError(job["error"])
        return job

    return run_ci
