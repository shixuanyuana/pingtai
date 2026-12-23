"""Send a single sanitized Jenkins summary to one DingTalk user."""
import asyncio
import ctypes
import json
import logging
import os
import re
import zipfile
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


async def authenticate(client, cfg):
    user = cfg.get("userId")
    if ("webhook" in cfg or "openConversationId" in cfg or "userIds" in cfg
            or not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_.@-]{1,128}", user)):
        raise ValueError("Only one personal DingTalk userId is allowed")
    auth = await client.post(API + "/oauth2/accessToken",
                             json={"appKey": cfg["appKey"], "appSecret": cfg["appSecret"]})
    auth.raise_for_status()
    return auth.json()["accessToken"]


async def deliver(client, cfg, token, kind, payload):
    response = await client.post(API + "/robot/oToMessages/batchSend",
        headers={"x-acs-dingtalk-access-token": token},
        json={"robotCode": cfg["robotCode"], "userIds": [cfg["userId"]],
              "msgKey": kind, "msgParam": json.dumps(payload, ensure_ascii=False)})
    if not response.is_success:
        code = response.json().get("code", "") if "json" in response.headers.get("content-type", "") else ""
        print("DingTalk send failed", response.status_code, code if re.fullmatch(r"[A-Za-z0-9._-]{1,80}", str(code)) else "")
        return False
    result = response.json()
    return bool(result.get("processQueryKey")) and not (
        result.get("invalidStaffIdList") or result.get("flowControlledStaffIdList"))


async def send(client, cfg, text):
    token = await authenticate(client, cfg)
    return await deliver(client, cfg, token, "sampleText", {"content": text})


def report_archive(summary):
    from app.main import DB_PATH
    from app.reports import report_directory

    url = (summary or {}).get("report") or ""
    match = re.fullmatch(r"http://127[.]0[.]0[.]1:8000/reports/(smoke-[0-9a-f]{32})", url)
    if not match:
        return None
    report_id = match[1]
    archive = report_directory(DB_PATH, report_id) / "report.zip"
    if not archive.is_file() or archive.resolve() != archive or archive.parent.resolve().parent != DB_PATH.resolve().parent / "reports":
        return None
    with zipfile.ZipFile(archive) as bundle:
        if json.loads(bundle.read("results.json"))["id"] != report_id:
            return None
        if not any(n.startswith("allure-results/") and n.endswith("-result.json")
                   for n in bundle.namelist()):
            return None
    return archive


async def send_report(client, cfg, summary):
    archive = report_archive(summary)
    if archive is None:
        print("No matching Allure ZIP for this build.")
        return False
    number = os.getenv("BUILD_NUMBER", "")
    number = number if number.isdigit() else "local"
    from app import smoke_files

    report = smoke_files.read_report(archive, summary, number)
    token = await authenticate(client, cfg)
    accepted = []
    for ext, render in (("pdf", smoke_files.pdf), ("xlsx", smoke_files.xlsx)):
        try:
            content = await asyncio.to_thread(render, report)
            ok = await send_attachment(client, cfg, token, f"Jenkins-{number}.{ext}", content)
        except Exception as error:
            # Do not expose media URLs, payloads or credentials in Jenkins logs.
            print("DingTalk attachment failed", ext, type(error).__name__)
            ok = False
        print("DingTalk", ext, "accepted" if ok else "not sent")
        accepted.append(ok)
    return all(accepted)


async def send_attachment(client, cfg, token, name, content):
    ext = name.rsplit(".", 1)[-1]
    mime = {"pdf": "application/pdf",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[ext]
    # The media endpoint requires a token in its query string. Hide this URL in HTTPX logs.
    logger = logging.getLogger("httpx")

    def hide_upload(record):
        return "/media/upload" not in record.getMessage()

    logger.addFilter(hide_upload)
    try:
        upload = await client.post("https://oapi.dingtalk.com/media/upload",
                params={"access_token": token, "type": "file"},
                files={"media": (name, content, mime)}, timeout=45)
    finally:
        logger.removeFilter(hide_upload)
    data = upload.json()
    if not upload.is_success or not data.get("media_id"):
        print("DingTalk upload failed", upload.status_code, str(data.get("errcode"))[:9])
        return False
    return await deliver(client, cfg, token, "sampleFile",
                         {"mediaId": data["media_id"], "fileName": name, "fileType": ext})


async def notify(summary):
    if not CONFIG.is_file():
        print("DingTalk not configured; skipping personal notification.")
        return
    cfg = json.loads(protect(CONFIG.read_bytes(), decrypt=True))
    text = message(summary, cfg.get("reportBase", "").rstrip("/"))
    if summary and (summary.get("failed") or summary.get("errors")):
        try:
            from app.smoke_files import read_report
            archive = report_archive(summary)
            if archive:
                steps = read_report(archive, summary, "")["steps"]
                failed = [s for s in steps if s[4] in ("失败", "异常")]
                for s in failed[:3]:
                    text += f"\n{s[1]} / {s[3]}\n{s[8]}\nHTTP {s[5] or '无响应'}，业务码 {s[6] if s[6] is not None else '未返回'}"
                    if s[10] and "原始响应未记录" not in s[10]:
                        text += "\n" + s[10][:130] + ("…（见附件）" if len(s[10]) > 130 else "")
        except Exception:
            print("DingTalk diagnostics unavailable. Sending basic summary.")
    async with httpx.AsyncClient(timeout=8, follow_redirects=False, trust_env=False) as client:
        ok = await send(client, cfg, text)
        print("DingTalk accepted notification." if ok else "DingTalk rejected notification.")
        if ok and summary and summary.get("report"):
            await send_report(client, cfg, summary)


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
