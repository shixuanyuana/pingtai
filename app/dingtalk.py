"""Send a single sanitized Jenkins summary to one DingTalk user."""
import ctypes
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

CONFIG = Path.home() / ".megashot-dingtalk.dat"
API = "https://api.dingtalk.com/v1.0"


def protect(data, decrypt=False):
    """Use Windows DPAPI under the Jenkins user's identity."""
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    buf = ctypes.create_string_buffer(data)
    source, target = Blob(len(data), ctypes.addressof(buf)), Blob()
    api = ctypes.windll.crypt32
    operation = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.data))


def message(summary, report_base=""):
    from app.smoke_reports import SCENARIOS

    number = os.getenv("BUILD_NUMBER", "")
    number = number if number.isdigit() else "本地"
    sha = os.getenv("REVISION", "")
    version = sha[:10] if re.fullmatch("[0-9a-f]{40}", sha) else "未知"
    state = "中断" if not summary else "通过" if summary["success"] else "未通过"
    lines = [f"赛事云导播 · 冒烟测试{state}", f"测试环境 | Jenkins #{number} | 版本 {version}"]
    if not summary:
        lines.append("本轮未生成完整报告，请检查构建日志及遗留资源。")
    else:
        lines.append("通过 {passed}/{total}，失败 {failed}，异常 {errors}，跳过 {skipped}".format(**summary))
        if summary["incomplete"]:
            lines.append("结果与场景计划不一致，请核对执行顺序和缺失项。")
        for key, title in (("failed", "失败"), ("error", "异常"), ("skipped", "跳过")):
            names = [s["name"] for s in summary["scenarios"]
                     if s["status"] == key and s["name"] in SCENARIOS.values()]
            if names:
                lines.append(title + "场景：" + "、".join(names))
        path = urlsplit(summary["report"]).path
        if (re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", report_base)
                and urlsplit(report_base).hostname not in ("localhost", "127.0.0.1")
                and re.fullmatch(r"/reports/[A-Za-z0-9_-]+", path)):
            lines.append("完整报告 " + report_base + path)
    return "\n".join(lines)


async def send(client, cfg, text):
    user = cfg.get("userId")
    if ("webhook" in cfg or "openConversationId" in cfg or "userIds" in cfg
            or not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_.@-]{1,128}", user)):
        raise ValueError("Only one personal DingTalk userId is allowed")
    auth = await client.post(API + "/oauth2/accessToken",
                             json={"appKey": cfg["appKey"], "appSecret": cfg["appSecret"]})
    auth.raise_for_status()
    response = await client.post(API + "/robot/oToMessages/batchSend",
        headers={"x-acs-dingtalk-access-token": auth.json()["accessToken"]},
        json={"robotCode": cfg["robotCode"], "userIds": [user],
              "msgKey": "sampleText", "msgParam": json.dumps({"content": text}, ensure_ascii=False)})
    if not response.is_success:
        return False
    result = response.json()
    return bool(result.get("processQueryKey")) and not (
        result.get("invalidStaffIdList") or result.get("flowControlledStaffIdList"))


async def notify(summary):
    if not CONFIG.is_file():
        print("DingTalk not configured; skipping personal notification.")
        return
    cfg = json.loads(protect(CONFIG.read_bytes(), decrypt=True))
    text = message(summary, cfg.get("reportBase", "").rstrip("/"))
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        ok = await send(client, cfg, text)
    print("DingTalk accepted notification." if ok else "DingTalk rejected notification.")


def configure():
    from tkinter import Tk, messagebox, simpledialog
    root = Tk()
    root.withdraw()
    title = "Jenkins · 钉钉个人通知"
    cfg = {}
    for field in ("appKey", "appSecret", "robotCode", "userId"):
        prompt = "本人在当前组织的 userId（仅填一个）" if field == "userId" else field
        value = simpledialog.askstring(title, prompt, show="*" if field == "appSecret" else "")
        if value is None:
            return
        cfg[field] = value.strip()
        if not cfg[field]:
            return messagebox.showerror(title, "必填项为空，未保存。")
    if not re.fullmatch(r"[A-Za-z0-9_.@-]{1,128}", cfg["userId"]):
        return messagebox.showerror(title, "请只填写本人的一个 userId，未保存。")
    base = simpledialog.askstring(title, "本人可访问的平台 HTTPS 根地址（可留空，仅发摘要）")
    if base is None:
        return
    cfg["reportBase"] = base.strip().rstrip("/")
    if cfg["reportBase"] and not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?", cfg["reportBase"]):
        return messagebox.showerror(title, "地址应为 HTTPS 域名，可带端口。未保存。")
    if messagebox.askyesno(title, f"请确认 {cfg['userId']} 是你本人。保存后每次构建只发给该账号，本次不发消息。" ):
        CONFIG.write_bytes(protect(json.dumps(cfg).encode()))
        messagebox.showinfo(title, "配置已加密保存，下次构建生效。")


if __name__ == "__main__":
    configure()
