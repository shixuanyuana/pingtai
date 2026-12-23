"""Pair one DingTalk user over Stream using a local confirmation dialog."""

import asyncio
import json
import time
from tkinter import Label, TclError, Tk, messagebox, simpledialog
from urllib.parse import quote_plus, urlsplit

import httpx
import websocket

from app import dingtalk as ding

TOPIC = "/v1.0/im/bot/messages/get"
TITLE = "赛事云导播测试助手 · 本人配对"


def status(value):
    print(value, flush=True)


async def send_test(cfg):
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        return await ding.send(
            client,
            cfg,
            "【Jenkins 个人通知】钉钉连接测试成功。本条为配对测试，未执行构建。",
        )


def connect(key, secret):
    resp = httpx.post(
        ding.API + "/gateway/connections/open",
        trust_env=False,
        timeout=15,
        json={
            "clientId": key,
            "clientSecret": secret,
            "subscriptions": [{"type": "CALLBACK", "topic": TOPIC}],
            "ua": "personal-jenkins/1.0",
            "localIp": "127.0.0.1",
        },
    )
    resp.raise_for_status()
    gateway = resp.json()
    url = gateway["endpoint"]
    if not url.startswith("wss://") or not urlsplit(url).hostname.endswith(
        ".dingtalk.com"
    ):
        raise ValueError()
    return websocket.create_connection(
        url + "?ticket=" + quote_plus(gateway["ticket"]), timeout=15
    )


def listen(ws, key, secret, label):
    last = time.monotonic()
    next_ping = last
    beats = callbacks = 0
    ws.settimeout(0.4)

    def show(msg):
        label.config(text=f"心跳 {beats} · 消息回调 {callbacks}\n{msg}")

    show("连接中，等心跳确认后再发消息")
    while True:
        label.update()
        now = time.monotonic()
        if now - last > 75:
            raise ConnectionError()
        if now >= next_ping:
            ws.ping()
            next_ping = now + 25
        try:
            op, frame = ws.recv_data_frame(control_frame=True)
        except websocket.WebSocketTimeoutException:
            continue
        if op == websocket.ABNF.OPCODE_CLOSE:
            raise ConnectionError()
        last = time.monotonic()
        if op in (websocket.ABNF.OPCODE_PING, websocket.ABNF.OPCODE_PONG):
            beats += 1
            if beats == 1 or beats % 12 == 0:
                status("heartbeat ok")
            show("已在线 · 请在钉钉单聊「赛事云导播测试助手」发任意一句话")
            continue
        msg = json.loads(frame.data)
        h = msg["headers"]
        system = msg["type"] == "SYSTEM"
        if system and h["topic"] == "disconnect":
            raise ConnectionError()
        payload = msg["data"] if system else "{}"
        ws.send(
            json.dumps(
                {
                    "code": 200,
                    "message": "OK",
                    "headers": {
                        "messageId": h["messageId"],
                        "contentType": "application/json",
                    },
                    "data": payload,
                }
            )
        )
        if system:
            continue
        if msg["type"] != "CALLBACK" or h["topic"] != TOPIC:
            status("unexpected event type or topic")
            continue
        callbacks += 1
        status("callback received")
        data = json.loads(msg["data"]) if isinstance(msg["data"], str) else msg["data"]
        if str(data.get("conversationType")) != "1":
            status("ignored group")
            continue
        user = str(data.get("senderStaffId") or "")
        if not user:
            status("missing staff id")
            show("单聊未返回团队成员编号，请切换到接口化测试")
            continue
        show("已收到单聊，请核对本人身份")
        if not messagebox.askyesno(
            TITLE,
            "请核对刚刚发消息的本人账号。确认后向该账号发送一次测试通知，后续构建只通知该账号。\n"
            + str(data.get("senderNick") or "无昵称")[:40]
            + " · 成员编号 "
            + user,
            default="no",
            parent=label.master,
        ):
            show("未绑定，等待本人单聊")
            continue
        return {
            "appKey": key,
            "appSecret": secret,
            "robotCode": data.get("robotCode") or key,
            "userId": user,
            "reportBase": "",
        }


def pair(key, secret, label):
    delay = 2
    while True:
        label.config(text="正在连接钉钉…")
        label.update()
        try:
            ws = connect(key, secret)
            try:
                status("stream connected")
                return listen(ws, key, secret, label)
            finally:
                ws.close()
        except (OSError, websocket.WebSocketException, httpx.TransportError) as error:
            status("reconnect " + type(error).__name__)
            label.config(text=f"网络连接中断，{delay} 秒后自动重连")
            for _ in range(delay * 5):
                label.update()
                time.sleep(0.2)
            delay = min(delay * 2, 30)


def run():
    root = Tk()

    root.title(TITLE)
    root.attributes("-topmost", True)
    label = Label(
        root, text="等待连接钉钉…", padx=24, pady=30, font=("Microsoft YaHei", 12)
    )
    label.pack()
    root.update()
    root.lift()
    key = simpledialog.askstring(
        TITLE, "请输入钉钉应用的 Client ID（AppKey）", parent=root
    )
    if not key or not key.strip():
        return
    key = key.strip()
    secret = simpledialog.askstring(
        TITLE,
        "在钉钉「凭证与基础信息」复制 Client Secret，粘贴到这里。\n不要发到聊天。配对成功后会加密保存并发送一条测试通知。",
        show="*",
        parent=root,
    )
    if not secret:
        return
    try:
        status("connecting")
        cfg = pair(key, secret.strip(), label)
        status("matched")
        label.config(text="正在验证个人通知…")
        root.update()
        if not asyncio.run(send_test(cfg)):
            raise RuntimeError()
        tmp = ding.CONFIG.with_suffix(".pairing")
        tmp.write_bytes(ding.protect(json.dumps(cfg).encode()))
        tmp.replace(ding.CONFIG)
    except TclError:
        return
    except (
        RuntimeError,
        ValueError,
        OSError,
        KeyError,
        httpx.HTTPError,
        websocket.WebSocketException,
    ) as exc:
        status(
            type(exc).__name__
            + (
                str(exc.response.status_code)
                if isinstance(exc, httpx.HTTPStatusError)
                else ""
            )
        )
        messagebox.showerror(
            TITLE, "配对未完成，配置未替换。" + type(exc).__name__, parent=root
        )
        return
    status("accepted and saved")
    messagebox.showinfo(TITLE, "钉钉已受理测试消息，个人通知已加密保存。", parent=root)


if __name__ == "__main__":
    run()
