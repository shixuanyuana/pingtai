import json
import tempfile
import threading
import time
import unittest
import io
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import main


class ReportTests(unittest.TestCase):
    def test_pytest_report_runs_cases_and_preserves_history(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"code": 500 if self.path == "/fail" else 200,
                                             "data": {"token": "report-test-secret", "text": "<script>alert(1)</script>"}}).encode())

            do_POST = do_GET

            def log_message(self, *args):
                pass

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.object(main, "DB_PATH", Path(folder) / "reports.db"):
                    main.init_db()
                    with main.db() as conn:
                        conn.execute("DELETE FROM cases")
                        conn.execute("UPDATE environments SET base_url=? WHERE id=1",
                                     (f"http://127.0.0.1:{server.server_port}",))
                        conn.execute("INSERT INTO auth_profiles(environment_id,username,password_hash,token,token_expires_at) VALUES(1,?,?,?,?)",
                                     ("report-user", "test-hash", "report-test-secret", int(time.time()) + 3600))
                        for name, method, path in [("成功用例", "GET", "/pass"), ("业务失败", "GET", "/fail"),
                                                   ("写入用例", "POST", "/write"), ("缺少参数", "GET", "/{{missing}}")]:
                            conn.execute("INSERT INTO cases(name,module,category,method,path,assertions) VALUES(?,'直播管理','报告测试',?,?,?)",
                                         (name, method, path, json.dumps([{"type": "json_code", "expected": 200}])))
                    client = TestClient(main.app)

                    def wait_report(report_id):
                        deadline = time.monotonic() + 30
                        while time.monotonic() < deadline:
                            report = client.get("/api/reports/" + report_id).json()
                            if report["status"] != "running":
                                return report
                            time.sleep(0.1)
                        self.fail("pytest report timed out")

                    response = client.post("/api/reports", json={"environment_id": 1, "category": "报告测试"})
                    self.assertEqual(response.status_code, 200)
                    report = wait_report(response.json()["id"])
                    self.assertEqual(report["status"], "completed", report)
                    self.assertEqual((report["total"], report["passed_count"], report["failed_count"], report["skipped_count"]), (4, 1, 1, 2))
                    self.assertEqual(requests, ["/pass", "/fail"])
                    page = client.get(report["url"])
                    self.assertEqual(page.status_code, 200)
                    self.assertNotIn("report-test-secret", page.text)
                    self.assertNotIn("<script>alert(1)</script>", page.text)
                    self.assertIn("&lt;script&gt;", page.text)
                    self.assertNotIn("cases", report)
                    downloaded = client.get("/api/reports/" + report["id"] + "/download?format=html")
                    self.assertEqual(downloaded.status_code, 200)
                    self.assertIn("attachment", downloaded.headers["content-disposition"])
                    self.assertNotIn("http-equiv=\"refresh\"", downloaded.text)
                    archive_response = client.get("/api/reports/" + report["id"] + "/download?format=zip")
                    with zipfile.ZipFile(io.BytesIO(archive_response.content)) as archive:
                        self.assertIn("report.html", archive.namelist())
                        self.assertIn("results.json", archive.namelist())
                        allure_files = [name for name in archive.namelist() if name.startswith("allure-results/") and name.endswith("-result.json")]
                        self.assertEqual(len(allure_files), 4)
                        for name in archive.namelist():
                            if name.endswith((".html", ".json", ".txt")):
                                self.assertNotIn(b"report-test-secret", archive.read(name))
                    self.assertEqual(client.get("/api/reports/" + report["id"] + "/download?format=bad").status_code, 422)
                    self.assertEqual(client.get("/reports/unknown").status_code, 404)
                    self.assertEqual(client.post("/api/reports", json={"environment_id": 999}).status_code, 404)
                    self.assertEqual(client.post("/api/reports", json={"environment_id": 1, "category": "不存在"}).status_code, 422)
                    second = client.post("/api/reports", json={"environment_id": 1, "category": "报告测试", "allow_write": True}).json()
                    second = wait_report(second["id"])
                    self.assertEqual(second["passed_count"], 2, second)
                    self.assertIn("/write", requests)
                    with main.db() as conn:
                        conn.execute("DELETE FROM cases")
                    self.assertEqual(client.get("/api/reports/" + report["id"]).json()["results"], report["results"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join()
