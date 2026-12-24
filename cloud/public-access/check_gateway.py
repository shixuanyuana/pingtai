"""Run with Python 3 and Caddy. No real accounts, server or business requests."""
import base64
import http.client
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class Mock(BaseHTTPRequestHandler):
    def do_GET(self):
        valid = (self.headers["Host"] == "127.0.0.1:8000"
                 and self.headers["Origin"] == "http://127.0.0.1:8000"
                 and not self.headers.get("Authorization"))
        self.send_response(200 if valid else 500)
        self.end_headers()
        self.wfile.write(b"platform")

    do_POST = do_GET


def test_gateway(caddy):
    config = Path(__file__).with_name("Caddyfile").read_text(encoding="utf8")
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Mock) as backend:
        env = dict(os.environ, APPDATA=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp)
        auth = {}
        for user in ["operators", "readers"]:
            password = secrets.token_urlsafe(24)
            hashed = subprocess.check_output([caddy, "hash-password"],
                                             input=password.encode(), env=env).decode().strip()
            Path(tmp, user).write_text(f"{user} {hashed}\n", encoding="ascii")
            auth[user] = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
            config = config.replace("/etc/caddy/megashot/" + user, user)
        Path(tmp, "shared").mkdir()
        Path(tmp, "shared", "demo.pdf").write_bytes(b"demo")
        config = config.replace("/srv/megashot-public", "./shared")
        file = Path(tmp, "Caddyfile")
        file.write_text(config, encoding="utf8")
        subprocess.run([caddy, "validate", "--config", "Caddyfile"], cwd=tmp, env=env, check=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        config = config.replace("https://qa.example.invalid", origin)
        config = config.replace(origin + " {", origin + " {\n\tbind 127.0.0.1")
        config = config.replace("reverse_proxy 127.0.0.1:8000",
                                f"reverse_proxy 127.0.0.1:{backend.server_port}")
        file.write_text("{\n admin off\n persist_config off\n}\n" + config, encoding="utf8")
        threading.Thread(target=backend.serve_forever, daemon=True).start()
        proc = subprocess.Popen([caddy, "run", "--config", "Caddyfile"], cwd=tmp, env=env)
        try:
            for _ in range(80):
                if proc.poll() is not None:
                    raise RuntimeError("Caddy exited")
                try:
                    socket.create_connection(("127.0.0.1", port), 1).close()
                    break
                except OSError:
                    time.sleep(.05)

            def check(path, expected, user=None, method="GET", source=None, body=None):
                headers = {"Authorization": auth[user]} if user else {}
                if source:
                    headers["Origin"] = source
                with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=4)) as client:
                    client.request(method, path, headers=headers)
                    response = client.getresponse()
                    data = response.read()
                    if response.status != expected or (body and data != body):
                        raise RuntimeError((method, path, expected, response.status))

            check("/", 401)
            check("/", 401, "readers")
            check("/", 200, "operators", body=b"platform")
            check("/api/environments", 401, "readers")
            check("/cloud/smoke", 401, "readers", "POST", origin)
            check("/cloud/smoke", 403, "operators", "POST")
            check("/cloud/smoke", 403, "operators", "POST", "https://other.invalid")
            check("/cloud/smoke", 200, "operators", "POST", origin, b"platform")
            check("/shared/demo.pdf", 401)
            check("/shared/demo.pdf", 200, "readers", body=b"demo")
            check("/shared/demo.pdf", 200, "operators", body=b"demo")
            check("/shared/demo.pdf", 404, "readers", "POST", origin)
            check("/shared/", 404, "readers")
            check("/shared/platform.db", 404, "readers")
            check("/openapi.json", 404, "operators")
            print("15 checks passed")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            backend.shutdown()


if __name__ == "__main__":
    test_gateway(str(Path(sys.argv[1]).resolve()) if len(sys.argv) > 1 else shutil.which("caddy"))
