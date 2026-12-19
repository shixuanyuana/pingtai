"""Static-safe test data, token and dependency helpers for pytest execution.

The helpers never invent resource IDs.  They can generate harmless in-memory
names and times, but a related ID must come from a ready local target or an
explicit environment variable.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
import re
import sqlite3
import time
import uuid
from typing import Any, Awaitable, Callable


PLACEHOLDER = re.compile(r"\{\{\s*([\w.-]+)\s*\}\}")
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
RELATION_KEYS = {
    "id", "shop_id", "store_id", "match_id", "device_id", "deviceId", "cameraId",
    "user_id", "userId", "reservation_id", "recording_id", "highlight_id", "server_sn",
    "auth_code", "voucher_code", "orderNo", "order_no", "order_number", "refundId",
    "vouchersId", "pricingRuleId", "notificationId", "transaction_id", "task_id",
    "upload", "archive", "recordingTagPanelsId", "recordingTagsId", "recording_tags_id",
    "recording_tag_panels_id", "server_id", "serverId", "server_ids", "parent_id",
    "parent_node_id", "source_vouchers_id", "source_region_id", "tag_id", "cate_id",
    "userGroupsId", "user_groups_ids", "groups_ids", "folders_id", "target_highlights_id",
    "rule_ids", "role_ids", "recording_ids", "recording_tags_ids", "items", "devices",
}
MANUAL_KEYS = {
    "request_body", "file", "cover_image", "video_url", "algo_json_path", "video_path",
    "streamURL", "filename", "file_name", "tactical_diagram", "message", "description",
    "phone", "address",
}
ENUM_DEFAULTS = {
    # Values are present in the checked-in templates. They are defaults, not a
    # claim that these are the complete backend enum domains.
    "status": 1, "stream_type": "h1_server", "payment_type": "voucher",
    "streaming_protocol": "rtmp", "stream_tem": "aliyun", "stores_type": "11",
    "field_type": "1", "is_public": 0, "is_resolution": 0, "is_multiple": 0,
    "is_director": 1, "obs_record_enable": 0, "auto_device_config": 1,
    "auto_server_config": 1,
}
TOKEN_KEYS = {"token", "X-API-Key", "X-H5-Key", "_token"}
EXCEPTION_WORDS = ("异常", "非法", "错误", "无效", "缺少", "空值", "不存在", "越界", "超长", "失败")


class MissingPrecondition(RuntimeError):
    """Raised when a test cannot safely construct its prerequisite data."""


@dataclass
class Preflight:
    missing: list[str] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)
    variables: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.missing

    @property
    def reason(self) -> str:
        if self.ok:
            return "前置数据已满足"
        return "缺少前置数据：" + "；".join(self.missing)


class PublicDataFactory:
    """Generate non-secret values in memory; it never writes to the service."""

    def __init__(self) -> None:
        now = datetime.now().replace(second=0, microsecond=0)
        suffix = uuid.uuid4().hex[:8]
        self.values = {
            "start_time": now.strftime("%Y-%m-%d %H:%M:00"),
            "end_time": (now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:00"),
            "shop_name": "自动化球馆-" + suffix,
            "stores_name": "自动化场地-" + suffix,
            "device_name": "自动化设备-" + suffix,
            "device_sn": "02AUTO" + suffix.upper(),
            "matches_name": "自动化直播-" + suffix,
            "recording_name": "自动化录像-" + suffix,
            "highlight_name": "自动化集锦-" + suffix,
        }

    def get(self, key: str) -> Any:
        return self.values.get(key)


class ResourceRegistry:
    """Read ready, environment-bound IDs from local scenario target tables."""

    def __init__(self, conn: sqlite3.Connection, environment_id: int, base_url: str) -> None:
        self.values: dict[str, Any] = {}
        self.sources: dict[str, str] = {}
        self._load_venue(conn, environment_id, base_url)
        self._load_live(conn, environment_id, base_url)
        self._load_recording(conn, environment_id, base_url)
        self._load_device(conn, environment_id, base_url)

    def _exists(self, conn: sqlite3.Connection, table: str) -> bool:
        return bool(conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone())

    def _load_venue(self, conn: sqlite3.Connection, env_id: int, base_url: str) -> None:
        if not self._exists(conn, "venue_targets"):
            return
        row = conn.execute("SELECT * FROM venue_targets WHERE environment_id=?", (env_id,)).fetchone()
        if row and row["status"] == "ready" and row["base_url"] == base_url:
            for key in ("shop_id", "store_id"):
                if row[key] not in (None, ""):
                    self.values[key] = row[key]
                    self.sources[key] = "venue_targets（ready）"

    def _load_live(self, conn: sqlite3.Connection, env_id: int, base_url: str) -> None:
        if not self._exists(conn, "live_targets"):
            return
        row = conn.execute("SELECT * FROM live_targets WHERE environment_id=?", (env_id,)).fetchone()
        if row and row["status"] == "ready" and row["base_url"] == base_url:
            for key in ("reservation_id", "match_id"):
                if row[key] not in (None, ""):
                    self.values[key] = row[key]
                    self.sources[key] = "live_targets（ready）"

    def _load_recording(self, conn: sqlite3.Connection, env_id: int, base_url: str) -> None:
        if not self._exists(conn, "recording_targets"):
            return
        row = conn.execute("SELECT * FROM recording_targets WHERE environment_id=?", (env_id,)).fetchone()
        if row and row["status"] == "ready" and row["base_url"] == base_url and row["recording_id"]:
            self.values["recording_id"] = row["recording_id"]
            self.sources["recording_id"] = "recording_targets（ready）"

    def _load_device(self, conn: sqlite3.Connection, env_id: int, base_url: str) -> None:
        if not self._exists(conn, "device_targets"):
            return
        rows = conn.execute(
            "SELECT * FROM device_targets WHERE environment_id=? ORDER BY created_at DESC", (env_id,)
        ).fetchall()
        for row in rows:
            if row["status"] != "ready" or row["base_url"] != base_url:
                continue
            try:
                report = json.loads(row["report"] or "{}")
            except (TypeError, ValueError):
                continue
            device_id = report.get("device_id")
            if device_id not in (None, ""):
                self.values["device_id"] = device_id
                self.sources["device_id"] = "device_targets（ready）"
                return


class TokenManager:
    """Use a valid stored token first, acquiring one only when explicitly allowed."""

    def __init__(self, conn: sqlite3.Connection, environment_id: int,
                 acquire: Callable[[int], Awaitable[dict[str, Any]]] | None = None) -> None:
        self.conn = conn
        self.environment_id = environment_id
        self.acquire = acquire

    def stored(self) -> str:
        row = self.conn.execute(
            "SELECT token,token_expires_at FROM auth_profiles WHERE environment_id=?",
            (self.environment_id,),
        ).fetchone()
        if row and row["token"] and row["token_expires_at"] > int(time.time()):
            return str(row["token"])
        return ""

    async def get(self) -> str:
        token = self.stored()
        if token:
            return token
        if self.acquire is None:
            raise MissingPrecondition("Token 不存在或已过期，未允许自动登录")
        result = await self.acquire(self.environment_id)
        token = str(result.get("token", "")) if isinstance(result, dict) else ""
        if not token:
            raise MissingPrecondition("自动登录未返回 Token")
        return token


class TestDataContext:
    """Fixture-facing context for variables, token and dependency preflight."""

    def __init__(self, database: str, environment_id: int,
                 acquire_token: Callable[[int], Awaitable[dict[str, Any]]] | None = None) -> None:
        self.database = database
        self.environment_id = environment_id
        self.factory = PublicDataFactory()
        with sqlite3.connect(database) as conn:
            conn.row_factory = sqlite3.Row
            env = conn.execute("SELECT * FROM environments WHERE id=?", (environment_id,)).fetchone()
            if not env:
                raise MissingPrecondition(f"环境 {environment_id} 不存在")
            self.environment = dict(env)
            self.environment["variables"] = json.loads(env["variables"] or "{}")
            self.resources = ResourceRegistry(conn, environment_id, env["base_url"])
            self.token_manager = TokenManager(conn, environment_id, acquire_token)

    def case(self, case_id: int) -> dict[str, Any]:
        with sqlite3.connect(self.database) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
        if not row:
            raise MissingPrecondition(f"用例 {case_id} 不存在")
        return dict(row)

    def preflight(self, case: dict[str, Any]) -> Preflight:
        values = dict(self.environment["variables"])
        values.update(self.resources.values)
        result = Preflight()
        text = json.dumps([case["path"], case.get("headers", "{}"), case.get("params", "{}"), case.get("body", "")], ensure_ascii=False)
        for name in dict.fromkeys(PLACEHOLDER.findall(text)):
            if name in MANUAL_KEYS:
                result.missing.append(f"{name}（必须人工确认）")
                continue
            value = values.get(name)
            source = "环境变量" if name in self.environment["variables"] else self.resources.sources.get(name, "")
            if value in (None, ""):
                value = self.factory.get(name)
                if value not in (None, ""):
                    source = "公共数据生成器（内存）"
            if value in (None, "") and name in ENUM_DEFAULTS:
                value = ENUM_DEFAULTS[name]
                source = "模板确认的枚举默认值"
            if value in (None, ""):
                result.missing.append(f"{name}（缺少环境变量或 ready 前置数据）")
            else:
                result.variables[name] = value
                result.sources[name] = source or "静态占位符，来源待确认"
        if "{{request_body}}" in case.get("body", ""):
            result.missing.append("request_body（完整 JSON 未确认）")
        return result

    async def token_header(self) -> str:
        return "Bearer " + await self.token_manager.get()


def case_markers(method: str, path: str) -> list[str]:
    """Return stable pytest marker names without executing the case."""
    method = method.upper()
    path_lower = path.lower()
    if any(word in path_lower for word in ("device/command", "devices/command", "/command", "control", "heartbeat", "maintenance", "restore")):
        return ["device_control", "high_risk"]
    if method == "DELETE" or any(word in path_lower for word in ("delete", "cancel", "refund", "revoke", "freeze", "unfreeze", "clear-rate-limit", "logout", "remove", "repair", "retry")):
        return ["delete", "high_risk"]
    if method in READ_METHODS:
        return ["readonly"]
    return ["write"]


def is_exception_case(name: str, assertions: list[dict[str, Any]] | None = None) -> bool:
    if any(word in name for word in EXCEPTION_WORDS):
        return True
    return any(item.get("expected") not in (None, 200, "200") for item in (assertions or []))
