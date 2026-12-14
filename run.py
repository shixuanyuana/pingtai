import uvicorn
import os
import socket
import json
from urllib.request import urlopen


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    address = "127.0.0.1" if host == "0.0.0.0" else host
    url = f"http://{address}:{port}"
    with socket.socket() as probe:
        occupied = probe.connect_ex((address, port)) == 0
    if occupied:
        try:
            with urlopen(url + "/openapi.json", timeout=3) as response:
                is_platform = json.load(response).get("info", {}).get("title") == "接口自动化平台"
        except Exception:
            is_platform = False
        if is_platform:
            print(f"接口自动化平台已在运行，请打开 {url}")
            raise SystemExit(0)
        raise SystemExit(f"端口 {port} 已被其他程序占用，可设置 PORT 环境变量后重新启动。")
    uvicorn.run("app.main:app", host=host, port=port, reload=False)
