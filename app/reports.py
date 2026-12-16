import html
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel


class ReportIn(BaseModel):
    environment_id: int
    category: str | None = None
    allow_write: bool = False


@contextmanager
def connect(path):
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS test_reports (
        id TEXT PRIMARY KEY, created_at REAL NOT NULL, status TEXT NOT NULL,
        environment_id INTEGER NOT NULL, environment_name TEXT NOT NULL,
        category TEXT, allow_write INTEGER NOT NULL, cases TEXT NOT NULL,
        results TEXT NOT NULL DEFAULT '[]', duration REAL NOT NULL DEFAULT 0,
        error TEXT NOT NULL DEFAULT '')""")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def public_report(row):
    data = dict(row)
    cases = json.loads(data.pop("cases"))
    data["results"] = json.loads(data["results"])
    data["total"] = len(cases)
    data["completed"] = len(data["results"])
    for status in ("passed", "failed", "skipped", "error"):
        data[status + "_count"] = sum(r["status"] == status for r in data["results"])
    data["pass_rate"] = round(100 * data["passed_count"] / data["total"], 1) if data["total"] else 0
    data["url"] = "/reports/" + data["id"]
    return data


def report_directory(database, report_id):
    return Path(database).resolve().parent / "reports" / report_id


def export_report(database, data):
    directory = report_directory(database, data["id"])
    directory.mkdir(parents=True, exist_ok=True)
    title = "场景冒烟测试报告" if data["id"].startswith("smoke-") else "接口自动化测试报告"
    # Allure 3 使用显式插件配置时，将页面写入 awesome 子目录。
    allure_directory = directory / "allure-report"
    if (allure_directory / "awesome" / "index.html").is_file():
        (allure_directory / "index.html").write_text(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<script>try{localStorage.setItem("currentLocale","zh")}catch(e){}</script>'
            '<meta http-equiv="refresh" content="0;url=awesome/index.html">'
            f'<title>{title}</title><a href="awesome/index.html">打开中文测试报告</a></html>',
            encoding="utf-8")
    (directory / "report.html").write_text(render_report(data, offline=True), encoding="utf-8")
    (directory / "results.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (directory / "README.txt").write_text(
        "打开 report.html 查看离线测试报告，results.json 包含脱敏后的明细。\n"
        "allure-results 为 Allure 原始结果和附件，可用 allure generate allure-results --output allure-report 重新生成。\n"
        "如包含 allure-report 目录，可用 allure open allure-report 查看 Allure 报告。\n", encoding="utf-8")
    temporary = directory / ("bundle-" + uuid.uuid4().hex + ".tmp")
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in directory.rglob("*"):
            if path.is_file() and path.suffix not in (".zip", ".tmp"):
                archive.write(path, path.relative_to(directory))
    temporary.replace(directory / "report.zip")


def render_report(data, offline=False):
    def esc(value):
        return html.escape(str(value if value is not None else ""))

    labels = {"passed": "通过", "failed": "失败", "skipped": "跳过", "error": "错误",
              "running": "运行中", "completed": "已完成"}
    smoke = data["id"].startswith("smoke-")
    title = "场景冒烟测试报告" if smoke else "pytest 接口测试报告"
    detail_label = "步骤与检查结果" if smoke else "请求、响应与断言"
    rows = []
    for result in data["results"]:
        details = json.dumps(result.get("request_response", {}), ensure_ascii=False, indent=2)
        rows.append(f'<tr><td>{esc(result["category"])}</td><td>{esc(result["name"])}</td>'
                    f'<td>{esc(result["method"])} {esc(result["path"])}</td>'
                    f'<td class="{esc(result["status"])}">{esc(labels[result["status"]])}</td>'
                    f'<td>{result.get("duration_ms", 0)} ms</td><td>{esc(result.get("reason", ""))}'
                    f'<details><summary>{detail_label}</summary><pre>{esc(details)}</pre></details></td></tr>')
    refresh = '<meta http-equiv="refresh" content="3">' if data["status"] == "running" and not offline else ""
    downloads = ""
    if not offline:
        downloads = f'<p><a href="/api/reports/{data["id"]}/download?format=html">下载离线 HTML</a> · <a href="/api/reports/{data["id"]}/download?format=zip">下载问题定位 ZIP</a></p>'
        if data.get("allure_available"):
            downloads += f'<p><a href="/reports/{data["id"]}/allure/index.html">查看 Allure 报告</a></p>'
    when = time.strftime("%Y-%m-%d %H:%M:%S %z", time.localtime(data["created_at"]))
    metrics = "".join(f'<div>{label}<strong>{esc(value)}</strong></div>' for label, value in [
        ("用例总数", data["total"]), ("通过", data["passed_count"]), ("失败", data["failed_count"]),
        ("跳过", data["skipped_count"]), ("错误", data["error_count"]), ("通过率（占全部用例）", str(data["pass_rate"]) + "%")])
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">{refresh}
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>body{{font-family:system-ui,sans-serif;background:#f3f6fa;color:#192b40;margin:32px}}
main{{max-width:1400px;margin:auto}}h1{{font-size:28px}}.metrics{{display:flex;gap:16px;flex-wrap:wrap;margin:24px 0}}
.metrics div{{background:white;border-radius:10px;padding:20px;min-width:100px}}strong{{display:block;font-size:28px}}
table{{width:100%;background:white;border-collapse:collapse}}th,td{{text-align:left;padding:14px;border-bottom:1px solid #ddd;vertical-align:top}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;max-width:600px;max-height:500px;overflow:auto}}.passed{{color:#087d48}}.failed,.error{{color:#bd2727}}.skipped{{color:#876019}}
button{{padding:10px 18px;cursor:pointer}}@media print{{button{{display:none}}body{{margin:0}}}}</style>
<main><h1>{title}</h1><p>环境 {esc(data["environment_name"])} · 范围 {esc(data["category"] or "全部目录")} · {esc(labels[data["status"]])}</p>
<p>开始时间 {esc(when)} · 耗时 {data["duration"]:.2f} 秒 · 进度 {data["completed"]}/{data["total"]} · {"仅汇总历史执行" if smoke else ("写入用例启用" if data["allow_write"] else "写入用例跳过")}</p>
<button onclick="navigator.clipboard.writeText(location.href).then(()=>this.textContent='链接已复制').catch(()=>prompt('复制报告链接',location.href))">复制报告链接</button>
<button onclick="window.print()">打印 / 保存 PDF</button>{downloads}<div class="metrics">{metrics}</div><p>{esc(data["error"])}</p>
<table><thead><tr><th>目录</th><th>用例</th><th>接口</th><th>结果</th><th>耗时</th><th>详情</th></tr></thead><tbody>{''.join(rows)}</tbody></table></main></html>'''


def register(app, database_path):
    processes = {}

    def read_report(report_id):
        with connect(database_path()) as conn:
            row = conn.execute("SELECT * FROM test_reports WHERE id=?", (report_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "报告不存在")
            process = processes.get(report_id)
            if row["status"] == "running" and process and process.poll() is not None:
                conn.execute("UPDATE test_reports SET status='error',error=? WHERE id=?",
                             ("pytest 进程退出，退出码 " + str(process.returncode), report_id))
                row = conn.execute("SELECT * FROM test_reports WHERE id=?", (report_id,)).fetchone()
            if process and process.poll() is not None:
                processes.pop(report_id, None)
        data = public_report(row)
        data["allure_available"] = (report_directory(database_path(), report_id) / "allure-report" / "index.html").is_file()
        return data

    @app.post("/api/reports")
    def start_report(payload: ReportIn):
        with connect(database_path()) as conn:
            env = conn.execute("SELECT name FROM environments WHERE id=?", (payload.environment_id,)).fetchone()
            if env is None:
                raise HTTPException(404, "环境不存在")
            sql = "SELECT * FROM cases WHERE module='直播管理'"
            args = []
            if payload.category:
                sql += " AND category=?"
                args.append(payload.category)
            cases = [dict(r) for r in conn.execute(sql + " ORDER BY id", args)]
            if not cases:
                raise HTTPException(422, "所选范围没有用例")
            report_id = uuid.uuid4().hex
            conn.execute("""INSERT INTO test_reports
                (id,created_at,status,environment_id,environment_name,category,allow_write,cases)
                VALUES(?,?,'running',?,?,?,?,?)""",
                         (report_id, time.time(), payload.environment_id, env["name"], payload.category,
                          int(payload.allow_write), json.dumps(cases, ensure_ascii=False)))
        try:
            processes[report_id] = subprocess.Popen(
                [sys.executable, "-m", "app.report_worker", str(Path(database_path()).resolve()), report_id],
                cwd=Path(__file__).resolve().parent.parent,
                env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except OSError:
            with connect(database_path()) as conn:
                conn.execute("UPDATE test_reports SET status='error',error='无法启动 pytest 进程' WHERE id=?", (report_id,))
        return read_report(report_id)

    @app.get("/api/reports")
    def list_reports():
        with connect(database_path()) as conn:
            ids = [r[0] for r in conn.execute("SELECT id FROM test_reports WHERE id NOT LIKE 'smoke-%' ORDER BY created_at DESC LIMIT 100")]
        return [read_report(report_id) for report_id in ids]

    @app.get("/api/reports/{report_id}")
    def get_report(report_id: str):
        return read_report(report_id)

    @app.get("/reports/{report_id}", response_class=HTMLResponse)
    def report_page(report_id: str):
        return HTMLResponse(render_report(read_report(report_id)), headers={"Cache-Control": "no-store"})

    @app.get("/api/reports/{report_id}/download")
    def download_report(report_id: str, format: str = "html"):
        data = read_report(report_id)
        if data["status"] == "running":
            raise HTTPException(409, "报告仍在运行，请完成后下载")
        if format not in ("html", "zip"):
            raise HTTPException(422, "下载格式支持 html 或 zip")
        directory = report_directory(database_path(), report_id)
        if not (directory / "report.zip").is_file():
            export_report(database_path(), data)
        return FileResponse(directory / ("report." + format),
                            media_type="text/html" if format == "html" else "application/zip",
                            filename=f"test-report-{report_id}.{format}")

    @app.get("/reports/{report_id}/allure/{asset:path}")
    def allure_page(report_id: str, asset: str):
        read_report(report_id)
        directory = (report_directory(database_path(), report_id) / "allure-report").resolve()
        target = (directory / asset).resolve()
        if not target.is_relative_to(directory) or not target.is_file():
            raise HTTPException(404, "Allure 报告文件不存在")
        return FileResponse(target)
