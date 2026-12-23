from pathlib import Path
import asyncio
import calendar
import logging
from contextlib import asynccontextmanager, suppress
from datetime import datetime
import hashlib, json, re, sqlite3, time, uuid
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles
from app import catalog, highlight, ordinary, smoke_http
from app.reports import register as register_reports
from app.smoke_reports import register as register_smoke_reports

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "platform.db"
@asynccontextmanager
async def lifespan(app):
    init_db()
    worker = asyncio.create_task(refresh_loop())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


app = FastAPI(title="接口自动化平台", version="0.2.0", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=ROOT / "web" / "assets"), name="assets")
TOKEN_STORE: dict[int, dict[str, str]] = {}
TOKEN_TTL_SECONDS = 12 * 60 * 60
PROD_URL = "https://z.megashot.cn"
AUTH_LOCKS = {}
REFRESH_ERRORS = {}
SCENARIO_TTL_SECONDS = 30 * 60
SCENARIO_SESSIONS: dict[str, dict[str, Any]] = {}

MODULE = "直播管理"
CATEGORIES = {"reservation": "直播预约", "match": "直播列表", "order": "直播订单", "video_order": "录像订单",
              "shop": "球馆管理", "store": "场地管理", "device": "相机管理", "highlight": "录像集锦"}

