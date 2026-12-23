import asyncio
import json
import time
from unittest.mock import AsyncMock
from zipfile import ZipFile

import httpx
import pytest

from app import main, smoke_reports, smoke_files, smoke_http


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_failure_diagnostics_survive_discarding_body(method, tmp_path):
    headers = {"Authorization": "Bearer secret-auth"}
    params = {"store_id": 321, "voucher_code": "secret-code", "phone": "13812345678"}
    payload = {
        "code": 400,
        "msg": "场地不可用 secret-code",
        "data": {"token": "secret-token", "id": 12},
        "errors": {"store_id": ["该场地暂不可预约"]},
    }
    response = httpx.Response(
        200, json=payload, headers={"X-Request-Id": "test-trace-1"}
    )
    client = AsyncMock()
    client.request.return_value = response
    result = asyncio.run(
        main.scenario_request(
            client,
            method,
            "https://example.org/develop/test?token=private",
            headers,
            **({"params": params} if method == "GET" else {"body": params}),
        )
    )
    result.pop("json")
    result.pop("response")
    result["name"] = "创建预约订单"
    entry = smoke_reports.summarize(
        "create-live", {"state": "failed", "steps": [result]}, time.time(), ""
    )
    entry["id"] = "sample"
    record = entry["request_response"]["步骤"][0]["api"]
    assert record["接口"] == method + " https://example.org/develop/test"
    assert record["请求标识"] == "test-trace-1"
    assert "321" in record["请求参数"]
    assert (
        "场地不可用" in record["响应正文"] and "该场地暂不可预约" in record["响应正文"]
    )
    allure = smoke_reports.allure_result(entry, "test")
    assert record["响应正文"] in str(allure)
    for value in ("secret-code", "13812345678"):
        assert value in str(entry) and value in str(allure)
    for value in ("secret-auth", "secret-token", "private"):
        assert value not in str(entry) and value not in str(allure)
    archive = tmp_path / "report.zip"
    with ZipFile(archive, "w") as bundle:
        bundle.writestr(
            "results.json",
            json.dumps(
                dict(id=tmp_path.name, results=[entry], environment_name="test")
            ),
        )
    data = smoke_files.read_report(
        archive,
        dict(scenarios=[entry], commit="a" * 40, success=False, incomplete=False),
        "7",
    )
    assert data["steps"][0][8:11] == [
        record["接口"],
        record["请求参数"],
        record["响应正文"],
    ]


def test_network_failure_does_not_save_request_url_or_secrets():
    client = AsyncMock()
    client.request.side_effect = httpx.ConnectTimeout("unsafe private URL")
    res = asyncio.run(
        main.scenario_request(client, "GET", "https://example.org/develop/test", {})
    )
    assert "ConnectTimeout" in res["api"]["响应正文"]
    assert "private" not in str(res["api"])


def test_legacy_not_fabricated():
    item = smoke_files.diagnostic(dict(name="预览录像价格", business_code=400))
    assert "GET /develop/recordings/price-preview" in item[0]
    assert "值未记录" in item[1] and "原始响应未记录" in item[2]


def test_device_form_includes_serial():
    item = smoke_http.capture(
        "POST",
        "https://example.org/develop/devices",
        {},
        body={"device_sn": "private", "store_id": 123},
        form=True,
    )
    assert "private" in str(item) and "Form" in item["请求参数"]


def test_long_response_and_authentication_echo():
    data = {"items": [{"name": "场地" * 19000, "auth_code": "ABC123"}]}
    item = smoke_http.capture(
        "POST",
        "https://example.org/test",
        {"Authorization": "Bearer private-value"},
        body={"username": "name", "password": "hidden123"},
        parsed={**data, "msg": "private-value hidden123", "access_token": "abcde123"},
    )
    assert json.loads(item["响应正文"])["items"] == data["items"]
    for secret in ("private-value", "hidden123", "abcde123"):
        assert secret not in str(item)


def test_plain_response_and_old_summary():
    item = smoke_http.capture(
        "GET",
        "https://example.org/test",
        {},
        response=httpx.Response(502, text="上游超时"),
    )
    assert item["响应正文"] == "上游超时"
    assert smoke_files.diagnostic({"api": {"响应摘要": "旧数据"}})[2] == "旧数据"
