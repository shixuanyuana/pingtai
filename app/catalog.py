"""Import the shared backend documentation without replacing local test cases."""
import json
import re
from pathlib import Path

MODULE = "云导播后台文档"
DOCS = json.loads(Path(__file__).with_name("apifox_catalog.json").read_text(encoding="utf-8"))
PATH_VAR = re.compile(r"\{+([\w.-]+)\}+")


def key(method, path):
    return method.upper(), PATH_VAR.sub("{}", path.rstrip("/"))


def template(doc):
    def fields(section):
        return {f["name"]: "{{" + re.sub(r"[^\w.-]", "_", f["name"]) + "}}"
                for f in doc[section] if f["required"] and f["name"].lower() != "authorization"}

    body = fields("body")
    if doc["format"] == "application/json" and not body:
        body = "{{request_body}}"
    return (doc["name"], MODULE, doc["group"], doc["method"],
            PATH_VAR.sub(lambda m: "{{" + m[1] + "}}", doc["path"]),
            json.dumps(fields("headers")), json.dumps(fields("query")),
            json.dumps(body, ensure_ascii=False) if body else "", "[]")


def index_cases(conn):
    mapping = {}
    for row in conn.execute("SELECT id,method,path,module FROM cases ORDER BY id"):
        endpoint = key(row["method"], row["path"])
        if endpoint not in mapping or (mapping[endpoint]["module"] == MODULE and row["module"] != MODULE):
            mapping[endpoint] = dict(row)
    return mapping


PAGE_GROUPS = {
    "录像管理": "录像列表", "录像标签": "录像列表", "剪辑下载": "录像列表",
    "集锦视频": "综合集锦", "后台 / 场地管理": "场地管理", "服务器管理": "服务器列表",
    "设备管理": "相机管理", "角色": "角色列表", "群组管理 / 群组": "群组列表",
    "群组管理 / 成员": "群组列表", "标签": "标签面板", "公司支付凭证": "支付凭证",
}
PAGE_ROUTES = [
    (r"recording-order(s|-refunds)(/|$)", "录像订单"),
    (r"recording-order(/|$)", "直播订单"),
    (r"reservations?(/|$)|reservation-order", "直播预约"),
    (r"matches(/|-|$)", "直播列表"),
    (r"auth/users|account/", "用户列表"),
]


def directory(conn):
    """Keep every local variant and only the canonical fallback per endpoint."""
    winners = index_cases(conn)
    for row in conn.execute("SELECT * FROM cases ORDER BY id DESC"):
        category = row["category"]
        if row["module"] == MODULE:
            if winners[key(row["method"], row["path"])]["id"] != row["id"]:
                continue
            path = row["path"].removeprefix("/develop/")
            category = next((group for pattern, group in PAGE_ROUTES if re.match(pattern, path)),
                            PAGE_GROUPS.get(category, category))
        yield row, category


def supplement(conn):
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    known = set(index_cases(conn))
    additions = []
    # Prefer a named operation over the legacy placeholder named xxx.
    for doc in sorted(DOCS, key=lambda item: item["name"] == "xxx"):
        endpoint = key(doc["method"], doc["path"])
        if endpoint not in known:
            additions.append(template(doc))
            known.add(endpoint)
    conn.executemany("""INSERT INTO cases(name,module,category,method,path,headers,params,body,assertions)
                        VALUES(?,?,?,?,?,?,?,?,?)""", additions)
    return len(additions)


def catalog(conn):
    mapping = index_cases(conn)
    return [{**doc, "case_id": match.get("id"), "local": match.get("module") != MODULE}
            for doc in DOCS
            for match in [mapping.get(key(doc["method"], doc["path"]), {})]]


BY_ENDPOINT = {key(d["method"], d["path"]): d for d in DOCS if d["name"] != "xxx"}


PRIVATE = re.compile(r"token|password|passwd|secret|authorization|cookie|api[-_]?key|h5[-_]?key|"
                     r"signature|voucher_code|auth_code|access_code|credential|private_key", re.I)


def masked(value, secrets):
    if isinstance(value, dict):
        return {k: "[REDACTED]" if PRIVATE.search(k) else masked(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [masked(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[REDACTED]")
        value = re.sub(r"(?i)Bearer\s+[^\s\"']+", "Bearer [REDACTED]", value)
        value = re.sub(r'([?&][\w.-]+)=([^&#\s]+)', lambda m:
                       m[1] + "=[REDACTED]" if PRIVATE.search(m[1]) else m[0], value)
    return value


def execution_details(url, headers, params, body, response, status, secrets, checks):
    try:
        parsed = json.loads(response)
    except ValueError:
        parsed = response
    checks.insert(0, {"type": "http_2xx", "actual": status, "passed": 200 <= status < 300})
    if isinstance(parsed, dict):
        if any(c["type"] == "json_code" for c in checks):
            for check in checks:
                if check["type"] == "json_code":
                    check["actual"] = parsed.get("code", "未返回")
        elif "code" in parsed:
            code = parsed["code"]
            checks.append({"type": "json_code", "expected": 200, "actual": code,
                           "passed": code in (200, "200")})
        if isinstance(parsed.get("success"), bool):
            checks.append({"type": "success", "actual": parsed["success"], "passed": parsed["success"]})

    def display(value):
        safe = masked(value, secrets)
        return safe if isinstance(safe, str) else json.dumps(safe, ensure_ascii=False)

    text = display(parsed)
    if len(text) > 100000:
        text = text[:100000] + "\n…（响应超过 100000 字符，已截断）"
    return {"request_url": display(url), "request_headers": display(headers),
            "request_params": display(params), "request_body": display(body),
            "response_body": text}
