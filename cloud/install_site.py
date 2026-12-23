"""Apply only to a fresh Linux release, never to the local Windows checkout."""
from pathlib import Path

site = Path("/srv/megashot/site")


def replace(name, old, new):
    path = site / name
    text = path.read_text()
    assert text.count(old) == 1, name
    path.write_text(text.replace(old, new))


replace("web/index.html", "接口自动化</span>", "云端平台</span>")
replace("web/assets/platform.js", 'e.kind === "prod" && e.base_url === "https://z.megashot.cn"',
        'e.kind === "test" && e.base_url === "https://z.megashot.cn:9022"')
replace("web/index.html", '<button id="accountNav"', '''<button class="nav" id="cloudSmoke" onclick="cloudSmokeRun()">云端冒烟 · 9022</button>
        <button id="accountNav"''')
replace("web/index.html", "</body>", """<script>
async function cloudSmokeRun(){
  if(document.getElementById('environmentId').value !== '2') return alert('请先切换到测试环境');
  if(!confirm('在云端 Jenkins 对 9022 执行全量冒烟？会创建订单、消费凭证、尝试清理本轮数据，历史录像可能保留打点。')) return;
  const btn=document.getElementById('cloudSmoke');
  btn.disabled=true;
  try{
    const r=await fetch('/cloud/smoke',{method:'POST',headers:{'X-Cloud-Action':'9022'}});
    alert((await r.json()).detail);
  }catch(e){alert('提交状态未知，请先核对云端构建，避免重复执行');}
  finally{btn.disabled=false;}
}
</script></body>""")
replace("app/smoke_files.py", "str(fonts / filename)", '"/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"')
replace("app/smoke_files.py", "def xlsx(report, preview=None):", """def xlsx(report, preview=None):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    book = Workbook()
    book.remove(book.active)
    details = []
    for title, headers, rows in [
        ("场景结果", "序号 场景 状态 耗时ms 原因", report["rows"]),
        ("接口步骤", "序号 场景 步骤号 步骤 状态 HTTP 业务码 耗时ms 接口 请求参数 响应正文 请求时间 请求标识", report["steps"]),
        ("长报文", "场景序号 步骤号 字段 分段 内容", details)]:
        sheet = book.create_sheet(title)
        sheet.append(headers.split())
        sheet.freeze_panes = "B2"
        sheet.sheet_format.defaultColWidth = 24
        for row in rows:
            values = []
            for i, value in enumerate(row):
                if isinstance(value, str):
                    value = ILLEGAL_CHARACTERS_RE.sub("", value)
                    if title == "接口步骤" and i in (9,10) and len(value)>500:
                        start = len(details)+2
                        for offset in range(0,len(value),500):
                            details.append([row[0], row[2], headers.split()[i], offset//500+1, value[offset:offset+500]])
                        value = f"见长报文第 {start} 至 {len(details)+1} 行"
                    if value.startswith(("=", "+", "-", "@")):
                        value = "'" + value
                values.append(value)
            sheet.append(values)
        sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def windows_xlsx(report, preview=None):""")
replace("app/dingtalk.py", 'Path.home() / ".megashot-dingtalk.dat"', 'Path("/srv/megashot/dingtalk.json")')
replace("app/dingtalk.py", "json.loads(protect(CONFIG.read_bytes(), decrypt=True))", "json.loads(CONFIG.read_bytes())")
