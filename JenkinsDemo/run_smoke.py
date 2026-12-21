"""Trusted local runner for Jenkins. Only test environment GET scenarios."""
import asyncio, json, os, re, shutil, sys, time, uuid
from pathlib import Path
from fastapi import BackgroundTasks

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from app import main, smoke_reports as reports, ordinary

async def run():
    sha = os.environ['REVISION']
    if not re.fullmatch('[0-9a-f]{40}', sha):
        raise ValueError('Expected a full commit SHA')
    env_id = 2
    if main.get_environment(env_id)['kind'] != 'test' or main.get_environment(env_id)['base_url'] != 'https://z.megashot.cn:9022':
        raise RuntimeError('Wrong test environment')
    started = time.time()
    error = ''
    try:
        result = await main.track_smoke.handlers['page-query'](ordinary.Query(environment_id=env_id))
    except Exception as exc:
        error = '查询未完成，请核对测试账号或网络 ' + type(exc).__name__
        result = {'status':'error','steps':[]}
    steps = result['steps']
    passed = sum(s['status']=='passed' for s in steps)
    ok = bool(steps) and passed == len(steps) and result['status']=='passed'
    run_id = uuid.uuid4().hex
    reports.save_run(main.DB_PATH,env_id,'page-query',result,started,error,run_id)
    tasks = BackgroundTasks()
    report = main.track_smoke.create_report(reports.Selection(environment_id=env_id,run_ids=[run_id]),tasks)
    label = f"Jenkins #{os.environ.get('BUILD_NUMBER','local')} · {sha[:10]} · 接口通过 {passed}/{len(steps)}"
    with reports.connect(main.DB_PATH) as db:
        db.execute("UPDATE test_reports SET category=? WHERE id=?", (label,report['id']))
    await tasks()
    folder = reports.report_directory(main.DB_PATH,report['id'])
    shutil.copyfile(folder/'report.html','report.html')
    summary = dict(commit=sha,passed=passed,total=len(steps),success=ok,report='http://127.0.0.1:8000'+report['url'])
    Path('summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(json.dumps(summary))
    return 0 if ok else 1

if __name__=='__main__':
    raise SystemExit(asyncio.run(run()))
