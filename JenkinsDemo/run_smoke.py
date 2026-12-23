"""Run the complete local smoke plan, exclusively against the 9022 test service."""
import asyncio
import json
import os
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
if not (PROJECT / "app/main.py").is_file():
    PROJECT = PROJECT / "接口自动化"
sys.path.insert(0, str(PROJECT))
from app import main, smoke_batch, smoke_reports as reports

ENV = 2
BASE = "https://z.megashot.cn:9022"


async def configuration():
    env = main.get_environment(ENV)
    if env["kind"] != "test" or env["base_url"] != BASE:
        raise RuntimeError("Wrong test environment")
    stores = [r["id"] for r in await main.scenario_store_options(ENV) if not r["disabled"]]
    if not stores:
        raise RuntimeError("No available test venue")
    recording = ""
    try:
        rows = await main.parameter_options("recordings", ENV)
        recording = next((r["value"] for r in rows if r["completed"] and not r["disabled"]
                          and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,254}", r["value"])), "")
    except main.HTTPException:
        print("Recording lookup failed; dependent scenarios will be marked skipped.")
    return smoke_batch.Batch(environment_id=ENV, base_url=BASE, confirmed_kind="test", allow_write=True,
                             live_store=116 if 116 in stores else stores[0],
                             recording_store=118 if 118 in stores else stores[-1], recording_id=recording)


def write_summary(summary):
    Path("summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


async def build():
    # Jenkins reuses its workspace and archives files even when the build fails.
    sha = os.environ.get("REVISION", "")
    valid = bool(re.fullmatch("[0-9a-f]{40}", sha))
    if os.environ.get("WORKSPACE") and Path(os.environ["WORKSPACE"]).resolve() == Path.cwd():
        revision = sha[:10] if valid else "未知版本"
        Path("report.html").write_text(
            f'<!doctype html><meta charset="utf-8"><h1>{revision} · 本轮未生成完整报告</h1>'
            '<p>请查看本次构建日志，核查执行进度和可能遗留的资源。</p>', encoding="utf-8")
        write_summary(dict(commit=sha if valid else None, success=False, report=None, incomplete=True))
    if not valid:
        raise ValueError("Expected a full commit SHA")
    label = f"Jenkins #{os.environ.get('BUILD_NUMBER', 'local')} · {sha[:10]}"
    job = await main.run_ci_batch(await configuration(), label)
    folder = reports.report_directory(main.DB_PATH, job["url"].split("/")[-1])
    shutil.copyfile(folder / "report.html", "report.html")
    counts = Counter(step["status"] for step in job["steps"])
    total = len(smoke_batch.PLAN)
    expected = [reports.SCENARIOS[key] for key in smoke_batch.PLAN]
    complete = [s["name"] for s in job["steps"]] == expected
    ok = complete and counts["passed"] == total
    summary = dict(commit=sha, total=total, passed=counts["passed"], failed=counts["failed"],
                   skipped=counts["skipped"], errors=counts["error"], success=ok,
                   incomplete=not complete,
                   scenarios=[dict(name=s["name"], status=s["status"], duration_ms=s["duration_ms"])
                              for s in job["steps"]],
                   report="http://127.0.0.1:8000" + job["url"])
    write_summary(summary)
    print(json.dumps(summary))
    return summary


async def run():
    summary = None
    try:
        summary = await build()
        return 0 if summary["success"] else 1
    finally:
        try:
            from app import dingtalk
            await dingtalk.notify(summary)
        except Exception:
            # Never log a webhook URL, secret or response body.
            print("DingTalk notification failed; check configuration and connectivity.")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
