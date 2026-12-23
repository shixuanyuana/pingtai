"""Cloud-only entry point, served over the owner's loopback tunnel."""
from pathlib import Path
from fastapi import Request, HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from app.main import app, token_status, get_environment

root = Path("/srv/megashot")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def origin_check(request, call_next):
    origin = request.headers.get("origin")
    if origin and origin != "http://" + request.headers.get("host", ""):
        from fastapi.responses import Response
        return Response(status_code=403)
    return await call_next(request)


@app.post("/cloud/smoke")
def trigger(request: Request):
    if request.headers.get("x-cloud-action") != "9022":
        raise HTTPException(403, "请从云端平台发起")
    env = get_environment(2)
    if env["kind"] != "test" or env["base_url"] != "https://z.megashot.cn:9022":
        raise HTTPException(409, "测试环境地址不匹配")
    status = token_status(2)
    if not status["auto_refresh"]:
        raise HTTPException(409, "请先保存测试环境默认账号并退出临时登录")
    if (root / "busy").exists():
        raise HTTPException(409, "已有构建运行")
    try:
        (root / "request").touch(exist_ok=False)
    except FileExistsError:
        raise HTTPException(409, "已有请求排队")
    return {"detail": "已提交云端队列，请在测试环境的冒烟报告查看结果。"}
