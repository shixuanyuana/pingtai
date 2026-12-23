import asyncio
import json
import sys
from unittest.mock import AsyncMock

import httpx
import pytest

from app import dingtalk
from JenkinsDemo import run_smoke


def test_summary(monkeypatch):
    monkeypatch.setenv("BUILD_NUMBER", "42")
    summary = dict(success=False, passed=1, total=2, failed=1, skipped=0, errors=0, incomplete=False,
                   report="http://127.0.0.1:8000/reports/abc", scenarios=[
                       dict(status="failed", name="创建直播", reason="private")])
    text = dingtalk.message(summary)
    assert "#42" in text and "创建直播" in text and "1/2" in text
    assert "private" not in text and "127.0.0.1" not in text
    assert "https://ci.example.org/reports/abc" in dingtalk.message(summary, "https://ci.example.org")
    assert "中断" in dingtalk.message(None)


@pytest.mark.parametrize("bad", [
    {"webhook": "old"}, {"openConversationId": "group"}, {"userId": "a,b"},
    {"userIds": ["a", "b"]}, {"userId": ["a"]}, {},
])
def test_block_group_or_missing_user(bad):
    client = AsyncMock()
    with pytest.raises(ValueError):
        asyncio.run(dingtalk.send(client, bad, "mock"))
    client.post.assert_not_called()


@pytest.mark.parametrize("outcome", ["ok", "invalidStaffIdList", "flowControlledStaffIdList"])
def test_private_message(outcome):
    def handler(request):
        if request.url.path.endswith("/accessToken"):
            return httpx.Response(200, json={"accessToken": "test"})
        assert request.url.path == "/v1.0/robot/oToMessages/batchSend"
        assert request.headers["x-acs-dingtalk-access-token"] == "test"
        data = json.loads(request.content)
        assert data["userIds"] == ["self"] and "openConversationId" not in data
        assert json.loads(data["msgParam"])["content"] == "mock"
        return httpx.Response(200, json={"processQueryKey": "id", outcome: ["self"]})

    async def run():
        cfg = dict(appKey="k", appSecret="s", robotCode="bot", userId="self")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dingtalk.send(client, cfg, "mock")
    assert asyncio.run(run()) == (outcome == "ok")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_local_encryption():
    encrypted = dingtalk.protect(b"mock")
    assert encrypted != b"mock" and dingtalk.protect(encrypted, True) == b"mock"


def test_notification_error_keeps_build_result(monkeypatch, capsys):
    monkeypatch.setattr(run_smoke, "build", AsyncMock(return_value={"success": True}))
    monkeypatch.setattr(dingtalk, "notify", AsyncMock(side_effect=RuntimeError("sensitive")))
    assert asyncio.run(run_smoke.run()) == 0
    assert "sensitive" not in capsys.readouterr().out
