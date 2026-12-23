"""Windows login watchdog and user-initiated GitHub demo client."""
import ctypes
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if not (ROOT / "mirror.war").exists():
    ROOT = ROOT.parents[1] / "JenkinsDemo"
BUILDS = ROOT / "home/jobs/megashot-smoke/builds"
PENDING = ROOT / "desktop.sha"
JOB = "http://127.0.0.1:18080/job/megashot-smoke/"


def singleton(name):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel.CreateMutexW(None, False, "Local\\Megashot18080" + name)
    return bool(handle) and ctypes.get_last_error() != 183


def listening():
    try:
        with socket.create_connection(("127.0.0.1", 18080), timeout=1):
            return True
    except OSError:
        return False


def watch():
    if not singleton("Watcher"):
        return
    env = os.environ.copy()
    ps = Path(env["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0"
    env["PSModulePath"] = str(ps / "Modules")
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    while True:
        if not listening():
            try:
                with (ROOT / "desktop-service.log").open("wb") as log:
                    subprocess.run([str(ps / "powershell.exe"), "-NoProfile", "-NonInteractive",
                                    "-ExecutionPolicy", "RemoteSigned", "-File", "start.ps1"],
                                   cwd=ROOT, env=env, stdout=log, stderr=log,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
            except OSError:
                pass
        time.sleep(30)


def result(sha):
    for path in BUILDS.glob("*/archive/summary.json"):
        build = path.parents[1]
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("commit") != sha:
                continue
            log = (build / "log").read_text(errors="replace")
            if "Finished:" not in log and "<result>" not in (build / "build.xml").read_text(errors="replace"):
                continue
        except (OSError, ValueError):
            continue
        stats = (f"通过 {data['passed']}/{data['total']}   失败 {data['failed']}   "
                 f"跳过 {data['skipped']}   异常 {data['errors']}") if "total" in data else "报告未完成"
        receipts = [name for name, marker in (("摘要", "accepted notification."),
                    ("PDF", "pdf accepted"), ("Excel", "xlsx accepted")) if "DingTalk " + marker in log]
        return f"构建 #{build.name}   {stats}", "钉钉已受理 " + ("、".join(receipts) or "暂无确认"), build


def publish():
    if not (Path.home() / ".megashot-dingtalk.dat").is_file():
        raise RuntimeError("请先配对个人钉钉机器人")
    for _ in range(45):
        poll = ROOT / "poll.log"
        if listening() and poll.exists() and time.time() - poll.stat().st_mtime < 150:
            if " main " in poll.read_text(errors="replace"):
                break
        time.sleep(2)
    else:
        raise RuntimeError("Jenkins 尚未正常轮询，请查看本机服务或网络")
    run = subprocess.run([str(Path(sys.executable).with_name("python.exe")), "source.py", "publish"],
                         cwd=ROOT, capture_output=True, timeout=75, creationflags=subprocess.CREATE_NO_WINDOW)
    sha = run.stdout.decode().strip()
    if run.returncode or not re.fullmatch("[a-f0-9]{40}", sha):
        raise RuntimeError("未确认推送成功，请先核对 GitHub 提交记录")
    PENDING.write_text(sha, encoding="ascii")
    return sha


def client():
    import tkinter as tk
    if not singleton("Client"):
        ctypes.windll.user32.MessageBoxW(None, "客户端已打开，请查看任务栏。", "冒烟测试", 64)
        return
    subprocess.Popen([sys.executable, __file__, "--watch"], creationflags=subprocess.CREATE_NO_WINDOW)
    win = tk.Tk()
    win.title("赛事云导播 · GitHub 模拟推送")
    win.configure(bg="#f3f6fc")
    win.resizable(False, False)
    box = tk.Frame(win, bg="white", padx=28, pady=24)
    box.pack(padx=18, pady=18)

    def label(text, size=10, color="#526584"):
        widget = tk.Label(box, text=text, font=("Microsoft YaHei UI", size), bg="white", fg=color, anchor="w")
        widget.pack(fill="x", pady=4)
        return widget

    label("GitHub 模拟推送", 17, "#132849")
    label("megashot-ci-demo  /  main     ·     9022 测试环境")
    label("生成一次模拟提交，执行全量冒烟并向本人钉钉发送报告。\n会写入测试数据并尝试清理，历史录像可能保留打点。")
    status = label("正在检查 Jenkins…", 11, "#2556bb")
    detail = label("等待手动推送")
    events = queue.Queue()
    pending = PENDING.read_text().strip() if PENDING.exists() else ""
    archive = None
    busy = False

    def worker():
        try:
            events.put((publish(), ""))
        except RuntimeError as exc:
            events.put(("", str(exc)))
        except Exception:
            events.put(("", "推送状态未知，请先核对 GitHub 和 Jenkins"))

    def start():
        nonlocal busy, archive
        busy, archive = True, None
        button.config(state="disabled")
        report.config(state="disabled")
        status.config(text="正在检查服务并推送，请勿重复操作")
        detail.config(text="等待 GitHub 确认")
        threading.Thread(target=worker, daemon=True).start()

    def tick():
        nonlocal pending, busy, archive
        if not events.empty():
            pending, error = events.get()
            busy = False
            if error:
                status.config(text=error)
                detail.config(text="未自动重试")
        if pending:
            done = result(pending)
            if done:
                stats, receipt, archive = done
                status.config(text=stats)
                detail.config(text=receipt + "   ·   " + pending[:10])
                report.config(state="normal")
                PENDING.unlink(missing_ok=True)
                pending = ""
            else:
                status.config(text="已推送 " + pending[:10] + "   ·   等待 Jenkins 归档")
                detail.config(text="轮询约 1 分钟，构建完成后自动更新。可关闭窗口。")
                if time.time() - PENDING.stat().st_mtime > 1800:
                    detail.config(text="等待超时，请检查 Jenkins。再次点击将创建新提交。")
                    pending = ""
        elif not busy and status.cget("text") in ("正在检查 Jenkins…", "Jenkins 正在启动", "Jenkins 已启动"):
            status.config(text="Jenkins 已启动" if listening() else "Jenkins 正在启动")
        button.config(state="disabled" if pending or busy else "normal")
        win.after(2000, tick)

    button = tk.Button(box, text="模拟推送并运行冒烟", command=start, bg="#285bd5", fg="white",
                       font=("Microsoft YaHei UI", 12, "bold"), relief="flat", pady=10, width=42)
    button.pack(fill="x", pady=12)
    tk.Button(box, text="查看 Jenkins", command=lambda: webbrowser.open(JOB)).pack(side="left")
    report = tk.Button(box, text="打开本次 HTML 报告", state="disabled",
                       command=lambda: os.startfile(archive / "archive/report.html"))
    report.pack(side="right")
    win.protocol("WM_DELETE_WINDOW", lambda: win.bell() if busy else win.destroy())
    tick()
    win.mainloop()


if __name__ == "__main__":
    watch() if sys.argv[1:] == ["--watch"] else client()
