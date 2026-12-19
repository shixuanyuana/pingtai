"""Execute each saved API case through pytest in a separate process."""
import asyncio
import json
import sys
import time
import shutil
import subprocess
from pathlib import Path

from app.reports import connect, public_report, report_directory, export_report
from app.test_data import TestDataContext, case_markers, MissingPrecondition, is_exception_case


def run(database, report_id):
    started = time.perf_counter()
    results = []
    secrets = []

    def scrub(value):
        if isinstance(value, dict):
            return {key: ("[REDACTED]" if any(part in key.lower() for part in
                    ("password", "token", "authorization", "cookie", "voucher_code", "auth_code", "api_key", "api-key")) else scrub(item))
                    for key, item in value.items()}
        if isinstance(value, list):
            return [scrub(item) for item in value]
        if isinstance(value, str):
            for secret in sorted(set(secrets), key=len, reverse=True):
                value = value.replace(secret, "[REDACTED]")
        return value

    def save(status="running", error=""):
        with connect(database) as conn:
            conn.execute("UPDATE test_reports SET status=?,results=?,duration=?,error=? WHERE id=?",
                         (status, json.dumps(scrub(results), ensure_ascii=False),
                          time.perf_counter() - started, error, report_id))

    try:
        import pytest
        import allure
        from fastapi import HTTPException
        from app import main

        main.DB_PATH = Path(database)
        with connect(database) as conn:
            job = conn.execute("SELECT * FROM test_reports WHERE id=?", (report_id,)).fetchone()
            cases = json.loads(job["cases"])
            env = conn.execute("SELECT variables,headers FROM environments WHERE id=?", (job["environment_id"],)).fetchone()
            for field in ("variables", "headers"):
                for key, value in json.loads(env[field]).items():
                    if any(part in key.lower() for part in ("password", "token", "authorization", "cookie", "voucher", "auth_code", "api_key")) and value:
                        secrets.append(str(value))

        def collect_secrets():
            with connect(database) as conn:
                profile = conn.execute("SELECT token,password_hash FROM auth_profiles WHERE environment_id=?",
                                       (job["environment_id"],)).fetchone()
                if profile:
                    secrets.extend(str(value) for value in profile if value)

        collect_secrets()
        directory = report_directory(database, report_id)
        allure_results = directory / "allure-results"
        allure_results.mkdir(parents=True, exist_ok=True)

        class Runner:
            entries = {}

            def pytest_generate_tests(self, metafunc):
                if "case" in metafunc.fixturenames:
                    params = [pytest.param(case["id"], marks=[getattr(pytest.mark, name) for name in
                                      case_markers(case["method"], case["path"])]) for case in cases]
                    metafunc.parametrize("case", params)

            @pytest.fixture
            def test_data(self):
                return TestDataContext(database, job["environment_id"], acquire_token=main.ensure_token)

            @pytest.fixture
            def report_executor(self, test_data):
                return lambda case_id: self.execute(case_id, test_data)

            def execute(self, case_id, test_data):
                case = next(case for case in cases if case["id"] == case_id)
                allure.dynamic.title(scrub(case["name"]))
                allure.dynamic.suite(scrub(case["category"]))
                entry = {key: case[key] for key in ("id", "name", "category", "method", "path")}
                entry.update(status="pending", duration_ms=0, reason="")
                self.entries[case["id"]] = entry
                if case["method"] not in ("GET", "HEAD", "OPTIONS") and not job["allow_write"]:
                    pytest.skip("本次未启用写入类用例")
                with main.db() as conn:
                    current = conn.execute("SELECT * FROM cases WHERE id=?", (case["id"],)).fetchone()
                if current is None or dict(current) != case:
                    pytest.fail("用例在报告创建后发生变化，请重新生成报告")
                preflight = test_data.preflight(case)
                try:
                    assertion_items = json.loads(case["assertions"] or "[]")
                except (TypeError, ValueError):
                    assertion_items = []
                entry["preflight"] = {
                    "missing": preflight.missing,
                    "sources": preflight.sources,
                    "exception_case": is_exception_case(case["name"], assertion_items),
                }
                if not preflight.ok:
                    pytest.skip(preflight.reason + "；异常测试数据保留，不自动改写")
                tick = time.perf_counter()
                try:
                    try:
                        authorization = asyncio.run(test_data.token_header())
                    except MissingPrecondition as exc:
                        pytest.skip(str(exc))
                    result = asyncio.run(main.run_case(
                        case["id"], job["environment_id"], bool(job["allow_write"]), authorization,
                        preflight.variables or None))
                    with main.db() as conn:
                        record = dict(conn.execute("SELECT * FROM runs WHERE id=?", (result["id"],)).fetchone())
                    for field in ("request_headers", "request_params", "request_body", "response_body", "assertion_results"):
                        try:
                            record[field] = json.loads(record[field])
                        except (ValueError, TypeError):
                            pass
                    entry["request_response"] = record
                    return result
                except HTTPException as exc:
                    pytest.fail(str(exc.detail))
                except Exception:
                    entry["status"] = "error"
                    raise
                finally:
                    entry["duration_ms"] = round((time.perf_counter() - tick) * 1000)
                    collect_secrets()
                    allure.attach(json.dumps(scrub(entry), ensure_ascii=False, indent=2),
                                  name="请求响应与断言", attachment_type=allure.attachment_type.JSON)

            def pytest_runtest_logreport(self, report):
                if report.when != "call":
                    return
                case_id = int(report.nodeid.rsplit("[", 1)[1].rstrip("]"))
                entry = self.entries[case_id]
                if entry["status"] != "error":
                    entry["status"] = report.outcome
                if report.failed:
                    entry["reason"] = str(report.longrepr)
                elif report.skipped:
                    entry["reason"] = str(report.longrepr[2])
                results.append(entry)
                save()

        exit_code = pytest.main([str(Path(__file__).with_name("pytest_cases.py")), "-q", "-p", "no:cacheprovider",
                                 "-p", "allure_pytest", "--alluredir", str(allure_results), "--allure-no-capture",
                                 "--tb=short", "-o", "addopts="], plugins=[Runner()])
        for path in allure_results.iterdir():
            if path.suffix == ".json":
                path.write_text(json.dumps(scrub(json.loads(path.read_text(encoding="utf-8")))), encoding="utf-8")
            elif path.suffix == ".txt":
                path.write_text(scrub(path.read_text(encoding="utf-8")), encoding="utf-8")
        command = shutil.which("allure")
        generation_message = "未找到 Allure 命令行，ZIP 中已保留 allure-results，安装 Allure 后可重新生成。"
        if command:
            try:
                config = Path(__file__).resolve().parent.parent / "allurerc.json"
                generated = subprocess.run([command, "generate", str(allure_results), "--config", str(config),
                                            "--output", str(directory / "allure-report")],
                                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                                           creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
                generation_message = scrub(generated.stdout + generated.stderr)
            except (OSError, subprocess.TimeoutExpired) as exc:
                generation_message = "Allure HTML 生成失败：" + scrub(str(exc))
        (directory / "allure-generation.txt").write_text(generation_message, encoding="utf-8")
        final_status, final_error = "completed", ""
        if exit_code not in (0, 1) or len(results) != len(cases):
            final_status, final_error = "error", "pytest 执行异常，退出码 " + str(exit_code)
        with connect(database) as conn:
            data = public_report(conn.execute("SELECT * FROM test_reports WHERE id=?", (report_id,)).fetchone())
        data.update(status=final_status, error=final_error, duration=time.perf_counter() - started)
        export_report(database, data)
        save(final_status, final_error)
    except BaseException as exc:
        save("error", "pytest 报告执行失败：" + scrub(str(exc)))


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2])
