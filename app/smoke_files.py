"""Readable Jenkins attachments built from the smoke export."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

LABEL = {"passed": "通过", "failed": "失败", "error": "异常", "skipped": "跳过"}
COLORS = {"通过": "#087566", "失败": "#BC333D", "异常": "#813C93", "跳过": "#99600A"}
NAVY = "#152F50"


# Older reports saved only the operation title. Do not infer payload values or IDs.
LEGACY = {
    "创建预约订单": "POST /develop/reservation-orders",
    "按场地查询设备": "GET /develop/devices/by-store",
    "预览录像价格": "GET /develop/recordings/price-preview",
    "下发集锦剪辑任务": "POST /develop/recordings/{recording_id}/tags/add-to-highlight",
    "录像打点": "POST /develop/recordings/{recording_id}/tags",
    "复查打点": "GET /develop/recordings/{recording_id}/tags",
    "核对已有打点": "GET /develop/recordings/{recording_id}/tags",
    "查询录像面板": "GET /develop/recordings/{recording_id}/tag-panels",
    "核对录像标签面板": "GET /develop/recordings/{recording_id}/tag-panels",
    "添加球馆": "POST /develop/shops",
    "添加子场地": "POST /develop/stores",
    "创建设备并关联场地": "POST /develop/devices",
    "删除本次创建的设备": "DELETE /develop/devices",
    "删除场地": "DELETE /develop/stores",
    "删除球馆": "DELETE /develop/shops",
}


HISTORICAL_FIELDS = {
    "创建预约订单": "JSON 字段（代码映射，值未记录） store_id, start_time, end_time, payment_type, voucher_code, is_clound, is_overseas, auto_clip_enable, auto_device_config, auto_server_config, is_resolution, is_multiple, is_data_analysis, is_director, obs_record_enable",
    "预览录像价格": "Query 字段（代码映射，值未记录） store_id, start_time, end_time, voucher_code, bitrate, data_analysis_enable, payment_type",
    "下发集锦剪辑任务": "JSON 字段（代码映射，值未记录） highlight_name, highlight_id, perspective_type, tags[].recording_tags_id, tags[].highlight_clip_start_time, tags[].highlight_clip_end_time",
}


def diagnostic(step):
    api = step.get("api") or {}
    if api:
        api = {"响应正文": api.get("响应摘要", "未记录"), **api}
        return [
            api.get(k, "未记录")
            for k in ("接口", "请求参数", "响应正文", "请求时间", "请求标识")
        ]
    title = step["name"]
    path = title.partition(" · ")[0] if " /develop/" in title else LEGACY.get(title)
    source = "（代码映射）" if title in LEGACY else ""
    code = step.get("business_code")
    return [
        (path or "历史未记录") + source,
        HISTORICAL_FIELDS.get(title, "历史未记录"),
        f"code = {code}，原始响应未记录" if code is not None else "历史未记录",
        "历史未记录",
        "历史未记录",
    ]


def read_report(archive, summary, number):
    with ZipFile(archive) as bundle:
        data = json.loads(bundle.read("results.json"))
    rows = []
    steps = []
    for i, r in enumerate(data["results"], 1):
        info = r["request_response"]
        rows.append(
            [i, r["name"], LABEL[r["status"]], r["duration_ms"], r.get("reason") or ""]
        )
        for j, s in enumerate(info["步骤"], 1):
            steps.append(
                [
                    i,
                    r["name"],
                    j,
                    s["name"],
                    LABEL[s["status"]],
                    s.get("http_status"),
                    s.get("business_code"),
                    s.get("duration_ms"),
                    *diagnostic(s),
                ]
            )
    expected = [(r["name"], LABEL[r["status"]]) for r in summary["scenarios"]]
    if (
        not rows
        or data["id"] != archive.parent.name
        or expected != [(r[1], r[2]) for r in rows]
    ):
        raise ValueError("Inconsistent smoke export")
    stamp = data["results"][0]["request_response"]["执行时间"]
    return dict(
        rows=rows,
        times=[r["request_response"]["执行时间"] for r in data["results"]],
        steps=steps,
        number=number,
        status="通过" if summary["success"] else "未通过",
        meta=f"{data['environment_name']}    {stamp}    版本 {summary['commit'][:10]}",
        incomplete=summary["incomplete"],
    )


def pdf(report):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.colors import HexColor

    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for face, filename in [("ZH", "msyh.ttc"), ("ZHB", "msyhbd.ttc")]:
        pdfmetrics.registerFont(TTFont(face, str(fonts / filename)))
    output = BytesIO()
    c = Canvas(output, pagesize=(596, 842))
    c.setTitle("赛事云导播冒烟测试报告")
    rows = report["rows"]
    rows_time = report["times"]
    counts = Counter(r[2] for r in rows)

    def text(x, y, value, size=10, color=NAVY, bold=False, right=False):
        c.setFont("ZHB" if bold else "ZH", size)
        c.setFillColor(HexColor(color))
        (c.drawRightString if right else c.drawString)(x, 842 - y, str(value))

    def box(y, h, color):
        c.setFillColor(HexColor(color))
        c.rect(28, 842 - y - h, 540, h, stroke=0, fill=1)

    def wrap(value, width):
        line = ""
        for token in re.findall(r"[A-Za-z0-9_.\[\]-]{1,38},?|.", value):
            if pdfmetrics.stringWidth(line + token, "ZH", 9) > width:
                yield line
                line = ""
            line += token if line else token.lstrip()
        if line:
            yield line

    def page():
        box(25, 3, "#275ACE")
        text(28, 60, "赛事云导播冒烟测试", 20, bold=True)
        text(568, 58, "Jenkins #" + report["number"], 14, "#275ACE", True, True)
        text(28, 84, report["meta"], 10, "#506680")
        text(
            568,
            84,
            report["status"],
            11,
            "#087566" if report["status"] == "通过" else "#BC333D",
            True,
            True,
        )
        box(101, 57, "#EFF4FA")
        for idx, (name, n) in enumerate(
            [("场景总数", len(rows))] + [(k, counts[k]) for k in COLORS]
        ):
            x = 42 + idx * 108
            text(x, 120, name, 9, "#506680")
            text(x, 145, n, 17, COLORS.get(name, NAVY), True)
        text(
            28,
            183,
            "场景结果" + ("    本轮记录与计划不一致" if report["incomplete"] else ""),
            12,
            bold=True,
        )
        box(193, 24, NAVY)
        for x, v in [
            (36, "序号"),
            (72, "场景"),
            (185, "结果"),
            (275, "耗时 (ms)"),
            (291, "未通过或跳过的原因"),
        ]:
            text(x, 209, v, 9, "#FFFFFF", True, x == 275)
        box(802, 1, "#DCE5EE")
        text(28, 820, "按执行顺序排列，跳过的场景未完成验证。", 9, "#506680")
        text(568, 820, f"第 {c.getPageNumber()} 页", 9, "#506680", right=True)
        return 217

    y = page()
    for i, name, state, ms, reason in rows:
        lines = list(wrap(reason, 268)) or [""]
        height = max(24, 12 * len(lines) + 8)
        if y + height > 795:
            c.showPage()
            y = page()
        if state != "通过" or i % 2 == 0:
            box(
                y,
                height,
                {"失败": "#FEF1F0", "异常": "#F8EFFB", "跳过": "#FFF8E9"}.get(
                    state, "#F4F7FB"
                ),
            )
        text(36, y + 16, f"{i:02}", 9, "#60738B")
        text(72, y + 16, name, 9.5)
        text(185, y + 16, state, 9.5, COLORS[state], True)
        text(275, y + 16, f"{ms:,}", 9, right=True)
        for j, line in enumerate(lines):
            text(291, y + 16 + 12 * j, line, 9)
        y += height
    failed = [s for s in report["steps"] if s[4] in ("失败", "异常")]

    def details_page():
        c.showPage()
        box(25, 3, "#275ACE")
        text(28, 57, "失败接口排查", 19, bold=True)
        text(568, 57, "Jenkins #" + report["number"], 13, "#275ACE", True, True)
        text(28, 80, report["meta"], 10, "#506680")
        text(
            28,
            102,
            "接口按执行顺序列出。代码映射仅代表路由模板，花括号内为路径参数。",
            9,
            "#506680",
        )
        box(802, 1, "#DCE5EE")
        text(28, 820, "历史未记录表示归档未保存该信息。", 9, "#506680")
        text(568, 820, f"第 {c.getPageNumber()} 页", 9, "#506680", right=True)
        return 122

    y = 800
    for (
        i,
        scene,
        j,
        step,
        state,
        http,
        code,
        ms,
        endpoint,
        req,
        res,
        stamp,
        trace,
    ) in failed:
        info = [
            ("请求接口", endpoint),
            ("请求参数", req),
            ("响应正文", res),
            ("请求时间", stamp),
            ("请求标识", trace),
        ]
        if stamp == "历史未记录":
            info = info[:3] + [("执行时间", rows_time[i - 1] + "（场景开始）")]
        if http and (http < 200 or http >= 300 or code != 200):
            info.append(("预期结果", "HTTP 2xx，业务码 200"))
        lines = []
        for label, value in info:
            if len(value) > 2400:
                value = value[:2400] + "…（完整内容见 Excel）"
            for num, line in enumerate(wrap(value, 455)):
                lines.append(("" if num else label, line))
        if y + 72 + len(lines) * 16 > 793:
            y = details_page()
        box(y, 26, "#EDF3FC")
        text(37, y + 17, f"{i:02}   {scene}    /    {step}", 10, NAVY, True)
        y += 44
        text(
            37,
            y,
            f"{state}     HTTP {http or '无响应'}     业务码 {code if code is not None else '未返回'}     耗时 {ms if ms is not None else '-'} ms",
            10,
            COLORS[state],
            True,
        )
        y += 20
        for label, line in lines:
            if y > 790:
                y = details_page() + 12
            text(37, y, label, 9, "#506680")
            text(100, y, line, 9)
            y += 16
        y += 15
    c.save()
    return output.getvalue()


def xlsx(report, preview=None):
    import _winapi

    runtime = Path(
        os.getenv(
            "SMOKE_NODE_RUNTIME",
            Path.home()
            / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node",
        )
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        _winapi.CreateJunction(
            str(runtime / "node_modules"), str(folder / "node_modules")
        )
        shutil.copyfile(Path(__file__).with_suffix(".mjs"), folder / "build.mjs")
        args = [str(runtime / "bin/node.exe"), "build.mjs"]
        if preview:
            args.append(str(preview))
        subprocess.run(
            args,
            cwd=folder,
            input=json.dumps(report).encode(),
            timeout=90,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        return (folder / "report.xlsx").read_bytes()
