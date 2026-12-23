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

def test_report_attachment_is_for_current_build_only(monkeypatch, tmp_path):
    import zipfile
    from app import main

    monkeypatch.setattr(main, "DB_PATH", tmp_path / "demo.db")
    monkeypatch.setenv("BUILD_NUMBER", "8")
    rid = "smoke-" + "a" * 32
    folder = tmp_path / "reports" / rid
    folder.mkdir(parents=True)
    summary = {"report": "http://127.0.0.1:8000/reports/" + rid}
    assert dingtalk.report_archive(summary) is None
    assert dingtalk.report_archive(None) is None
    assert dingtalk.report_archive({"report": "http://127.0.0.1:8000/reports/../secret"}) is None
    for actual in ("older", rid):
        with zipfile.ZipFile(folder / "report.zip", "w") as bundle:
            bundle.writestr("results.json", json.dumps({"id": actual}))
            bundle.writestr("allure-results/case-result.json", "{}")
        assert bool(dingtalk.report_archive(summary)) == (actual == rid)

    from app import smoke_files
    monkeypatch.setattr(smoke_files, "read_report", lambda *_: {})
    monkeypatch.setattr(smoke_files, "pdf", lambda _: b"pdf-data")
    monkeypatch.setattr(smoke_files, "xlsx", lambda _: b"xlsx-data")
    sent = []

    def handler(request):
        if request.url.path.endswith("/accessToken"):
            return httpx.Response(200, json={"accessToken": "mock"})
        if request.url.path == "/media/upload":
            assert request.url.host == "oapi.dingtalk.com"
            assert request.url.params["type"] == "file"
            ext = ["pdf", "xlsx"][len(sent)]
            assert f"Jenkins-8.{ext}".encode() in request.content
            assert f"{ext}-data".encode() in request.content
            assert b"report.zip" not in request.content
            return httpx.Response(200, json={"media_id": "uploaded"})
        data = json.loads(request.content)
        assert data["userIds"] == ["self"] and data["msgKey"] == "sampleFile"
        ext = ["pdf", "xlsx"][len(sent)]
        assert json.loads(data["msgParam"]) == {
            "mediaId": "uploaded", "fileName": f"Jenkins-8.{ext}", "fileType": ext}
        sent.append(ext)
        return httpx.Response(200, json={"processQueryKey": "accepted"})

    async def run():
        cfg = dict(appKey="k", appSecret="s", robotCode="bot", userId="self")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dingtalk.send_report(client, cfg, summary)
    assert asyncio.run(run())
    assert sent == ["pdf", "xlsx"]


def test_notify_sends_summary_then_current_files(monkeypatch, tmp_path):
    config = tmp_path / "config"
    config.write_bytes(b"mock")
    monkeypatch.setattr(dingtalk, "CONFIG", config)
    monkeypatch.setattr(dingtalk, "protect", lambda *args, **kwargs: b'{"userId":"self"}')
    monkeypatch.setattr(dingtalk, "message", lambda *_: "summary")
    monkeypatch.setattr(dingtalk, "send", AsyncMock(return_value=True))
    monkeypatch.setattr(dingtalk, "send_report", AsyncMock(return_value=True))
    summary = {"report": "current"}
    asyncio.run(dingtalk.notify(summary))
    dingtalk.send.assert_awaited_once()
    dingtalk.send_report.assert_awaited_once_with(dingtalk.send.await_args.args[0], {"userId": "self"}, summary)
    asyncio.run(dingtalk.notify(None))
    assert dingtalk.send_report.await_count == 1
