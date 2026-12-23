"""Run only the deployed revision. Support a one-off, offline commissioning check."""
import json
import os
from pathlib import Path
import runpy

site = Path(__file__).resolve().parent
if (site.parent / "verify-only").exists():
    from app import main
    from app.smoke_files import pdf, xlsx

    sample = dict(rows=[[1, "离线自检", "通过", 1, ""]], times=[""], number=os.environ["BUILD_NUMBER"],
                  meta="仅检查文件生成", status="通过", incomplete=False, steps=[])
    assert pdf(sample).startswith(b"%PDF") and xlsx(sample).startswith(b"PK")
    Path("report.html").write_text('<meta charset="utf-8">云端离线自检通过，未调用业务接口。')
    Path("summary.json").write_text(json.dumps(dict(offline=True, scenarios=len(main.smoke_batch.PLAN))))
else:
    runpy.run_path(str(site / "JenkinsDemo/run_smoke.py"), run_name="__main__")
