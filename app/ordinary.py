"""普通用户场景。仅返回选项及步骤摘要。"""
import asyncio
import calendar
import hashlib
from datetime import date

from app import links

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field

PAGE = {"page_num": 1, "page_size": 20}
TARGETS = {
    "delete-group": ("groups", "groups_id", "groups_name"),
    "delete-role": ("roles", "roles_id", "slug"),
    "delete-panel": ("tag-panels", "tag_panels_id", "tag_panels_name"),
    "delete-user": ("auth/users", "id", "username"),
    "delete-server": ("servers", "id", "server_name"),
    "delete-highlight": ("highlights", "highlights_id", "highlights_name"),
}
TITLES = {"create-server": "创建服务器", "delete-server": "删除服务器",
          "delete-highlight": "删除集锦", "page-query": "网页页面查询"}


for kind, label in {"group": "群组", "role": "角色", "panel": "面板", "user": "用户"}.items():
    TITLES["create-" + kind] = "创建" + label
    TITLES["delete-" + kind] = "删除" + label


class Query(BaseModel):
    environment_id: int


class PageQuery(Query):
    page_interval_ms: int = Field(100, ge=0, le=2000)


PAGE_STOPS = {
    "limited": "服务限流（429），请稍后再试",
    "unauthorized": "登录失效，请核对当前账号",
    "unavailable": "连续 3 次网络或网关错误，请检查服务连接",
}


def page_stop(steps):
    last = steps[-1]
    for field in ("http_status", "business_code"):
        if last.get(field) == 429:
            return "limited"
        if last.get(field) in (401, 40003):
            return "unauthorized"
    if len(steps) >= 3 and all(s.get("http_status") in (0, 502, 503, 504) for s in steps[-3:]):
        return "unavailable"
    return None


class Action(Query):
    allow_write: bool = False
    target_id: int | None = Field(None, gt=0)
    target_name: str = ""
    version: str = ""
    name: str = ""
    description: str = ""
    ids: list[int] = Field(default_factory=list)
    password: str = Field("", repr=False)
    nickname: str = ""
    phone: str = ""
    notify: bool = False
    layout_type: int = Field(8, gt=0)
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


def creation(action, payload):
    name = payload.name.strip()
    if not name or any(i <= 0 for i in payload.ids):
        raise HTTPException(422, "请填写名称并核对关联编号")
    if action == "create-user":
        if not payload.password or not payload.ids:
            raise HTTPException(422, "请填写密码并选择角色")
        return "account/add", dict(username=name, password=hashlib.sha256(payload.password.encode()).hexdigest(),
                                   nickname=payload.nickname or name, phone=payload.phone, desc=payload.description,
                                   role_ids=payload.ids, sms_notification_enabled=payload.notify, recording_valid_days=0)
    if action == "create-role":
        if not payload.ids:
            raise HTTPException(422, "请至少选择一项角色权限")
        return "roles", dict(roles_name="", slug=name, description=payload.description, rule_ids=payload.ids)
    if action == "create-group":
        return "groups", dict(groups_name=name, groups_description=payload.description)
    if action == "create-panel":
        return "tag-panels", dict(tag_panels_name=name, groups_ids=payload.ids, layout_type=payload.layout_type)
    raise HTTPException(404, "未知创建场景")