register_reports(app, lambda: DB_PATH)
track_smoke = register_smoke_reports(app, lambda: DB_PATH, SCENARIO_SESSIONS)


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS environments (
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, base_url TEXT NOT NULL,
          headers TEXT NOT NULL DEFAULT '{}', variables TEXT NOT NULL DEFAULT '{}', kind TEXT NOT NULL DEFAULT 'test');
        CREATE TABLE IF NOT EXISTS cases (
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
          module TEXT NOT NULL DEFAULT '直播管理', category TEXT NOT NULL DEFAULT '直播预约',
          method TEXT NOT NULL, path TEXT NOT NULL, headers TEXT NOT NULL DEFAULT '{}',
          params TEXT NOT NULL DEFAULT '{}', body TEXT NOT NULL DEFAULT '', assertions TEXT NOT NULL DEFAULT '[]');
        CREATE TABLE IF NOT EXISTS runs (
          id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER NOT NULL, status TEXT NOT NULL,
          duration_ms INTEGER NOT NULL, response_status INTEGER, response_body TEXT, error TEXT,
          request_url TEXT NOT NULL DEFAULT '', request_headers TEXT NOT NULL DEFAULT '{}',
          request_params TEXT NOT NULL DEFAULT '{}', request_body TEXT NOT NULL DEFAULT '',
          assertion_results TEXT NOT NULL DEFAULT '[]',
          created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS auth_profiles (
          environment_id INTEGER PRIMARY KEY, username TEXT NOT NULL, password_hash TEXT NOT NULL,
          token TEXT NOT NULL DEFAULT '', token_expires_at INTEGER NOT NULL DEFAULT 0,
          updated_at DATETIME DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS paused_logins (
          environment_id INTEGER PRIMARY KEY, username TEXT NOT NULL, password_hash TEXT NOT NULL);
        """)
        if "uid" not in {row[1] for row in conn.execute("PRAGMA table_info(auth_profiles)")}:
            conn.execute("ALTER TABLE auth_profiles ADD COLUMN uid INTEGER")
        env_cols = {row[1] for row in conn.execute("PRAGMA table_info(environments)")}
        if "variables" not in env_cols:
            conn.execute("ALTER TABLE environments ADD COLUMN variables TEXT NOT NULL DEFAULT '{}'")
        if "kind" not in env_cols:
            conn.execute("ALTER TABLE environments ADD COLUMN kind TEXT NOT NULL DEFAULT 'test'")
            conn.execute("UPDATE environments SET kind='prod' WHERE base_url IN ('https://z.vdirector.cn','https://z.megashot.cn')")
        case_cols = {row[1] for row in conn.execute("PRAGMA table_info(cases)")}
        if "module" not in case_cols:
            conn.execute("ALTER TABLE cases ADD COLUMN module TEXT NOT NULL DEFAULT '直播管理'")
        if "category" not in case_cols:
            conn.execute("ALTER TABLE cases ADD COLUMN category TEXT NOT NULL DEFAULT '直播预约'")
            conn.execute("UPDATE cases SET category='直播列表' WHERE name LIKE '直播列表-%'")
            conn.execute("UPDATE cases SET category='直播订单' WHERE name LIKE '直播订单-%'")
        run_cols = {row[1] for row in conn.execute("PRAGMA table_info(runs)")}
        if "environment_id" not in run_cols:
            # Older executions have no reliable environment attribution.
            conn.execute("ALTER TABLE runs ADD COLUMN environment_id INTEGER")
        conn.execute("CREATE INDEX IF NOT EXISTS runs_by_env ON runs(environment_id, id)")
        if "request_url" not in run_cols:
            conn.execute("ALTER TABLE runs ADD COLUMN request_url TEXT NOT NULL DEFAULT ''")
        if "request_headers" not in run_cols:
            conn.execute("ALTER TABLE runs ADD COLUMN request_headers TEXT NOT NULL DEFAULT '{}'")
        if "request_params" not in run_cols:
            conn.execute("ALTER TABLE runs ADD COLUMN request_params TEXT NOT NULL DEFAULT '{}'")
        if "request_body" not in run_cols:
            conn.execute("ALTER TABLE runs ADD COLUMN request_body TEXT NOT NULL DEFAULT ''")
        if "assertion_results" not in run_cols:
            conn.execute("ALTER TABLE runs ADD COLUMN assertion_results TEXT NOT NULL DEFAULT '[]'")
        init_environments(conn)
        recording_target_table(conn)
    for group in GROUPS:
        sync_templates(group, overwrite=False)
    with db() as conn:
        catalog.supplement(conn)
        migrate_business_assertions(conn)


def business_assertions(items):
    """Require a business code, retaining explicit negative tests and content checks."""
    checks = [dict(item) for item in items if item.get("type", "status") not in ("status", "http_2xx")]
    if not any(item.get("type") == "json_code" for item in checks):
        checks.insert(0, {"type": "json_code", "expected": 200})
    return checks


def migrate_business_assertions(conn):
    changed = 0
    for row in conn.execute("SELECT id,assertions FROM cases").fetchall():
        old = json.loads(row["assertions"])
        checks = business_assertions(old)
        if old != checks:
            conn.execute("UPDATE cases SET assertions=? WHERE id=?",
                         (json.dumps(checks, ensure_ascii=False), row["id"]))
            changed += 1
    return changed


def init_environments(conn: sqlite3.Connection) -> None:
    # /login is the web page. API paths start at /develop on the same origin.
    defaults = (
        ("prod", "正式环境", "https://z.megashot.cn", "真实环境", "https://z.vdirector.cn"),
        ("test", "测试环境", "https://z.megashot.cn:9022", "测试环境（待配置）", ""),
    )
    for kind, name, url, old_name, old_url in defaults:
        conn.execute(
            "UPDATE environments SET name=?, base_url=? WHERE kind=? AND name=? AND base_url=? "
            "AND NOT EXISTS (SELECT 1 FROM auth_profiles WHERE environment_id=environments.id)",
            (name, url, kind, old_name, old_url),
        )
        if not conn.execute("SELECT 1 FROM environments WHERE kind=?", (kind,)).fetchone():
            conn.execute(
                "INSERT INTO environments(name,base_url,headers,variables,kind) VALUES(?,?,'{}','{}',?)",
                (name, url, kind),
            )


class EnvironmentIn(BaseModel):
    name: str
    base_url: str
    kind: str = "test"
    headers: dict[str, Any] = Field(default_factory=dict)
    variables: dict[str, Any] = Field(default_factory=dict)


class TokenLoginIn(BaseModel):
    environment_id: int
    username: str
    password: str
    temporary: bool = False


class CaseIn(BaseModel):
    name: str
    module: str = MODULE
    category: str = CATEGORIES["reservation"]
    method: str = "GET"
    path: str
    headers: dict[str, Any] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    body: str = ""
    assertions: list[dict[str, Any]] = Field(default_factory=list)


class VenueScenarioIn(BaseModel):
    environment_id: int
    allow_write: bool = False
    name: str = Field(min_length=1, max_length=255)
    stores_name: str = Field(min_length=1, max_length=255)
    status: int = 1
    stores_status: int = 1
    stores_type: str = Field(default="11", min_length=1)
    field_type: str = "1"
    city_id: list[int] = Field(default_factory=list)
    address: str = ""
    phone: str = ""


@app.post("/api/scenarios/create-venue/run")
@track_smoke("create-venue")
async def create_venue_scenario(payload: VenueScenarioIn):
    if not payload.allow_write:
        raise HTTPException(403, "请确认在当前环境添加球馆和场地")
    if not payload.name.strip() or not payload.stores_name.strip() or not payload.stores_type.strip():
        raise HTTPException(422, "球馆名称、场地名称和场地类型不能为空")
    with db() as conn:
        row = conn.execute("SELECT * FROM environments WHERE id=?", (payload.environment_id,)).fetchone()
    if not row:
        raise HTTPException(404, "环境不存在")
    env = decode(row)
    if not env["base_url"].startswith(("https://", "http://")):
        raise HTTPException(422, "请配置当前环境地址")
    token = (await ensure_token(payload.environment_id))["token"]
    headers = {**env.get("headers", {}), "Authorization": f"Bearer {token}"}
    base = env["base_url"].rstrip("/")
    steps = []
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        shop = await scenario_request(client, "POST", base + "/develop/shops", headers, body={
            "name": payload.name.strip(), "status": str(payload.status), "city_id": payload.city_id,
            "address": payload.address, "phone": payload.phone, "banner_url": "",
            "video_info": {"src": "", "poster": ""}, "groups_ids": [],
        })
        data = shop.pop("json", None)
        shop_id = positive_id(read_json_path(data, "data.id"))
        ok = shop["status"] == "passed" and isinstance(data, dict) and data.get("code") == 200 and shop_id is not None
        shop.update(name="添加球馆", status="passed" if ok else "failed")
        steps.append(shop)
        if not ok:
            return {"status": "failed", "steps": steps, "message": "球馆创建失败或未返回有效ID，场地步骤未执行"}
        target_version = uuid.uuid4().hex
        with db() as conn:
            venue_target_table(conn)
            conn.execute("INSERT OR REPLACE INTO venue_targets VALUES(?,?,?,?,?,?,?,?)", (
                payload.environment_id, target_version, env["base_url"], shop_id, None,
                payload.name, payload.stores_name, "incomplete"))
        store = await scenario_request(client, "POST", base + "/develop/stores", headers, body={
            "shop_id": shop_id, "stores_name": payload.stores_name.strip(), "stores_type": payload.stores_type,
            "field_type": payload.field_type, "stores_status": str(payload.stores_status),
            "mini_scan_visible": "no", "public_live": "no", "public_recording": "no", "time_slots": [],
            "scan_service_prices": {"recordings": {"uhd": 0, "data_analysis_enable": 0},
                "reservation_orders": {"auto_device_config": 0, "auto_server_config": 0,
                    "is_resolution": 0, "is_multiple": 0, "is_data_analysis": 0, "obs_record_enable": 0}},
            "live_config": {"stream_type": "h1_server", "streaming_protocol": "rtmp", "stream_tem": "aliyun", "al_delay_time": 0},
        })
        data = store.pop("json", None)
        store_id = positive_id(read_json_path(data, "data.id"))
        ok = (store["status"] == "passed" and isinstance(data, dict) and data.get("code") == 200
              and store_id is not None and positive_id(read_json_path(data, "data.shop_id")) == shop_id)
        store.update(name="添加子场地", status="passed" if ok else "failed", association=f"shop_id ← 球馆响应.data.id = {shop_id}")
        steps.append(store)
        with db() as conn:
            conn.execute("UPDATE venue_targets SET store_id=?,status=? WHERE environment_id=? AND version=?",
                         (store_id, "ready" if ok else "incomplete", payload.environment_id, target_version))
    return {"status": "passed" if ok else "failed", "shop_id": shop_id, "store_id": store_id, "steps": steps,
            "target_version": target_version if ok else None,
            "message": "球馆和子场地创建完成" if ok else f"球馆 {shop_id} 已创建，场地未确认成功；请核查响应，避免重复创建球馆"}


def venue_target_table(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS venue_targets (
        environment_id INTEGER PRIMARY KEY, version TEXT NOT NULL, base_url TEXT NOT NULL,
        shop_id INTEGER, store_id INTEGER, shop_name TEXT NOT NULL, store_name TEXT NOT NULL, status TEXT NOT NULL)""")


@app.get("/api/scenarios/delete-venue")
def get_venue_target(environment_id: int):
    with db() as conn:
        venue_target_table(conn)
        row = conn.execute("SELECT * FROM venue_targets WHERE environment_id=?", (environment_id,)).fetchone()
    return dict(row) if row else {"status": "empty"}


class DeleteVenueIn(BaseModel):
    environment_id: int
    version: str


@app.post("/api/scenarios/delete-venue/run")
@track_smoke("delete-venue")
async def delete_venue_scenario(payload: DeleteVenueIn):
    with db() as conn:
        venue_target_table(conn)
        row = conn.execute("SELECT * FROM venue_targets WHERE environment_id=?", (payload.environment_id,)).fetchone()
        env_row = conn.execute("SELECT * FROM environments WHERE id=?", (payload.environment_id,)).fetchone()
    if not row or not env_row:
        raise HTTPException(409, "请先运行添加球馆和场地场景")
    target, env = dict(row), decode(env_row)
    if (target["version"] != payload.version or target["status"] != "ready"
            or not target["store_id"] or not target["shop_id"] or target["base_url"] != env["base_url"]):
        raise HTTPException(409, "关联数据不完整、已执行或环境发生变化，请重新查看场景")
    token = (await ensure_token(payload.environment_id))["token"]
    with db() as conn:
        changed = conn.execute("UPDATE venue_targets SET status='running' WHERE environment_id=? AND version=? AND status='ready'",
                               (payload.environment_id, payload.version)).rowcount
    if not changed:
        raise HTTPException(409, "该场景正在执行或关联数据已变化")
    steps = []
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        for name, path, target_id in [("删除场地", "/develop/stores", target["store_id"]),
                                      ("删除球馆", "/develop/shops", target["shop_id"])]:
            result = await scenario_request(client, "DELETE", env["base_url"].rstrip("/") + path,
                {**env.get("headers", {}), "Authorization": f"Bearer {token}"}, body={"ids": [target_id]})
            content = result.pop("json", None)
            ok = result["status"] == "passed" and isinstance(content, dict) and content.get("code") == 200
            result.update(name=name, path=path, ids=[target_id], status="passed" if ok else "failed")
            steps.append(result)
            if not ok:
                break
    passed = len(steps) == 2 and all(s["status"] == "passed" for s in steps)
    with db() as conn:
        conn.execute("UPDATE venue_targets SET status=? WHERE environment_id=? AND version=?",
                     ("deleted" if passed else "check_required", payload.environment_id, payload.version))
    return {"status": "passed" if passed else "failed", "steps": steps}


class ScenarioRunIn(BaseModel):
    environment_id: int
    variables: dict[str, Any] = Field(default_factory=dict)
    allow_write: bool = False


class ScenarioContinueIn(BaseModel):
    session_id: str
    variables: dict[str, Any] = Field(default_factory=dict)
    allow_write: bool = False


def decode(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    for key in ("headers", "params", "assertions", "variables"):
        if key in item:
            item[key] = json.loads(item[key])
    return item


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/api/environments")
def list_environments() -> list[dict[str, Any]]:
    with db() as conn:
        return [decode(r) for r in conn.execute("SELECT * FROM environments ORDER BY id DESC")]


def get_environment(environment_id: int):
    with db() as conn:
        row = conn.execute("SELECT * FROM environments WHERE id=?", (environment_id,)).fetchone()
    if not row:
        raise HTTPException(404, "环境不存在")
    return decode(row)


@app.post("/api/environments")
def create_environment(payload: EnvironmentIn) -> dict[str, Any]:
    if payload.kind not in ("test", "prod"):
        raise HTTPException(422, "环境类型只能是 test 或 prod")
    with db() as conn:
        cur = conn.execute("INSERT INTO environments(name,base_url,headers,variables,kind) VALUES(?,?,?,?,?)", (
            payload.name, payload.base_url.rstrip("/"), json.dumps(payload.headers, ensure_ascii=False),
            json.dumps(payload.variables, ensure_ascii=False), payload.kind))
        return decode(conn.execute("SELECT * FROM environments WHERE id=?", (cur.lastrowid,)).fetchone())


@app.put("/api/environments/{environment_id}")
def update_environment(environment_id: int, payload: EnvironmentIn) -> dict[str, Any]:
    if payload.kind not in ("test", "prod"):
        raise HTTPException(422, "环境类型只能是 test 或 prod")
    with db() as conn:
        old = conn.execute("SELECT base_url,kind FROM environments WHERE id=?", (environment_id,)).fetchone()
        if not old:
            raise HTTPException(404, "环境不存在")
        if (old["base_url"], old["kind"]) != (payload.base_url.rstrip("/"), payload.kind):
            clear_credentials(conn, environment_id)
        conn.execute("UPDATE environments SET name=?,base_url=?,headers=?,variables=?,kind=? WHERE id=?", (
            payload.name, payload.base_url.rstrip("/"), json.dumps(payload.headers, ensure_ascii=False),
            json.dumps(payload.variables, ensure_ascii=False), payload.kind, environment_id))
        return decode(conn.execute("SELECT * FROM environments WHERE id=?", (environment_id,)).fetchone())


def mask_token(token: str) -> str:
    return "******" if len(token) <= 12 else f"{token[:6]}…{token[-6:]}"


def invalidate_rejected(response, url, token):
    if not token:
        return False
    if response.status_code != 401:
        try:
            body = response.json()
        except ValueError:
            return False
        if not isinstance(body, dict) or body.get("code") not in (40003, "40003"):
            return False
    with db() as conn:
        row = conn.execute("""SELECT a.environment_id, e.base_url FROM auth_profiles a
            JOIN environments e ON e.id=a.environment_id WHERE a.token=?
            AND NOT EXISTS (SELECT 1 FROM paused_logins p WHERE p.environment_id=a.environment_id)""",
            (token,)).fetchall()
        for env_id, base in row:
            if url.startswith(base.rstrip("/") + "/"):
                return bool(conn.execute("UPDATE auth_profiles SET token_expires_at=0 WHERE environment_id=? AND token=?",
                                         (env_id, token)).rowcount)
    return False


def clear_credentials(conn, environment_id):
    conn.execute("DELETE FROM paused_logins WHERE environment_id=?", (environment_id,))
    conn.execute("DELETE FROM auth_profiles WHERE environment_id=?", (environment_id,))
    REFRESH_ERRORS.pop(environment_id, None)


def profile_for(environment_id):
    with db() as conn:
        return conn.execute("""
            SELECT a.*, p.environment_id IS NOT NULL AS temporary, e.kind, e.base_url
            FROM auth_profiles a JOIN environments e ON e.id=a.environment_id
            LEFT JOIN paused_logins p USING(environment_id) WHERE a.environment_id=?
        """, (environment_id,)).fetchone()


def scheduled(row):
    return row["kind"] == "prod" and row["base_url"] == PROD_URL and not row["temporary"]


def token_status_data(row):
    if not row:
        return {"available": False, "masked_token": "", "username": "", "expires_at": 0, "auto_refresh": False}
    remaining = max(0, row["token_expires_at"] - int(time.time())) if row["token"] else 0
    return {"available": bool(remaining), "masked_token": mask_token(row["token"]) if remaining else "",
            "username": row["username"], "expires_at": row["token_expires_at"], "remaining": remaining,
            "auto_refresh": not row["temporary"], "temporary": bool(row["temporary"]),
            "scheduled": scheduled(row), "refresh_error": REFRESH_ERRORS.get(row["environment_id"], "")}


def token_result(row):
    return {**token_status_data(row), "ok": True, "token": row["token"], "uid": row["uid"]}


async def login_with_hash(environment_id, username, password_hash, *, mode="refresh", previous=None):
    env = get_environment(environment_id)
    if not env["base_url"].startswith(("http://", "https://")):
        raise HTTPException(422, "请先配置当前环境的 Base URL")
    if previous and (previous["base_url"], previous["kind"]) != (env["base_url"], env["kind"]):
        raise HTTPException(409, "环境已切换，请重新登录")
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
            response = await client.post(
                env["base_url"].rstrip("/") + "/develop/auth/login",
                json={"username": username, "password": password_hash},
            )
        response.raise_for_status()
        content = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "获取 Token 失败，请检查网络和登录服务") from exc
    data = content.get("data", content) if isinstance(content, dict) else {}
    token = data.get("token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token.strip() or content.get("code", 200) not in (200, "200"):
        raise HTTPException(401, "登录失败，请检查账号和密码")
    now = int(time.time())
    ttl = str(data.get("expires_in", ""))
    expiry = str(data.get("expires_at", ""))
    expires_at = now + (int(ttl) if ttl.isdecimal() and len(ttl) <= 9 else TOKEN_TTL_SECONDS)
    if expiry.isdecimal() and len(expiry) in (10, 13):
        expires_at = int(expiry[:10])
    if expires_at <= now:
        raise HTTPException(401, "登录返回的 Token 已过期")
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT base_url,kind FROM environments WHERE id=?", (environment_id,)).fetchone()
        if not current or tuple(current) != (env["base_url"], env["kind"]):
            raise HTTPException(409, "环境已切换，请重新登录")
        if previous:
            active = conn.execute("SELECT * FROM auth_profiles WHERE environment_id=?", (environment_id,)).fetchone()
            if not active or any(active[k] != previous[k] for k in ("username", "password_hash", "token", "updated_at")):
                raise HTTPException(409, "登录资料已变化，请重新获取")
        if mode == "temporary":
            conn.execute("""INSERT OR IGNORE INTO paused_logins
                         SELECT environment_id,username,password_hash FROM auth_profiles WHERE environment_id=?""",
                         (environment_id,))
        elif mode == "default":
            conn.execute("DELETE FROM paused_logins WHERE environment_id=?", (environment_id,))
        conn.execute(
            """INSERT INTO auth_profiles(environment_id,username,password_hash,token,token_expires_at,uid,updated_at)
               VALUES(?,?,?,?,?,?,CURRENT_TIMESTAMP)
               ON CONFLICT(environment_id) DO UPDATE SET username=excluded.username,
               password_hash=excluded.password_hash,token=excluded.token,
               token_expires_at=excluded.token_expires_at,uid=excluded.uid,updated_at=CURRENT_TIMESTAMP""",
            (environment_id, username, password_hash, token, expires_at, data.get("uid")),
        )
    REFRESH_ERRORS.pop(environment_id, None)
    return token_result(profile_for(environment_id))


@app.post("/api/auth/token")
async def acquire_token(payload: TokenLoginIn) -> dict[str, Any]:
    env_id = payload.environment_id
    async with AUTH_LOCKS.setdefault(env_id, asyncio.Lock()):
        previous = profile_for(env_id)
        if payload.temporary and not previous:
            raise HTTPException(422, "请先保存默认账号")
        return await login_with_hash(env_id, payload.username.strip(), hashlib.sha256(payload.password.encode()).hexdigest(),
                                     mode="temporary" if payload.temporary else "default", previous=previous)


@app.post("/api/auth/token/restore")
async def restore_login(environment_id: int):
    async with AUTH_LOCKS.setdefault(environment_id, asyncio.Lock()):
        with db() as conn:
            original = conn.execute("SELECT * FROM paused_logins WHERE environment_id=?", (environment_id,)).fetchone()
        previous = profile_for(environment_id)
        if not original or not previous:
            raise HTTPException(409, "没有暂停的默认账号")
        return await login_with_hash(environment_id, original["username"], original["password_hash"],
                                     mode="default", previous=previous)


async def ensure_token(environment_id: int, force: bool = False, *, background=False) -> dict[str, Any]:
    async with AUTH_LOCKS.setdefault(environment_id, asyncio.Lock()):
        row = profile_for(environment_id)
        if background and (not row or not scheduled(row)):
            return {}
        if not row:
            raise HTTPException(401, "当前环境尚未保存登录账号，请先在账号与登录页面登录")
        lead = 0 if row["temporary"] else (300 if background else 60)
        if not force and row["token"] and row["token_expires_at"] > int(time.time()) + lead:
            return token_result(row)
        if row["temporary"] and not force:
            raise HTTPException(401, "临时账号已失效，请手动刷新或恢复默认账号")
        return await login_with_hash(environment_id, row["username"], row["password_hash"], previous=row)


async def refresh_production():
    with db() as conn:
        ids = conn.execute("""SELECT e.id FROM environments e JOIN auth_profiles a ON a.environment_id=e.id
                            WHERE e.kind='prod' AND e.base_url=? AND a.username<>'' AND a.password_hash<>''""",
                           (PROD_URL,)).fetchall()
    for (env_id,) in ids:
        try:
            await ensure_token(env_id, background=True)
        except HTTPException:
            REFRESH_ERRORS[env_id] = "自动刷新失败，请检查登录资料或网络"


async def refresh_loop():
    while True:
        try:
            await refresh_production()
        except Exception:
            logging.warning("正式环境 Token 检查异常，稍后重试")
        await asyncio.sleep(60)


@app.post("/api/auth/token/ensure")
async def ensure_saved_token(environment_id: int, force: bool = False) -> dict[str, Any]:
    return await ensure_token(environment_id, force)


@app.get("/api/auth/token/status")
def token_status(environment_id: int) -> dict[str, Any]:
    return token_status_data(profile_for(environment_id))


@app.delete("/api/auth/profile")
async def delete_auth_profile(environment_id: int) -> dict[str, bool]:
    async with AUTH_LOCKS.setdefault(environment_id, asyncio.Lock()):
        with db() as conn:
            clear_credentials(conn, environment_id)
    return {"ok": True}


@app.get("/api/catalog")
def backend_catalog():
    with db() as conn:
        return catalog.catalog(conn)


@app.get("/api/cases")
def list_cases(module: str | None = None, category: str | None = None) -> list[dict[str, Any]]:
    with db() as conn:
        result = [{**decode(row), "display_category": group,
                   **permission_annotation(conn, row)}
                for row, group in catalog.directory(conn)
                if (not module or row["module"] == module) and (not category or group == category)]
        return sorted(result, key=lambda item: (item["method"] not in ("GET", "HEAD", "OPTIONS"), -item["id"]))


SUPER_ADMIN_PATHS = (
    "/develop/materials",
    "/develop/permission-audit-logs",
    "/develop/storage-configuration",
    "/develop/compute-dispatch-rules",
    "/develop/compute-machine-rooms",
)


def permission_annotation(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    """Expose a review hint when an endpoint is documented or observed as super-admin-only."""
    path = row["path"].rstrip("/")
    static_match = any(path == prefix or path.startswith(prefix + "/") for prefix in SUPER_ADMIN_PATHS)
    observed = False
    for run in conn.execute("SELECT response_body FROM runs WHERE case_id=? ORDER BY id DESC LIMIT 5", (row["id"],)):
        try:
            body = json.loads(run["response_body"] or "{}")
        except (TypeError, ValueError):
            continue
        message = " ".join(str(body.get(key, "")) for key in ("msg", "message", "error"))
        if body.get("code") == 403 and re.search(r"权限|super[_ -]?admin|超级管理员|超管", message, re.I):
            observed = True
            break
    if static_match or observed:
        return {"requires_super_admin": True, "permission_label": "超管权限",
                "permission_note": "需要 super_admin / 超级管理员账号"}
    return {"requires_super_admin": False, "permission_label": "", "permission_note": ""}


def t(name: str, method: str, path: str, params=None, body=None, contains=None) -> dict[str, Any]:
    assertions = [{"type": "json_code", "expected": 200}]
    if contains:
        assertions.append({"type": "contains", "expected": contains})
    return {"name": name, "method": method, "path": path, "params": params or {},
            "body": json.dumps(body, ensure_ascii=False) if body else "", "assertions": assertions}


def core_case(name, method, path, params=None, body=None, contains=None):
    case = t(name, method, path, params=params, body=body, contains=contains)
    return case


SHOP_BODY = {"name": "{{shop_name}}", "status": 1}
STORE_BODY = {"shop_id": "{{shop_id}}", "stores_name": "{{stores_name}}",
              "stores_type": "11", "stores_status": 1}

SHOP_TEMPLATES = [
    core_case("创建球馆", "POST", "/develop/shops", body=SHOP_BODY),
    core_case("编辑球馆", "PUT", "/develop/shops/{{shop_id}}", body=SHOP_BODY),
    core_case("删除球馆", "DELETE", "/develop/shops", body={"ids": ["{{shop_id}}"]}),
]
STORE_TEMPLATES = [
    core_case("创建场地", "POST", "/develop/stores", body=STORE_BODY),
    core_case("编辑场地", "PUT", "/develop/stores/{{store_id}}", body=STORE_BODY),
    core_case("删除场地", "DELETE", "/develop/stores", body={"ids": ["{{store_id}}"]}),
]
DEVICE_TEMPLATES = [
    core_case("新增相机", "POST", "/develop/devices", body={
        "device_sn": "{{device_sn}}", "device_name": "{{device_name}}",
        "shop_id": "{{shop_id}}", "store_id": "{{store_id}}"}),
    core_case("编辑相机", "POST", "/develop/devices/{{device_id}}", body={"device_name": "{{device_name}}"}),
    core_case("删除相机", "DELETE", "/develop/devices", body={"ids": ["{{device_id}}"]}),
]

RESERVATION_TEMPLATES = [
    t("获取场地选项", "GET", "/develop/stores-options"),
    t("预约价格预览", "GET", "/develop/reservation-orders/price-preview", {
        "start_time": "{{start_time}}", "end_time": "{{end_time}}", "auto_device_config": 1,
        "auto_server_config": 1, "is_resolution": 0, "is_multiple": 0, "is_data_analysis": 0,
        "is_director": 1, "payment_type": "voucher", "voucher_code": "{{voucher_code}}", "obs_record_enable": 0}),
    core_case("直接创建预约（无需支付）", "POST", "/develop/reservations", body={
        "store_id": "{{store_id}}", "start_time": "{{start_time}}", "end_time": "{{end_time}}",
        "is_clound": 1, "is_overseas": 0, "auto_device_config": 1, "auto_server_config": 1,
        "is_resolution": 0, "is_multiple": 0, "is_data_analysis": 0, "auto_clip_enable": 0,
        "is_director": 1, "obs_record_enable": 0}),
    core_case("创建预约订单", "POST", "/develop/reservation-orders", body={
        "store_id": "{{store_id}}", "start_time": "{{start_time}}", "end_time": "{{end_time}}",
        "payment_type": "voucher", "voucher_code": "{{voucher_code}}", "is_clound": 1,
        "auto_device_config": 1, "auto_server_config": 1, "is_resolution": 0, "is_multiple": 0}),
    core_case("查询预约列表", "GET", "/develop/reservations", {"page_num": 1, "page_size": 15}),
    core_case("删除预约", "DELETE", "/develop/reservations", body={"ids": ["{{reservation_id}}"]}),
    core_case("查询预约详情", "GET", "/develop/reservations/{{reservation_id}}"),
    t("按授权码查询预约", "GET", "/develop/reservations/info", {"auth_code": "{{auth_code}}"}),
]

MATCH_TEMPLATES = [
    core_case("直播筛选-服务器选项", "GET", "/develop/servers-options", {"stream_type": "h1_server"}),
    core_case("添加直播-可用云服务器", "GET", "/develop/servers-options",
              {"stream_type": "h1_cloud_server", "status": 1}),
    core_case("添加直播-可用设备", "GET", "/develop/devices-options", {"status": 1}),
    core_case("按名称和场地查询直播", "GET", "/develop/matches",
              {"page_num": 1, "page_size": 15, "matches_name": "{{matches_name}}", "stores_id": "{{store_id}}"}),
    core_case("查询直播列表", "GET", "/develop/matches", {"page_num": 1, "page_size": 15}),
    core_case("按直播名称查询直播", "GET", "/develop/matches",
              {"page_num": 1, "page_size": 15, "matches_name": "{{matches_name}}"}),
    core_case("按场地查询直播", "GET", "/develop/matches", {"page_num": 1, "page_size": 15, "stores_id": "{{store_id}}"}),
    core_case("查询直播详情", "GET", "/develop/matches/{{match_id}}", contains="matches_name"),
    core_case("获取场地直播选项", "GET", "/develop/matches-options", {"stores_id": "{{store_id}}"}),
    core_case("校验服务器资源", "POST", "/develop/matches/check-server", body={
        "device_id": "{{device_id}}", "server_sn": "{{server_sn}}", "start_time": "{{start_time}}", "end_time": "{{end_time}}"}),
    core_case("创建直播", "POST", "/develop/matches", body={
        "matches_name": "{{matches_name}}", "server_sn": "{{server_sn}}",
        "stream_type": "h1_cloud_server", "streaming_protocol": "rtmp", "stream_tem": "aliyun"}),
    core_case("结束球局", "POST", "/develop/matches-end/{{match_id}}"),
    core_case("按预约授权码创建非公开云直播", "POST", "/develop/matches", body={
        "matches_name": "{{matches_name}}", "matches_type": "1", "server_sn": "{{auth_code}}",
        "device_id": "{{device_id}}", "start_time": "{{start_time}}", "end_time": "{{end_time}}",
        "stream_type": "h1_cloud_server", "streaming_protocol": "rtmp", "stream_tem": "aliyun",
        "is_director": 1, "is_data_analysis": 1, "is_public": 0, "is_resolution": 0,
        "obs_record_enable": 0, "is_overseas": 0, "auto_clip_enable": 0,
        "osd_enable": False, "osd_timer_enable": False, "osd_time": "00:00",
        "alpha": .85, "jitter_buffer_sec": 0}, contains='"id"'),
]

def page_order_cases(label, path, number, title):
    pagination = {"page_num": 1, "page_size": 20}
    return [
        core_case(f"查询{label}订单列表", "GET", path, pagination),
        core_case(f"按订单号查询{label}订单", "GET", path, {**pagination, number: "{{" + number + "}}"}),
        core_case(f"按名称查询{label}订单", "GET", path, {**pagination, title: "{{" + title + "}}"}),
    ]


VIDEO_ORDER_TEMPLATES = page_order_cases("录像", "/develop/recording-orders", "order_no", "recording_name")
ORDER_TEMPLATES = page_order_cases("直播", "/develop/recording-order", "order_number", "matches_name") + [
    # Preserve the original six user-facing cases for existing workflows.
    t("查询订单列表", "GET", "/develop/recording-orders", {"page_num": 1, "page_size": 20}, contains="data"),
    t("按订单号筛选", "GET", "/develop/recording-orders", {"page_num": 1, "page_size": 20, "order_number": "{{order_number}}"}),
    t("按直播名称筛选", "GET", "/develop/recording-orders", {"page_num": 1, "page_size": 20, "matches_name": "{{matches_name}}"}),
    t("按状态筛选", "GET", "/develop/recording-orders", {"page_num": 1, "page_size": 20, "status": "{{status}}"}),
    t("查询订单详情", "GET", "/develop/recording-orders/{{order_no}}"),
    t("查询待支付订单", "GET", "/develop/recording-orders/unfinished", {"user_id": "{{user_id}}"}),
]

GROUPS = {"video_order": (CATEGORIES["video_order"], VIDEO_ORDER_TEMPLATES),
          "highlight": (CATEGORIES["highlight"], highlight.templates(core_case)),
          "shop": (CATEGORIES["shop"], SHOP_TEMPLATES),
          "store": (CATEGORIES["store"], STORE_TEMPLATES),
          "device": (CATEGORIES["device"], DEVICE_TEMPLATES),
          "reservation": (CATEGORIES["reservation"], RESERVATION_TEMPLATES),
          "match": (CATEGORIES["match"], MATCH_TEMPLATES), "order": (CATEGORIES["order"], ORDER_TEMPLATES)}


def sync_templates(group: str, overwrite: bool = True) -> list[dict[str, Any]]:
    category, templates = GROUPS[group]
    result = []
    with db() as conn:
        for item in templates:
            old = conn.execute("SELECT id,method,path,assertions FROM cases WHERE module=? AND category=? AND name=?",
                               (MODULE, category, item["name"])).fetchone()
            values = (item["method"], item["path"], "{}", json.dumps(item["params"], ensure_ascii=False),
                      item["body"], json.dumps(item["assertions"], ensure_ascii=False))
            if old and not overwrite:
                checks = business_assertions(json.loads(old["assertions"]))
                conn.execute("UPDATE cases SET assertions=? WHERE id=?",
                             (json.dumps(checks, ensure_ascii=False), old["id"]))
                continue
            if old:
                conn.execute("UPDATE cases SET method=?,path=?,headers=?,params=?,body=?,assertions=? WHERE id=?",
                             values + (old["id"],)); case_id = old["id"]
            else:
                cur = conn.execute("INSERT INTO cases(name,module,category,method,path,headers,params,body,assertions) VALUES(?,?,?,?,?,?,?,?,?)",
                                   (item["name"], MODULE, category) + values); case_id = cur.lastrowid
            result.append(decode(conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()))
    return result


@app.post("/api/templates/{group}")
def import_templates(group: str, overwrite: bool = True) -> list[dict[str, Any]]:
    if group not in GROUPS:
        raise HTTPException(404, "模板分类不存在")
    return sync_templates(group, overwrite=overwrite)


def import_reservation_templates(): return sync_templates("reservation")
def import_match_templates(): return sync_templates("match")
def import_order_templates(): return sync_templates("order")


@app.post("/api/cases")
def create_case(payload: CaseIn) -> dict[str, Any]:
    with db() as conn:
        cur = conn.execute("INSERT INTO cases(name,module,category,method,path,headers,params,body,assertions) VALUES(?,?,?,?,?,?,?,?,?)", (
            payload.name, payload.module, payload.category, payload.method.upper(), payload.path,
            json.dumps(payload.headers, ensure_ascii=False), json.dumps(payload.params, ensure_ascii=False),
            payload.body, json.dumps(business_assertions(payload.assertions), ensure_ascii=False)))
        return decode(conn.execute("SELECT * FROM cases WHERE id=?", (cur.lastrowid,)).fetchone())


@app.put("/api/cases/{case_id}")
def update_case(case_id: int, payload: CaseIn) -> dict[str, Any]:
    if not payload.name.strip() or not payload.path.strip():
        raise HTTPException(422, "用例名称和接口路径不能为空")
    with db() as conn:
        changed = conn.execute("""UPDATE cases SET name=?,module=?,category=?,method=?,path=?,headers=?,params=?,body=?,assertions=?
            WHERE id=?""", (payload.name, payload.module, payload.category, payload.method.upper(), payload.path,
                             json.dumps(payload.headers, ensure_ascii=False), json.dumps(payload.params, ensure_ascii=False),
                             payload.body, json.dumps(business_assertions(payload.assertions), ensure_ascii=False), case_id)).rowcount
        if not changed:
            raise HTTPException(404, "接口用例不存在")
        return decode(conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone())


def assertion_passed(item: dict[str, Any], status: int, body: str) -> bool:
    kind, expected = item.get("type", "json_code"), item.get("expected")
    if kind == "contains": return str(expected) in body
    if kind == "json_code":
        try:
            parsed = json.loads(body)
            return (isinstance(parsed, dict) and "code" in parsed and expected is not None
                    and type(parsed["code"]) is type(expected) and parsed["code"] == expected)
        except (ValueError, AttributeError): return False
    return False


PLACEHOLDER = re.compile(r"\{\{\s*([\w.-]+)\s*\}\}")


def resolve_text(value: str, variables: dict[str, Any]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in variables or variables[key] in (None, ""):
            raise ValueError(f"缺少环境变量：{key}")
        return str(variables[key])
    return PLACEHOLDER.sub(replace, value)


def resolve_value(value: Any, variables: dict[str, Any]) -> Any:
    if isinstance(value, str):
        exact = PLACEHOLDER.fullmatch(value)
        if exact:
            key = exact.group(1)
            if key not in variables or variables[key] in (None, ""): raise ValueError(f"缺少环境变量：{key}")
            return variables[key]
        return resolve_text(value, variables)
    if isinstance(value, list): return [resolve_value(v, variables) for v in value]
    if isinstance(value, dict): return {k: resolve_value(v, variables) for k, v in value.items()}
    return value


def redact(value: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret: value = value.replace(secret, "[REDACTED]")
    return value


def request_log_value(value: Any, secrets: list[str]) -> str:
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, indent=2)
    return redact(str(value or ""), secrets)


def request_log_headers(headers: dict[str, Any]) -> str:
    safe = dict(headers)
    for key in list(safe):
        if key.lower() in ("authorization", "cookie", "x-api-key"):
            safe[key] = "[REDACTED]"
    return json.dumps(safe, ensure_ascii=False, indent=2)


@app.post("/api/cases/{case_id}/run")
async def run_case(case_id: int, environment_id: int = 1, allow_write: bool = False,
                   authorization: str = Header(default=""), inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    with db() as conn:
        case_row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
        env_row = conn.execute("SELECT * FROM environments WHERE id=?", (environment_id,)).fetchone()
    if not case_row or not env_row: raise HTTPException(404, "用例或环境不存在")
    case, env = decode(case_row), decode(env_row)
    if case["method"] not in ("GET", "HEAD", "OPTIONS") and not allow_write:
        raise HTTPException(403, "写入类接口必须显式启用 allow_write")
    doc = catalog.BY_ENDPOINT.get(catalog.key(case["method"], case["path"])) if case["module"] == catalog.MODULE else None
    if doc and doc["format"] == "multipart/form-data" and any(f["type"] == "file" and f["required"] for f in doc["body"]):
        raise HTTPException(422, "该接口需要 multipart 文件表单，请通过文档链接在 Apifox 中调试")
    token = authorization.removeprefix("Bearer ").strip()
    managed_token = not bool(token)
    if managed_token:
        token = (await ensure_token(environment_id))["token"]
    variables = {**env.get("variables", {}), **({"token": token} if token else {})}
    if inputs is not None:
        # Report fixtures may provide generated values and ready related IDs.
        # Imported documentation cases intentionally use only the submitted
        # values; built-in cases merge them over the environment variables.
        variables = ({**inputs, "token": token} if case["module"] == catalog.MODULE
                     else {**variables, **inputs, "token": token})
    try:
        if not env["base_url"].startswith(("http://", "https://")): raise ValueError("Base URL 必须以 http:// 或 https:// 开头")
        url = env["base_url"].rstrip("/") + "/" + resolve_text(case["path"].lstrip("/"), variables)
        headers = resolve_value({**env["headers"], **case["headers"]}, variables)
        if token: headers["Authorization"] = f"Bearer {token}"
        params = resolve_value(case["params"], variables)
        if doc and inputs:
            for field in doc["query"]:
                name = field["name"]
                if not field["required"] and name not in params and inputs.get(name) not in (None, ""):
                    params[name] = inputs[name]
        body: Any = case["body"]
        if body:
            try:
                raw_body = json.loads(body)
                if (case["path"] == highlight.CLIP_PATH and isinstance(raw_body, dict)
                        and raw_body.get("highlight_id") == "{{highlight_id}}"
                        and variables.get("highlight_id") in (None, "")):
                    raw_body["highlight_id"] = None
                body = resolve_value(raw_body, variables)
            except json.JSONDecodeError: body = resolve_text(body, variables)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if doc and doc["format"] == "multipart/form-data":
        content = {"files": {k: (None, str(v)) for k, v in (body or {}).items()}}
    elif doc and doc["format"] == "application/x-www-form-urlencoded":
        content = {"data": body}
    elif isinstance(body, (dict, list)):
        content = {"json": body}
    elif doc and doc["format"] == "application/json":
        raise HTTPException(422, "请提供 JSON 对象或数组作为请求体")
    else:
        content = {"content": body or None}
    started = time.perf_counter(); status, response_body, error = 0, "", None
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            response = await client.request(case["method"], url, headers=headers, params=params, **content)
            if managed_token and invalidate_rejected(response, url, token) and case["method"] == "GET":
                token = (await ensure_token(environment_id))["token"]
                headers["Authorization"] = f"Bearer {token}"
                response = await client.request(case["method"], url, headers=headers, params=params, **content)
            status = response.status_code
            response_body = response.text
    except Exception as exc: error = str(exc)
    duration = round((time.perf_counter() - started) * 1000)
    checks = [{**item, "passed": assertion_passed(item, status, response_body)}
              for item in business_assertions(case["assertions"])]
    try:
        parsed_response = json.loads(response_body)
    except ValueError:
        parsed_response = None
    for check in checks:
        if check["type"] == "json_code":
            check["actual"] = (parsed_response.get("code", "未返回")
                               if isinstance(parsed_response, dict) else "非 JSON 对象响应")
    details = None
    secrets = [token, str(variables.get("voucher_code", "")), str(variables.get("auth_code") or "")]
    safe_body = redact(response_body, secrets)[:100000]
    if case["module"] == catalog.MODULE:
        secrets.extend(str(v) for k, v in variables.items() if catalog.PRIVATE.search(k) and v)
        details = catalog.execution_details(url, headers, params, body, response_body, status, secrets, checks)
        # Imported requests can include private account and callback fields.
        headers, params, body = {}, {}, ""
        url = case["path"]
        safe_body = "文档用例仅保留状态和断言结果"
        if error:
            error = "请求失败，请检查接口地址和网络"
    passed = not error and 200 <= status < 300 and all(item["passed"] for item in checks)
    result_status = "passed" if passed else "failed"
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO runs(environment_id,case_id,status,duration_ms,response_status,response_body,error,request_url,
               request_headers,request_params,request_body,assertion_results) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (environment_id, case_id, result_status, duration, status, safe_body, error, url,
             request_log_headers(headers), request_log_value(params, secrets),
             request_log_value(body, secrets), json.dumps(checks, ensure_ascii=False)),
        )
    return {"id": cur.lastrowid, "status": result_status, "duration_ms": duration,
            "response_status": status, "response_body": safe_body, "error": error,
            "assertion_results": checks, "url": url.split("?", 1)[0], **(details or {})}


@app.get("/api/runs")
def list_runs(environment_id: int | None = None, include_latest: bool = False) -> list[dict[str, Any]]:
    where = "WHERE runs.environment_id = ?" if environment_id is not None else ""
    params = (environment_id,) if environment_id is not None else ()
    limit = "LIMIT 100"
    if include_latest and environment_id is not None:
        where = """WHERE runs.id IN (
            SELECT id FROM (SELECT id FROM runs WHERE environment_id=? ORDER BY id DESC LIMIT 100)
            UNION SELECT MAX(id) FROM runs WHERE environment_id=? GROUP BY case_id
        )"""
        params = (environment_id, environment_id)
        limit = ""
    with db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT runs.*,cases.name AS case_name,cases.category,cases.method AS case_method,"
            "cases.path AS case_path,cases.assertions FROM runs "
            f"JOIN cases ON cases.id=runs.case_id {where} ORDER BY runs.id DESC {limit}",
            params,
        )]


@app.post("/api/suites/{group}/run")
async def run_suite(group: str, environment_id: int = 1, authorization: str = Header(default="")) -> dict[str, Any]:
    if group not in GROUPS: raise HTTPException(404, "套件分类不存在")
    category, templates = GROUPS[group]
    names = [x["name"] for x in templates if x["method"] == "GET"]
    with db() as conn:
        ids = {r["name"]: r["id"] for r in conn.execute("SELECT id,name FROM cases WHERE module=? AND category=?", (MODULE, category))}
    results = []
    for name in names:
        if name not in ids: continue
        try: results.append({"name": name, **await run_case(ids[name], environment_id, authorization=authorization)})
        except HTTPException as exc: results.append({"name": name, "status": "skipped", "error": exc.detail})
    return {"total": len(results), "passed": sum(x["status"] == "passed" for x in results), "results": results}


async def run_reservation_suite(environment_id: int = 1, authorization: str = ""):
    return await run_suite("reservation", environment_id, authorization)


CREATE_LIVE_FIELDS = [
    {"name": "store_id", "label": "场地 ID", "required": True, "default": 116, "hint": "请核对当前环境场地"},
    {"name": "start_time", "label": "预约开始时间", "required": True, "hint": "格式：YYYY-MM-DD HH:mm:ss"},
    {"name": "end_time", "label": "预约结束时间", "required": True, "hint": "必须晚于开始时间"},
    {"name": "voucher_code", "label": "凭证码", "required": True, "default": "", "hint": "留空自动查询当前账号的可用凭证"},
    {"name": "matches_name", "label": "直播名称", "required": False, "default": "荣耀直播联谊赛", "hint": "可留空，系统会自动生成"},
]

CREATE_RECORDING_FIELDS = [
    {"name": "recording_name", "label": "录像名称", "required": True, "hint": "创建录像所需名称"},
    {"name": "store_id", "label": "场地 ID", "required": True, "default": 301, "hint": "创建录像所需场地 ID"},
    {"name": "start_time", "label": "录像开始时间", "required": True, "hint": "格式：YYYY-MM-DD HH:mm:ss"},
    {"name": "end_time", "label": "录像结束时间", "required": True, "hint": "必须晚于开始时间"},
    {"name": "voucher_code", "label": "凭证码", "required": True, "default": "", "hint": "留空自动查询当前账号的可用凭证"},
]


def read_json_path(value: Any, path: str) -> Any:
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value: return None
        value = value[key]
    return value


def scenario_missing(variables: dict[str, Any], fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [field for field in fields if field["required"] and variables.get(field["name"]) in (None, "")]


def scenario_result(session: dict[str, Any], state: str, *, missing: list[dict[str, Any]] | None = None,
                    message: str = "") -> dict[str, Any]:
    public_steps = [{key: value for key, value in step.items() if key != "json"} for step in session["steps"]]
    return {"session_id": session["id"], "state": state, "message": message,
            "target_version": session.get("target_version"),
            "missing": missing or [], "steps": public_steps,
            "variables": {key: value for key, value in session["variables"].items() if key not in {"token", "voucher_code"}}}


async def scenario_request(client: httpx.AsyncClient, method: str, url: str, headers: dict[str, str],
                           *, params: dict[str, Any] | None = None, body: dict[str, Any] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        response = await client.request(method, url, headers=headers, params=params, json=body)
        raw = response.text[:100000]
        try: parsed = response.json()
        except ValueError: parsed = None
        code = parsed.get("code") if isinstance(parsed, dict) else None
        if response.status_code == 401 or code in (40003, "40003"):
            invalidate_rejected(response, url, headers.get("Authorization", "").removeprefix("Bearer "))
        passed = 200 <= response.status_code < 300 and type(code) is int and code == 200
        return {"api": smoke_http.capture(method,url,headers,params,body,parsed,response,started=started),
                "status": "passed" if passed else "failed", "http_status": response.status_code,
                "business_code": code if type(code) is int else None,
                "response": redact(raw, [headers.get("Authorization", "")]), "json": parsed,
                "duration_ms": round((time.perf_counter() - started) * 1000)}
    except httpx.HTTPError as exc:
        return {"api": smoke_http.capture(method,url,headers,params,body,error=exc,started=started),
                "status": "failed", "http_status": 0, "response": "", "json": None,
                "error": str(exc), "duration_ms": round((time.perf_counter() - started) * 1000)}


ordinary_choices, ordinary_targets = ordinary.register(app, track_smoke, get_environment, ensure_token, scenario_request, db)


async def resolve_voucher(session, business):
    values = session["variables"]
    if str(values.get("voucher_code") or "").strip():
        return None
    env = session["environment"]
    token = (await ensure_token(session["environment_id"]))["token"]
    path = "/develop/payment-voucher-options/available"
    headers = {**env.get("headers", {}), "Authorization": f"Bearer {token}", "Accept-Language": "zh_CN"}
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        result = await scenario_request(client, "GET", env["base_url"].rstrip("/") + path,
                                        headers, params={"business_type": business})
    data = read_json_path(result.get("json"), "data")
    rows = data.get("vouchers") if isinstance(data, dict) else None
    reason = "查询可用凭证失败"
    if result["status"] == "passed" and isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict) or row.get("business_type", business) != business:
                continue
            code = row.get("voucher_code")
            if (row.get("status", "enabled") == "enabled" and row.get("runtime_status", "available") == "available"
                    and isinstance(code, str) and code.strip()):
                values["voucher_code"] = code.strip()
                return None
        reason = "当前账号没有可用的直播凭证" if business == "reservation_orders" else "当前账号没有可用的录像凭证"
    session["steps"].append(dict(name=reason, status="failed", method="GET", path=path, api=result.get("api"),
                                 http_status=result.get("http_status"), business_code=result.get("business_code"),
                                 duration_ms=result.get("duration_ms", 0)))
    return scenario_result(session, "failed", message=reason)


async def execute_create_live_scenario(session: dict[str, Any]) -> dict[str, Any]:
    variables, env = session["variables"], session["environment"]
    variables["store_id"] = positive_id(variables.get("store_id"))
    failure = await resolve_voucher(session, "reservation_orders")
    if failure:
        return failure
    missing = scenario_missing(variables, CREATE_LIVE_FIELDS)
    if missing:
        return scenario_result(session, "needs_input", missing=missing, message="请先填写场景必填参数")
    token = (await ensure_token(session["environment_id"]))["token"]
    headers = {**env.get("headers", {}), "Authorization": f"Bearer {token}"}
    base = env["base_url"].rstrip("/")
    headers = {k: v for k, v in headers.items() if k.lower() not in
               ("accept", "accept-language", "origin", "referer", "content-type")}
    headers.update({"Accept": "application/json, text/plain, */*", "Accept-Language": "zh_CN", "Referer": base + "/match"})
    post_headers = {**headers, "Origin": base, "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        if session["next_step"] == 0:
            result = await scenario_request(client, "POST", base + "/develop/reservation-orders",
                                            {**post_headers, "Referer": base + "/reservation"}, body={
                "store_id": variables["store_id"], "start_time": variables["start_time"], "end_time": variables["end_time"],
                "payment_type": "voucher", "voucher_code": variables["voucher_code"], "is_clound": 1, "is_overseas": False, "auto_clip_enable": 0,
                "auto_device_config": 1, "auto_server_config": 1, "is_resolution": 0, "is_multiple": 0,
                "is_data_analysis": 0, "is_director": 1, "obs_record_enable": 0,
            })
            result.update(name="创建预约订单", method="POST", path="/develop/reservation-orders")
            session["steps"].append(result)
            if result["status"] != "passed": return scenario_result(session, "failed", message="创建预约订单失败")
            variables["auth_code"] = read_json_path(result["json"], "data.auth_code")
            variables["created_reservation_id"] = read_json_path(result["json"], "data.reservation_id")
            session["next_step"] = 1
            if not variables["auth_code"]:
                return scenario_result(session, "needs_input", missing=[{"name": "auth_code", "label": "预约授权码", "required": True,
                    "hint": "订单响应未返回授权码。完成支付后，从预约详情或授权码查询接口获取后填入。"}], message="预约订单已创建，等待授权码")
        if session["next_step"] == 1:
            result = await scenario_request(client, "GET", base + "/develop/reservations/info", headers,
                                            params={"auth_code": variables["auth_code"]})
            result.update(name="核对预约详情", method="GET", path="/develop/reservations/info")
            session["steps"].append(result)
            info = read_json_path(result["json"], "data")
            if (result["status"] != "passed" or not isinstance(info, dict)
                    or positive_id(info.get("store_id")) != variables["store_id"] or not positive_id(info.get("id"))
                    or (variables.get("created_reservation_id") and
                        str(info["id"]) != str(variables["created_reservation_id"]))
                    or not variables.get("auth_code") or info.get("auth_code") != variables["auth_code"]):
                result["status"] = "failed"
                return scenario_result(session, "failed", message="预约关联校验失败，未创建直播")
            variables["created_reservation_id"] = info["id"]
            if not variables.get("matches_name"):
                variables["matches_name"] = "自动创建直播 " + str(variables["start_time"])
            body = {"matches_name": variables["matches_name"], "server_sn": variables["auth_code"],
                    "stream_type": "h1_cloud_server", "stream_tem": "aliyun", "start_time": None,
                    "end_time": None, "streaming_protocol": "rtmp", "osd_enable": False,
                    "stream_config": {"stream_type_1": "aliyun", "stream_type_2": "aliyun"},
                    "team_a_name": "A 队", "team_b_name": "B 队", "osd_template_type": "template4",
                    "osd_timer_reverse": 0, "osd_content": None,
                    "osd_timer_enable": False, "osd_time": "00:00", "alpha": .85, "jitter_buffer_sec": 0}
            result = await scenario_request(client, "POST", base + "/develop/matches", post_headers, body=body)
            result.update(name="创建直播", method="POST", path="/develop/matches", association="server_sn ← 创建预约订单.data.auth_code")
            session["steps"].append(result)
            if result["status"] != "passed": return scenario_result(session, "failed", message="创建直播失败")
            save_live_target(session, read_json_path(result["json"], "data.id"))
            session["next_step"] = 2
        if session["next_step"] == 2:
            result = await scenario_request(client, "GET", base + "/develop/matches", headers,
                params={"page_num": 1, "page_size": 20})
            result.update(name="查询直播列表", method="GET", path="/develop/matches")
            session["steps"].append(result)
            session["next_step"] = 3
            if result["status"] != "passed": return scenario_result(session, "failed", message="查询直播列表失败")
    SCENARIO_SESSIONS.pop(session["id"], None)
    return scenario_result(session, "passed", message="创建直播场景执行完成")


def recording_headers(env, token):
    base = env["base_url"].rstrip("/")
    headers = {k: v for k, v in env.get("headers", {}).items() if k.lower() not in
               ("authorization", "accept", "accept-language", "origin", "referer", "content-type")}
    headers.update({"Authorization": f"Bearer {token}", "Accept": "application/json, text/plain, */*",
                    "Accept-Language": "zh_CN", "Referer": base + "/recording"})
    return headers, {**headers, "Origin": base, "Content-Type": "application/json"}


VIDEO_PAGE = {"page_num": 1, "page_size": 20, "type": "video"}


async def execute_create_recording_scenario(session: dict[str, Any]) -> dict[str, Any]:
    variables, env = session["variables"], session["environment"]
    base = env["base_url"].rstrip("/")
    failure = await resolve_voucher(session, "recordings")
    if failure:
        return failure
    missing = scenario_missing(variables, CREATE_RECORDING_FIELDS)
    if missing:
        return scenario_result(session, "needs_input", missing=missing, message="请先填写创建录像必填参数")
    try:
        start, end = (datetime.strptime(variables[k], "%Y-%m-%d %H:%M:%S") for k in ("start_time", "end_time"))
        if end <= start:
            raise ValueError
    except (ValueError, TypeError):
        return scenario_result(session, "failed", message="请检查录像起止时间，结束时间必须晚于开始时间")
    token = (await ensure_token(session["environment_id"]))["token"]
    headers, post_headers = recording_headers(env, token)
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        preview = {k: variables[k] for k in ("store_id", "start_time", "end_time", "voucher_code")}
        preview.update(bitrate="hd", data_analysis_enable=0, payment_type="voucher")
        for name, path, params in [
            ("按场地查询设备", "/develop/devices/by-store", {"store_id": variables["store_id"]}),
            ("预览录像价格", "/develop/recordings/price-preview", preview),
        ]:
            check = await scenario_request(client, "GET", base + path, headers, params=params)
            check.update(name=name, method="GET", path=path)
            for key in ("response", "json", "error"):
                check.pop(key, None)
            session["steps"].append(check)
            if check["status"] != "passed":
                return scenario_result(session, "failed", message=name + "失败，未创建录像")
        result = await scenario_request(client, "POST", base + "/develop/recordings", post_headers, body={
            "recording_name": variables["recording_name"], "viewable_groups": [], "sport_type": "1",
            "store_id": variables["store_id"], "bitrate": "hd", "data_analysis_enable": 0,
            "end_time": variables["end_time"], "is_test": 0, "payment_type": "voucher",
            "start_time": variables["start_time"], "voucher_code": variables["voucher_code"],
        })
        result.update(name="创建录像", method="POST", path="/develop/recordings")
        session["steps"].append(result)
        if result["status"] != "passed": return scenario_result(session, "failed", message="创建录像失败")
        recording_id = recording_identifier(read_json_path(result["json"], "data"))
        variables["recording_id"] = recording_id
        version = save_recording_target(session, recording_id)
        session["target_version"] = version
        if recording_id:
            result["association"] = f"已关联录像 ID：{recording_id}"
        last = calendar.monthrange(start.year, start.month)[1]
        plan = await scenario_request(client, "GET", base + "/develop/recordings", headers,
            params={"type": "plan", "start_time": start.date().replace(day=1).isoformat(),
                    "end_time": start.date().replace(day=last).isoformat()})
        plan.update(name="查询当月录像计划", method="GET", path="/develop/recordings")
        plan.pop("response", None)
        session["steps"].append(plan)
        result = await scenario_request(client, "GET", base + "/develop/recordings", headers, params=VIDEO_PAGE)
        result.update(name="查询录像列表", method="GET", path="/develop/recordings?page_num=1&page_size=20&type=video",
                      association="查询参数固定为 page_num=1、page_size=20、type=video")
        session["steps"].append(result)
        if result["status"] != "passed": return scenario_result(session, "failed", message="查询录像列表失败")
        if not recording_id:
            recording_id = match_recording(read_json_path(result["json"], "data"), variables)
            if recording_id:
                with db() as conn:
                    updated = conn.execute(
                        "UPDATE recording_targets SET recording_id=?, status='ready' "
                        "WHERE environment_id=? AND version=? AND status='missing_id'",
                        (recording_id, session["environment_id"], version),
                    ).rowcount
                if not updated:
                    return scenario_result(session, "failed", message="关联目标已变化，请核对最新录像")
                variables["recording_id"] = recording_id
                result["association"] = f"按名称、场地和起止时间唯一匹配录像 ID：{recording_id}"
    SCENARIO_SESSIONS.pop(session["id"], None)
    if not recording_id:
        return scenario_result(session, "failed", message="录像已创建，未能唯一关联录像 ID。请核查录像列表，勿重复创建。")
    if plan["status"] != "passed":
        return scenario_result(session, "failed", message="录像已创建，月计划查询失败，请勿重复创建")
    return scenario_result(session, "passed", message=f"创建录像成功，已关联录像 ID：{recording_id}")


@app.get("/api/parameter-options/{resource}")
async def parameter_options(resource: str, environment_id: int):
    sources = {
        "shops": ("id", "name"),
        "stores-options": ("id", "name"),
        "devices": ("id", "device_name"),
        "matches": ("id", "matches_name"),
        "reservations": ("id", "store_name"),
        "recordings": ("id", "recording_name"),
        "reservation-orders": ("order_no", "store_name"),
        "recording-orders": ("order_no", "recording_name"),
    }
    if resource not in sources:
        raise HTTPException(404, "未知选项")
    env = get_environment(environment_id)
    token = (await ensure_token(environment_id))["token"]
    headers = {**env.get("headers", {}), "Authorization": f"Bearer {token}", "Accept-Language": "zh_CN"}
    url = env["base_url"].rstrip("/") + "/develop/" + resource
    params = {"page_size": 100, "pageSize": 100}
    if resource == "recordings":
        params.update(type="video", page_num=1)
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        result = await scenario_request(client, "GET", url, headers, params=params)
    if result["status"] != "passed":
        raise HTTPException(502, "查询失败，请检查登录状态")
    data = result["json"].get("data")
    if isinstance(data, dict):
        data = data.get("result", data.get("data"))
    if not isinstance(data, list):
        raise HTTPException(502, "选项列表格式异常")
    key, name = sources[resource]
    options = []
    for row in data:
        if resource == "recordings" and isinstance(row, dict) and row.get("recording_id"):
            row = dict(row, id=row["recording_id"])
        if not isinstance(row, dict) or not row.get(key):
            continue
        parts = [row.get("shop_name"), row.get(name), row.get("start_time")]
        options.append(dict(value=str(row[key]), label=" / ".join(str(p) for p in parts if p),
                            shop=row.get("shop_id"), store=row.get("store_id") or row.get("stores_id"),
                            disabled=row.get("disabled") in (True, "true", "1", 1)))
        if resource == "recordings":
            options[-1]["completed"] = row.get("video_status") == "completed"
    return options


@app.get("/api/scenarios/recording-panels/{recording_id}")
async def recording_panels(recording_id: str, environment_id: int):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,254}", recording_id):
        raise HTTPException(422, "录像编号无效")
    env = get_environment(environment_id)
    token = (await ensure_token(environment_id))["token"]
    headers, _ = recording_headers(env, token)
    url = env["base_url"].rstrip("/") + f"/develop/recordings/{recording_id}/tag-panels"
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        result = await scenario_request(client, "GET", url, headers)
    rows = read_json_path(result.get("json"), "data")
    if result["status"] != "passed" or not isinstance(rows, list):
        raise HTTPException(502, "查询录像面板失败")
    return [dict(id=p["recording_tag_panels_id"], account_id=p.get("tag_panels_id"), name=p.get("tag_panels_name"),
                 tags=[dict(id=t["tags_id"], name=t.get("tags_text"))
                       for t in p.get("tags") or [] if t.get("tags_id")])
            for p in rows if p.get("recording_tag_panels_id")]


@app.get("/api/scenarios/store-options")
async def scenario_store_options(environment_id: int):
    env = get_environment(environment_id)
    base = env["base_url"].rstrip("/")
    token = (await ensure_token(environment_id))["token"]
    headers = {**env.get("headers", {}), "Authorization": f"Bearer {token}", "Accept-Language": "zh_CN"}
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        result = await scenario_request(client, "GET", base + "/develop/stores-options", headers)
    if result["status"] != "passed":
        raise HTTPException(502, f"查询场地失败，业务码 {result.get('business_code')}，请检查当前环境登录状态")
    rows = result["json"].get("data")
    if not isinstance(rows, list):
        raise HTTPException(502, "场地列表格式异常")
    options = []
    for row in rows:
        if not isinstance(row, dict) or not positive_id(row.get("id")) or not row.get("name"):
            continue
        options.append(dict(id=positive_id(row["id"]), name=row["name"], shop=row.get("shop_name") or "",
                            disabled=row.get("disabled") in (True, 1, "1", "true")))
    return options


@app.get("/api/scenarios/create-live")
def create_live_scenario_definition() -> dict[str, Any]:
    return {"name": "创建直播", "fields": CREATE_LIVE_FIELDS, "steps": [
        {"name": "创建预约订单", "method": "POST", "path": "/develop/reservation-orders"},
        {"name": "核对预约详情", "method": "GET", "path": "/develop/reservations/info"},
        {"name": "创建直播", "method": "POST", "path": "/develop/matches", "association": "server_sn ← 创建预约订单.data.auth_code"},
        {"name": "查询直播列表", "method": "GET", "path": "/develop/matches"},
    ]}


@app.get("/api/scenarios/create-recording")
def create_recording_scenario_definition() -> dict[str, Any]:
    return {"name": "创建录像", "fields": CREATE_RECORDING_FIELDS, "steps": [
        {"name": "按场地查询设备", "method": "GET", "path": "/develop/devices/by-store"},
        {"name": "预览录像价格", "method": "GET", "path": "/develop/recordings/price-preview"},
        {"name": "创建录像", "method": "POST", "path": "/develop/recordings"},
        {"name": "查询当月录像计划", "method": "GET", "path": "/develop/recordings?type=plan"},
        {"name": "查询录像列表", "method": "GET", "path": "/develop/recordings?page_num=1&page_size=20&type=video"},
    ]}


async def scenario_session(environment_id: int, variables: dict[str, Any], allow_write: bool,
                           fields: list[dict[str, Any]], fixed: dict[str, Any] | None = None) -> dict[str, Any]:
    if not allow_write: raise HTTPException(403, "请明确确认写入测试环境后再运行场景")
    with db() as conn:
        row = conn.execute("SELECT * FROM environments WHERE id=?", (environment_id,)).fetchone()
    if not row: raise HTTPException(404, "环境不存在")
    env = decode(row)
    if not env["base_url"].startswith(("http://", "https://")):
        raise HTTPException(422, "请先配置当前环境的 Base URL")
    defaults = {field["name"]: field["default"] for field in fields if "default" in field}
    session = {"id": uuid.uuid4().hex, "environment_id": environment_id, "environment": env,
               "variables": {**env.get("variables", {}), **defaults, **variables, **(fixed or {})}, "steps": [], "next_step": 0,
               "expires_at": int(time.time()) + SCENARIO_TTL_SECONDS}
    SCENARIO_SESSIONS[session["id"]] = session
    return session


@app.post("/api/scenarios/create-live/run")
@track_smoke("create-live")
async def run_create_live_scenario(payload: ScenarioRunIn) -> dict[str, Any]:
    session = await scenario_session(payload.environment_id, payload.variables, payload.allow_write, CREATE_LIVE_FIELDS)
    return await execute_create_live_scenario(session)


highlight.register(app, track_smoke, get_environment, lambda env_id: ensure_token(env_id), scenario_request, db)


from app.device_scenario import register as register_device_scenario
register_device_scenario(app, db, decode, TOKEN_STORE, resolve_value, resolve_text, ensure_token, get_venue_target, track_smoke)


@app.post("/api/scenarios/create-recording/run")
@track_smoke("create-recording")
async def run_create_recording_scenario(payload: ScenarioRunIn) -> dict[str, Any]:
    session = await scenario_session(payload.environment_id, payload.variables, payload.allow_write, CREATE_RECORDING_FIELDS)
    return await execute_create_recording_scenario(session)


def recording_identifier(data):
    if not isinstance(data, dict):
        return None
    value = data.get("recording_id")
    if value in (None, ""):
        value = data.get("id")
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    value = str(value)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", value) or not value.strip("0"):
        return None
    return value


def match_recording(data, variables):
    if isinstance(data, dict):
        data = next((data[k] for k in ("list", "items", "records", "recordings")
                     if isinstance(data.get(k), list)), None)
    if not isinstance(data, list):
        return None
    keys = ("recording_name", "store_id", "start_time", "end_time")
    matches = [item for item in data if isinstance(item, dict)
               and all(str(item.get(k)) == str(variables[k]) for k in keys)]
    return recording_identifier(matches[0]) if len(matches) == 1 else None


def recording_target_table(conn):
    # SQLite integer affinity can silently change opaque IDs such as 00123 or 12e3.
    columns = conn.execute("PRAGMA table_info(recording_targets)").fetchall()
    migrate = any(col["name"] == "recording_id" and col["type"].upper() == "INTEGER" for col in columns)
    if migrate:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        conn.execute("ALTER TABLE recording_targets RENAME TO recording_targets_old")
    conn.execute("""CREATE TABLE IF NOT EXISTS recording_targets (
        environment_id INTEGER PRIMARY KEY, version TEXT NOT NULL, base_url TEXT NOT NULL,
        recording_id TEXT, name TEXT NOT NULL, status TEXT NOT NULL)""")
    if migrate:
        conn.execute("""INSERT INTO recording_targets
            SELECT environment_id, version, base_url, CAST(recording_id AS TEXT), name, status
            FROM recording_targets_old""")
        conn.execute("DROP TABLE recording_targets_old")


def save_recording_target(session, recording_id):
    version = uuid.uuid4().hex
    with db() as conn:
        conn.execute("INSERT OR REPLACE INTO recording_targets VALUES(?,?,?,?,?,?)", (
            session["environment_id"], version, session["environment"]["base_url"],
            recording_id, str(session["variables"].get("recording_name", "")),
            "ready" if recording_id else "missing_id"))
    return version


@app.get("/api/scenarios/cancel-recording")
def get_recording_target(environment_id: int):
    with db() as conn:
        row = conn.execute("SELECT * FROM recording_targets WHERE environment_id=?", (environment_id,)).fetchone()
    return dict(row) if row else {"status": "empty"}


def live_target_table(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS live_targets (
        environment_id INTEGER PRIMARY KEY, version TEXT NOT NULL, base_url TEXT NOT NULL,
        reservation_id INTEGER, match_id INTEGER, name TEXT NOT NULL, status TEXT NOT NULL)""")


def positive_id(value):
    return int(value) if not isinstance(value, bool) and str(value).isdigit() and int(value) > 0 else None


def save_live_target(session, match_id):
    session["target_version"] = uuid.uuid4().hex
    reservation_id = positive_id(session["variables"].get("created_reservation_id"))
    match_id = positive_id(match_id)
    with db() as conn:
        live_target_table(conn)
        conn.execute("INSERT OR REPLACE INTO live_targets VALUES(?,?,?,?,?,?,?)", (
            session["environment_id"], session["target_version"], session["environment"]["base_url"],
            reservation_id, match_id, session["variables"]["matches_name"],
            "ready" if reservation_id and match_id else "missing_id"))


@app.get("/api/scenarios/delete-live")
def get_live_target(environment_id: int):
    with db() as conn:
        live_target_table(conn)
        row = conn.execute("SELECT * FROM live_targets WHERE environment_id=?", (environment_id,)).fetchone()
    return dict(row) if row else {"status": "empty"}


class CancelRecordingIn(BaseModel):
    environment_id: int
    version: str
    allow_write: bool = False


@app.post("/api/scenarios/delete-live/run")
@track_smoke("delete-live")
async def delete_live_scenario(payload: CancelRecordingIn):
    if not payload.allow_write:
        raise HTTPException(403, "请确认删除所显示的直播")
    with db() as conn:
        live_target_table(conn)
        row = conn.execute("SELECT * FROM live_targets WHERE environment_id=?", (payload.environment_id,)).fetchone()
        env_row = conn.execute("SELECT * FROM environments WHERE id=?", (payload.environment_id,)).fetchone()
    if not row or not env_row:
        raise HTTPException(409, "请先在当前环境运行创建直播场景")
    target, env = dict(row), decode(env_row)
    if target["version"] != payload.version or target["status"] != "ready":
        raise HTTPException(409, "关联直播不可执行或已变化，请重新打开场景查看")
    if target["base_url"] != env["base_url"] or not target["reservation_id"] or not target["match_id"]:
        raise HTTPException(409, "环境地址变化或缺少关联ID，请重新创建直播")
    token = (await ensure_token(payload.environment_id))["token"]
    with db() as conn:
        changed = conn.execute("UPDATE live_targets SET status='running' WHERE environment_id=? AND version=? AND status='ready'",
                               (payload.environment_id, payload.version)).rowcount
    if not changed:
        raise HTTPException(409, "该场景已执行或目标发生变化")
    base = env["base_url"].rstrip("/")
    headers = {k: v for k, v in env.get("headers", {}).items() if k.lower() not in
               ("authorization", "accept", "accept-language", "origin", "referer", "content-type")}
    headers.update({"Authorization": f"Bearer {token}", "Accept": "application/json, text/plain, */*",
                    "Accept-Language": "zh_CN"})
    mid, rid = target["match_id"], target["reservation_id"]
    steps = []
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        async def send(name, method, path, page, body=None, number=1):
            request_headers = {**headers, "Referer": base + page}
            if method != "GET":
                request_headers["Origin"] = base
            if body is not None:
                request_headers["Content-Type"] = "application/json"
            result = await scenario_request(client, method, base + path, request_headers, body=body,
                params={"page_num": number, "page_size": 20} if method == "GET" else None)
            parsed = result.pop("json", None)
            result.pop("response", None)
            result.update(name=name, method=method, path=path)
            steps.append(result)
            return read_json_path(parsed, "data") if result["status"] == "passed" else None

        async def lookup(live, label):
            expected = mid if live else rid
            seen = set()
            for number in range(1, 101):
                data = await send(label if number == 1 else f"{label} 第{number}页", "GET",
                                  "/develop/matches" if live else "/develop/reservations",
                                  "/match" if live else "/reservation", number=number)
                rows = read_json_path(data, "result")
                total = read_json_path(data, "total")
                if not isinstance(rows, list) or type(total) is not int or total < 0:
                    break
                for row in rows:
                    key = positive_id(read_json_path(row, "id"))
                    if not key or key in seen:
                        break
                    seen.add(key)
                    if key == expected:
                        if live and row.get("matches_status") == "已结束" and positive_id(row.get("live_reservation_id")) == rid:
                            return True
                        steps[-1].update(status="failed", error="直播状态或预约关联不符" if live else "预约仍在列表中")
                        return False
                else:
                    if not live and len(seen) == total:
                        return True
                    if rows and len(seen) < total:
                        continue
                break
            steps[-1].update(status="failed", error="无法完整核对列表或未找到目标直播")
            return False

        ended = await send("结束直播", "POST", f"/develop/matches-end/{mid}", "/match")
        if (positive_id(read_json_path(ended, "match_id")) != mid or read_json_path(ended, "status") != "已结束"):
            steps[-1].update(status="failed", error="未确认目标直播已结束")
        elif await lookup(True, "查询直播列表并核对预约"):
            await send("删除预约", "DELETE", "/develop/reservations", "/reservation", {"ids": [rid]})
            if steps[-1]["status"] == "passed" and await lookup(False, "查询预约列表"):
                await lookup(False, "再次确认预约已移除")
    passed = len(steps) >= 5 and all(s["status"] == "passed" for s in steps)
    with db() as conn:
        conn.execute("UPDATE live_targets SET status=? WHERE environment_id=? AND version=?",
                     ("deleted" if passed else "check_required", payload.environment_id, payload.version))
    return {"status": "passed" if passed else "failed", "steps": steps}


class RecordingCancellation(CancelRecordingIn):
    request_reason: str = "48156"


@app.post("/api/scenarios/cancel-recording/run")
@track_smoke("cancel-recording")
async def cancel_recording_scenario(payload: RecordingCancellation):
    if not payload.request_reason.strip():
        raise HTTPException(422, "请填写取消原因")
    if not payload.allow_write:
        raise HTTPException(403, "请确认取消所显示的录像")
    with db() as conn:
        row = conn.execute("SELECT * FROM recording_targets WHERE environment_id=?", (payload.environment_id,)).fetchone()
        env_row = conn.execute("SELECT * FROM environments WHERE id=?", (payload.environment_id,)).fetchone()
    if not row or not env_row:
        raise HTTPException(409, "请先在当前环境运行创建录像场景")
    target, env = dict(row), decode(env_row)
    if target["version"] != payload.version or target["status"] != "ready" or not target["recording_id"]:
        raise HTTPException(409, "关联录像已变化或不可取消，请重新打开取消录像场景")
    if target["base_url"] != env["base_url"]:
        raise HTTPException(409, "环境地址已变化，请在当前地址重新创建录像")
    token = (await ensure_token(payload.environment_id))["token"]
    with db() as conn:
        changed = conn.execute("UPDATE recording_targets SET status='running' WHERE environment_id=? AND version=? AND status='ready'",
                               (payload.environment_id, payload.version)).rowcount
    if not changed:
        raise HTTPException(409, "该录像正在取消或目标已变化")
    path = f'/develop/recordings/cancel/{target["recording_id"]}'
    headers, post_headers = recording_headers(env, token)
    base = env["base_url"].rstrip("/")
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        result = await scenario_request(client, "POST", base + path, post_headers,
                                        body={"request_reason": payload.request_reason.strip()})
    result.update(name="取消录像", method="POST", path=path)
    parsed = result.pop("json", None)
    data = read_json_path(parsed, "data")
    if (read_json_path(parsed, "code") != 200 or not isinstance(data, dict)
            or str(data.get("recording_id")) != target["recording_id"]
            or data.get("recording_status") != "cancelled"
            or data.get("video_status", "cancelled") != "cancelled"):
        result["status"] = "failed"
        result.setdefault("error", "取消响应未确认目标录像 ID 和取消状态")
    refund = read_json_path(parsed, "data.refund_apply.message")
    if isinstance(refund, str):
        result["refund_message"] = refund
    steps = [result.copy()]
    cancelled = result["status"] == "passed"
    if cancelled:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
            listing = await scenario_request(client, "GET", base + "/develop/recordings", headers, params=VIDEO_PAGE)
        listing.update(name="复查录像列表", method="GET", path="/develop/recordings")
        listing.pop("response", None)
        rows = read_json_path(listing.pop("json", None), "data.data")
        if not isinstance(rows, list) or any(
            isinstance(row, dict) and str(row.get("recording_id")) == target["recording_id"]
            and row.get("video_status") != "cancelled" for row in rows):
            listing["status"] = "failed"
        steps.append(listing)
        if listing["status"] != "passed":
            result.update(status="failed", error="取消已确认，但列表复查失败，请人工核对，勿重复取消")
    with db() as conn:
        conn.execute("UPDATE recording_targets SET status=? WHERE environment_id=? AND version=?",
                     ("cancelled" if cancelled else "check_required", payload.environment_id, payload.version))
    return {**result, "steps": steps, "recording_id": target["recording_id"]}


@app.post("/api/scenarios/create-live/continue")
@track_smoke("create-live")
async def continue_create_live_scenario(payload: ScenarioContinueIn) -> dict[str, Any]:
    if not payload.allow_write: raise HTTPException(403, "请明确确认写入测试环境后再继续场景")
    session = SCENARIO_SESSIONS.get(payload.session_id)
    if not session or session["expires_at"] < int(time.time()):
        SCENARIO_SESSIONS.pop(payload.session_id, None)
        raise HTTPException(410, "场景已过期，请重新开始")
    session["variables"].update(payload.variables)
    session["expires_at"] = int(time.time()) + SCENARIO_TTL_SECONDS
    return await execute_create_live_scenario(session)


from app import smoke_batch

run_ci_batch = smoke_batch.register(app, track_smoke, lambda: DB_PATH, get_environment,
                     lambda env_id: ensure_token(env_id), ordinary_choices, ordinary_targets,
                     SCENARIO_SESSIONS)
