import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from JenkinsDemo import run_smoke as runner
from app import dingtalk


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(dingtalk, "notify", AsyncMock())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WORKSPACE", str(tmp_path))
    monkeypatch.setenv("REVISION", "a" * 40)
    monkeypatch.setattr(runner, "configuration", AsyncMock(return_value=object()))
    return tmp_path


def test_early_failure_cannot_reuse_previous_success(workspace, monkeypatch):
    (workspace / "report.html").write_text("previous success")
    (workspace / "summary.json").write_text('{"success":true}')
    monkeypatch.setattr(runner, "configuration", AsyncMock(side_effect=RuntimeError("offline")))
    with pytest.raises(RuntimeError, match="offline"):
        asyncio.run(runner.run())
    assert "previous success" not in (workspace / "report.html").read_text(encoding="utf-8")
    summary = json.loads((workspace / "summary.json").read_text(encoding="utf-8"))
    assert not summary["success"] and summary["incomplete"] and summary["report"] is None
    dingtalk.notify.assert_awaited_once_with(None)


@pytest.mark.parametrize("case", ["passed", "duplicate", "skipped", "truncated"])
def test_archive_matches_current_plan(workspace, monkeypatch, case):
    folder = workspace / "export"
    folder.mkdir()
    (folder / "report.html").write_text("current")
    monkeypatch.setattr(runner.reports, "report_directory", lambda *_: folder)
    steps = [dict(name=runner.reports.SCENARIOS[k], status="passed", duration_ms=42, reason="private")
             for k in runner.smoke_batch.PLAN]
    if case == "duplicate":
        steps[-1] = steps[0]
    if case == "skipped":
        steps[-1]["status"] = "skipped"
    if case == "truncated":
        steps.pop()
    job = dict(url="/reports/local", steps=steps)
    monkeypatch.setattr(runner.main, "run_ci_batch", AsyncMock(return_value=job))
    assert asyncio.run(runner.run()) == (0 if case == "passed" else 1)
    summary = json.loads((workspace / "summary.json").read_text(encoding="utf-8"))
    assert summary["success"] == (case == "passed")
    dingtalk.notify.assert_awaited_once_with(summary)
    assert summary["incomplete"] == (case in ("duplicate", "truncated"))
    assert summary["scenarios"][0]["duration_ms"] == 42
    assert "private" not in str(summary)
    assert (workspace / "report.html").read_text() == "current"