def register(app, track, environment, login, request, db):
    async def execute(action, payload, listing=False):
        env = environment(payload.environment_id)
        auth = await login(payload.environment_id)
        token = auth["token"]
        owner = links.scope(payload.environment_id, env, auth)
        cloud = payload.is_clound if action.endswith("-server") else 1
        headers = {**env.get("headers", {}), "Authorization": f"Bearer {token}"}
        base = env["base_url"].rstrip("/") + "/develop/"
        steps = []

        async def send(path, params=None, method="GET", body=None):
            result = await request(client, method, base + path, headers, params=params, body=body)
            label = method + " /develop/" + path
            if params and "is_private" in params:
                label += " · 非私有场地"
            if params and "is_clound" in params:
                label += " · " + ("云服务器" if params["is_clound"] else "本地服务器")
            if params and "type" in params:
                label += " · " + params["type"]
            steps.append(dict(name=label, **{k: result.get(k) for k in
                              ("status", "http_status", "business_code", "duration_ms", "api")}))
            if action == "page-query" and isinstance(result.get("json"), dict):
                code = result["json"].get("code")
                if code in ("40003", "401", "429"):
                    steps[-1]["business_code"] = int(code)
            if result["status"] != "passed":
                if action == "create-role" and method == "POST":
                    response = result.get("json")
                    if isinstance(response, dict):
                        message = response.get("message") or response.get("msg")
                        if isinstance(message, str):
                            steps[-1]["error"] = message[:240]
                return None
            return result["json"].get("data")

        def summary(message="", **extra):
            ok = all(step["status"] == "passed" for step in steps)
            return dict(status="passed" if ok else "failed", steps=steps, message=message, **extra)

        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            if action == "page-query":
                plan = list(page_requests())
                stop = None
                for path, params in plan:
                    if steps and payload.page_interval_ms:
                        await asyncio.sleep(payload.page_interval_ms / 1000)
                    await send(path, params)
                    stop = page_stop(steps)
                    if stop:
                        break
                passed = sum(s["status"] == "passed" for s in steps)
                message = f"网页查询通过 {passed}/{len(plan)} · 失败 {len(steps)-passed} · 未执行 {len(plan)-len(steps)}"
                timed = [s for s in steps if type(s.get("duration_ms")) is int]
                if timed:
                    slow = max(timed, key=lambda s: s["duration_ms"])
                    message += f' · 最慢 {slow["name"]}（{slow["duration_ms"]} ms）'
                if stop:
                    message += " · " + PAGE_STOPS[stop]
                return dict(status="passed" if plan and passed == len(plan) and not stop else "failed",
                            steps=steps, message=message, stop=stop, planned=len(plan))

            if action in TARGETS:
                path, key, name = TARGETS[action]
                targets = links.available(db, owner, action, cloud)
                if listing:
                    return targets
                target = next((row for row in targets if row["version"] == payload.version
                               and row["id"] == payload.target_id and row["name"] == payload.target_name), None)
                if not target:
                    raise HTTPException(409, "请先创建目标，或刷新当前账号的关联记录")
                params = server_params(cloud) if path == "servers" else ({} if path == "tag-panels" else PAGE)
                page = 1
                while True:
                    data = await send(path, params)
                    if steps[-1]["status"] != "passed":
                        return summary()
                    rows = options(data, key, name)
                    if any(row["id"] == target["id"] and row["name"] == target["name"] for row in rows):
                        break
                    if not isinstance(data, dict) or page >= int(data.get("last_page") or 1):
                        raise HTTPException(409, "未找到创建时的编号及名称，已停止删除")
                    page += 1
                    params = dict(params, page_num=page)
                if not links.move(db, payload.version, "ready", "running"):
                    raise HTTPException(409, "关联记录已处理或正在执行")
                state = "check_required"
                try:
                    if path in ("highlights", "groups", "tag-panels"):
                        await send(f"{path}/{payload.target_id}", method="DELETE")
                    else:
                        await send(path, method="DELETE", body={"ids": [payload.target_id]})
                    if steps[-1]["status"] != "passed":
                        if steps[-1]["business_code"] in (400, 403, 409, 422):
                            state = "ready"
                        return summary("删除未确认，请核查")
                    data = await send(path, params)
                    if steps[-1]["status"] != "passed":
                        return summary("删除请求成功，复查失败")
                    if any(row["id"] == payload.target_id for row in options(data, key, name)):
                        steps[-1]["status"] = "failed"
                        return summary("复查仍存在该记录")
                    state = "deleted"
                    return summary("删除成功，已复查列表")
                finally:
                    links.move(db, payload.version, "running", state)

            if action != "create-server":
                kind = action.replace("create-", "delete-")
                path, key, name = TARGETS[kind]
                endpoint, body = creation(action, payload)
                data = await send(endpoint, method="POST", body=body)
                if steps[-1]["status"] != "passed":
                    return summary("创建请求失败，请检查下方步骤")
                resource_id = data.get(key) if isinstance(data, dict) else None
                if type(resource_id) is not int or resource_id <= 0:
                    steps[-1]["status"] = "failed"
                    return summary("创建未取得有效 ID，请核对列表")
                label = str(data.get(name) or payload.name.strip())
                links.remember(db, owner, kind, resource_id, label)
                listing = await send(path, {} if path == "tag-panels" else PAGE)
                if steps[-1]["status"] != "passed" or not any(
                    row["id"] == resource_id for row in options(listing, key, name)
                ):
                    steps[-1]["status"] = "failed"
                    return summary(f"已关联 ID {resource_id}，首页复查未确认，请勿重复创建")
                return summary(f"已创建并关联 {label} · ID {resource_id}", resource_id=resource_id)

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
            links.remember(db, owner, "delete-server", server_id, server.get("server_name") or body["server_name"], cloud)
            data = await send("servers", server_params(payload.is_clound))
            if steps[-1]["status"] != "passed" or not any(
                str(row["id"]) == str(server_id) for row in options(data, "id", "server_name")
            ):
                steps[-1]["status"] = "failed"
                return summary(f"已创建服务器 {server_id}，列表复查未确认，请勿重复创建")
            return summary(f"已创建并复查服务器 {server_id}", server_id=server_id)

    @app.get("/api/ordinary/{action}/choices")
    async def choices(action: str, environment_id: int):
        sources = {"create-user": ("roles/options", "roles_id", "slug"),
                   "create-panel": ("groups", "groups_id", "groups_name"),
                   "create-role": ("rule/assignable-list", "rule_id", "rule_name")}
        if action not in sources:
            raise HTTPException(404, "未知类型")
        path, key, name = sources[action]
        env = environment(environment_id)
        auth = await login(environment_id)
        params = {"page_size": 100} if path == "groups" else {}
        if action == "create-user":
            if not auth.get("uid"):
                auth = await login(environment_id, force=True)
            if not auth.get("uid"):
                raise HTTPException(409, "登录结果缺少当前用户 ID")
            params = {"user_id": auth["uid"]}
        headers = {**env.get("headers", {}), "Authorization": "Bearer " + auth["token"]}
        base = env["base_url"].rstrip("/") + "/develop/"
        admin_ids = None
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            response = await request(client, "GET", base + path, headers, params=params)
            if action == "create-role" and env.get("kind") == "test":
                roles = await request(client, "GET", base + "roles", headers, params={"page_num": 1, "page_size": 100})
                if roles["status"] == "passed":
                    admins = [row for row in roles["json"]["data"]["result"]
                              if row.get("roles_name") == "admin" and row.get("slug") == "管理员"]
                    if len(admins) == 1:
                        role_id = int(admins[0]["roles_id"])
                        detail = await request(client, "GET", base + f"roles/{role_id}", headers)
                        if detail["status"] == "passed":
                            role = detail["json"]["data"]
                            if role.get("roles_id") == role_id and isinstance(role.get("rule_ids"), list):
                                admin_ids = {int(rule) for rule in role["rule_ids"]}
        if response["status"] != "passed":
            raise HTTPException(502, "查询关联选项失败")
        data = response["json"]["data"]
        if action != "create-role":
            rows = options(data, key, name)
            if action == "create-user" and env.get("kind") == "test":
                owner = links.scope(environment_id, env, auth)
                recent = links.available(db, owner, "delete-role", 1)
                if recent:
                    for row in rows:
                        if (row["id"] == recent[0]["id"] and row["name"] == recent[0]["name"]
                                and row["name"].startswith("自动角色")):
                            row["suggested"] = True
            return rows

        def flatten(rows, prefix=""):
            for row in rows:
                title = prefix + str(row[name])
                yield dict(id=row[key], name=title, required=row.get("is_required") in (1, "1", True))
                yield from flatten(row.get("children") or [], title + " / ")
        rows = list(flatten(data))
        if env.get("kind") == "test":
            for row in rows:
                row["admin_default"] = None if admin_ids is None else int(row["id"]) in admin_ids
        return rows

    @app.get("/api/ordinary/{action}/targets")
    async def targets(action: str, environment_id: int, is_clound: int = 1):
        if action not in TARGETS or is_clound not in (0, 1):
            raise HTTPException(400, "无效查询")
        return await execute(action, Action(environment_id=environment_id, is_clound=is_clound), True)

    @app.post("/api/scenarios/page-query/run")
    @track("page-query")
    async def query_pages(payload: PageQuery):
        return await execute("page-query", payload)

    def add_action(action):
        @app.post(f"/api/scenarios/{action}/run", name=action)
        @track(action)
        async def run(payload: Action):
            if not payload.allow_write:
                raise HTTPException(403, "请确认当前环境和操作")
            return await execute(action, payload)

    for action in (*TARGETS, *(key for key in TITLES if key.startswith("create-"))):
        add_action(action)
    return choices, targets
