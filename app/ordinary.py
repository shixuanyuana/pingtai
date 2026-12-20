"""普通用户场景。仅返回选项及步骤摘要。"""
import calendar
from datetime import date

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field

PAGE = {"page_num": 1, "page_size": 20}
TARGETS = {
    "delete-server": ("servers", "id", "server_name"),
    "delete-shop": ("shops", "id", "name"),
    "delete-highlight": ("highlights", "highlights_id", "highlights_name"),
}
TITLES = {"create-server": "创建服务器", "delete-server": "删除服务器",
          "delete-shop": "单独删除球馆", "delete-highlight": "删除集锦", "page-query": "网页页面查询"}


class Query(BaseModel):
    environment_id: int


class Action(Query):
    allow_write: bool = False
    target_id: int | None = Field(None, gt=0)
    target_name: str = ""
    shop_id: int | None = Field(None, gt=0)
    store_id: int | None = Field(None, gt=0)
    server_name: str = ""
    server_sn: str = ""
    is_clound: int = Field(1, ge=0, le=1)
    is_overseas: bool = False
    is_test: int = Field(0, ge=0, le=1)


def server_params(cloud):
    return dict(PAGE, server_name="", server_sn="", is_clound=cloud)


def page_requests():
    today = date.today()
    last = calendar.monthrange(today.year, today.month)[1]
    yield "stores-options", {"is_private": 0}
    yield "reservations", PAGE
    yield "users/select-options", {}
    yield "reservation-orders", PAGE
    yield "matches", PAGE
    yield "shops-options", {}
    yield "servers-options", {"stream_type": "h1_server"}
    yield "stores-options", {}
    yield "recording-order", PAGE
    yield "groups/options", {}
    yield "recordings", dict(PAGE, type="video")
    yield "recordings", dict(type="plan", start_time=str(today.replace(day=1)), end_time=str(today.replace(day=last)))
    for path in ("recording-orders", "highlights", "region", "shops", "stores"):
        yield path, {} if path == "region" else PAGE
    for cloud in (1, 0):
        yield "servers", server_params(cloud)
    yield "devices/status-statistics", {}
    yield "devices", PAGE
    yield "auth/users", dict(PAGE, username="", nickname="", phone="")
    yield "roles", PAGE
    yield "pricing-rules", PAGE
    yield "groups", PAGE
    yield "tag-panels", {}
    yield "payment-vouchers", PAGE
    yield "payment-vouchers/user-options", {}


def options(data, key, name):
    if isinstance(data, dict):
        data = data.get("result")
    if not isinstance(data, list):
        raise HTTPException(502, "列表响应格式异常")
    return [{"id": int(row[key]), "name": str(row.get(name) or row[key])}
            for row in data if isinstance(row, dict) and str(row.get(key)).isdigit()]


def register(app, track, environment, login, request):
    async def execute(action, payload, listing=False):
        env = environment(payload.environment_id)
        token = (await login(payload.environment_id))["token"]
        headers = {**env.get("headers", {}), "Authorization": f"Bearer {token}"}
        base = env["base_url"].rstrip("/") + "/develop/"
        steps = []

        async def send(path, params=None, method="GET", body=None):
            result = await request(client, method, base + path, headers, params=params, body=body)
            label = method + " /develop/" + path
            if params and "is_clound" in params:
                label += " · " + ("云服务器" if params["is_clound"] else "本地服务器")
            if params and "type" in params:
                label += " · " + params["type"]
            steps.append(dict(name=label, **{k: result.get(k) for k in
                              ("status", "http_status", "business_code", "duration_ms")}))
            if result["status"] != "passed":
                return None
            return result["json"].get("data")

        def summary(message="", **extra):
            ok = all(step["status"] == "passed" for step in steps)
            return dict(status="passed" if ok else "failed", steps=steps, message=message, **extra)

        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            if action == "page-query":
                for path, params in page_requests():
                    await send(path, params)
                return summary()
            if action in TARGETS:
                path, key, name = TARGETS[action]
                params = server_params(payload.is_clound) if path == "servers" else PAGE
                data = await send(path, params)
                if steps[-1]["status"] != "passed":
                    if listing:
                        raise HTTPException(502, "查询目标失败")
                    return summary()
                rows = options(data, key, name)
                if listing:
                    return rows
                target = {"id": payload.target_id, "name": payload.target_name}
                if target not in rows:
                    raise HTTPException(409, "目标已变化，请刷新并重新选择")
                if path == "highlights":
                    await send(f"{path}/{payload.target_id}", method="DELETE")
                else:
                    await send(path, method="DELETE", body={"ids": [payload.target_id]})
                if steps[-1]["status"] != "passed":
                    return summary("删除未确认，请刷新列表核对")
                data = await send(path, params)
                if steps[-1]["status"] != "passed":
                    return summary("删除请求成功，复查失败")
                if any(row["id"] == payload.target_id for row in options(data, key, name)):
                    steps[-1]["status"] = "failed"
                    return summary("复查仍存在该记录")
                return summary("删除成功，已复查列表")

            if not payload.server_name.strip() or not payload.server_sn.strip() or not payload.shop_id or not payload.store_id:
                raise HTTPException(422, "请填写服务器名称、编号、球馆和场地")
            stores = await send("stores-options", {"shop_id": payload.shop_id})
            if steps[-1]["status"] != "passed":
                return summary()
            if not isinstance(stores, list) or not any(
                str(row.get("id")) == str(payload.store_id) and str(row.get("shop_id")) == str(payload.shop_id)
                and row.get("disabled") not in (1, "1", "true") for row in stores
            ):
                raise HTTPException(409, "场地不可用或不属于所选球馆")
            body = dict(server_name=payload.server_name.strip(), server_sn=payload.server_sn.strip(),
                        shop_id=payload.shop_id, store_id=payload.store_id, is_clound=payload.is_clound,
                        is_overseas=payload.is_overseas, is_test=payload.is_test)
            data = await send("servers", method="POST", body=body)
            server = data.get("server") if isinstance(data, dict) else None
            if not isinstance(server, dict) or not server.get("id"):
                steps[-1]["status"] = "failed"
                return summary("未取得服务器 ID，请检查列表后再操作")
            server_id = server["id"]
            data = await send("servers", server_params(payload.is_clound))
            if steps[-1]["status"] != "passed" or not any(
                str(row["id"]) == str(server_id) for row in options(data, "id", "server_name")
            ):
                steps[-1]["status"] = "failed"
                return summary(f"已创建服务器 {server_id}，列表复查未确认，请勿重复创建")
            return summary(f"已创建并复查服务器 {server_id}", server_id=server_id)

    @app.get("/api/ordinary/{action}/targets")
    async def targets(action: str, environment_id: int, is_clound: int = 1):
        if action not in TARGETS or is_clound not in (0, 1):
            raise HTTPException(400, "无效查询")
        return await execute(action, Action(environment_id=environment_id, is_clound=is_clound), True)

    @app.post("/api/scenarios/page-query/run")
    @track("page-query")
    async def query_pages(payload: Query):
        return await execute("page-query", payload)

    def add_action(action):
        @app.post(f"/api/scenarios/{action}/run", name=action)
        @track(action)
        async def run(payload: Action):
            if not payload.allow_write:
                raise HTTPException(403, "请确认当前环境和操作")
            return await execute(action, payload)

    for action in ("create-server", *TARGETS):
        add_action(action)
