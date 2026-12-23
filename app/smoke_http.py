"""Capture business request and response data for smoke reports."""

import json
import re
import time
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlsplit

# Reservation codes and payment voucher codes are business fields, not login fields.
CREDENTIAL = re.compile(
    r"(?:authorization|cookie|setcookie|password|passwd|pwd|token|apikey|"
    r"secret|sessionid|sessionkey|privatekey|accesskey|credential)$",
    re.I,
)
BEARER = re.compile(r"(?i)\bbearer\s+[^\s,;\"']+")
OMITTED = "[登录凭据未记录]"


def credential(key):
    return CREDENTIAL.search(re.sub(r"[-_\s]", "", str(key)))


def capture(
    method,
    url,
    headers,
    params=None,
    body=None,
    parsed=None,
    response=None,
    error=None,
    form=False,
    started=None,
):
    parts = urlsplit(url)
    host = parts.netloc.rsplit("@", 1)[-1]
    secrets = set()

    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if credential(key) and isinstance(item, str) and item:
                    secrets.add(item)
                    if item.lower().startswith("bearer "):
                        secrets.add(item[7:])
                elif isinstance(item, (dict, list)):
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    request = {}
    query = {
        k: v
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not credential(k)
    }
    if params:
        query.update(params)
    if query:
        request["Query"] = query
    if body is not None:
        request["Form" if form else "JSON"] = body
    collect(dict(headers))
    collect(dict(parse_qsl(parts.query)))
    collect(request)
    collect(parsed)
    # Remove credential echoes even when returned in a diagnostic message.
    echoes = sorted((s for s in secrets if len(s) >= 6), key=len, reverse=True)

    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if not credential(k)}
        if isinstance(value, list):
            return [clean(v) for v in value]
        if not isinstance(value, str):
            return value
        if value in secrets:
            return OMITTED
        value = BEARER.sub(OMITTED, value)
        for secret in echoes:
            value = value.replace(secret, OMITTED)
        return value

    def dump(value):
        return json.dumps(
            clean(value), ensure_ascii=False, separators=(",", ":"), default=str
        )

    trace = ""
    if response is not None:
        for key in ("x-request-id", "x-trace-id", "traceparent"):
            value = response.headers.get(key, "")
            if re.fullmatch(r"[a-zA-Z0-9:._-]{1,96}", value):
                trace = clean(value)
                break
    if error is not None:
        result = dump({"网络异常": type(error).__name__})
    elif parsed is not None:
        result = dump(parsed)
    elif response is not None:
        result = clean(response.text) or "响应体为空"
    else:
        result = "未收到响应"
    return {
        "接口": f"{method} {parts.scheme}://{host}{clean(parts.path)}",
        "请求时间": (
            datetime.now()
            - timedelta(seconds=time.perf_counter() - started if started else 0)
        ).isoformat(" ", timespec="milliseconds"),
        "请求参数": dump(request) if request else "无参数",
        "响应正文": result,
        "请求标识": trace or "未返回",
    }
