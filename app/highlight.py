"""Single API templates and the linked recording-to-highlight workflow."""
from typing import Annotated

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints

TAG_PATH = "/develop/recordings/{{recording_id}}/tags"
CREATE_PATH = "/develop/highlights"
CLIP_PATH = TAG_PATH + "/add-to-highlight"
TAG_FIELDS = ("tag_id", "video_time", "recording_tag_panels_id", "duration_start", "duration_end")


def clip_body(name, highlight_id, tag_id, start, end, perspective):
    return {"perspective_type": perspective, "highlight_name": name, "highlight_id": highlight_id,
            "tags": [{"recording_tags_id": tag_id, "highlight_clip_start_time": start,
                      "highlight_clip_end_time": end}]}


def templates(core_case):
    return [
        core_case("录像打点", "POST", TAG_PATH, body={k: "{{" + k + "}}" for k in TAG_FIELDS}),
        core_case("创建集锦", "POST", CREATE_PATH, body={"highlights_name": "{{highlight_name}}", "groups_ids": []}),
        core_case("下发集锦剪辑任务", "POST", CLIP_PATH, body=clip_body(
            "{{highlight_name}}", "{{highlight_id}}", "{{recording_tags_id}}",
            "{{clip_start_time}}", "{{clip_end_time}}", "{{perspective_type}}")),
    ]


class HighlightIn(BaseModel):
    environment_id: int
    allow_write: bool = False
    recording_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$", max_length=255)
    highlight_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    perspective_type: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = "normal_algo"
    tag_id: int = Field(gt=0)
    recording_tag_panels_id: int = Field(gt=0)
    video_time: int = Field(ge=0)
    duration_start: int = Field(ge=0)
    duration_end: int = Field(ge=0)


def register(app, track, get_environment, ensure_token, scenario_request):
    @app.post("/api/scenarios/create-highlight/run")
    @track("create-highlight")
    async def create_highlight(payload: HighlightIn):
        if not payload.allow_write:
            raise HTTPException(403, "请确认打点、创建集锦并下发剪辑任务")
        if not (payload.duration_start or payload.duration_end):
            raise HTTPException(422, "片段时长必须大于零")
        env = get_environment(payload.environment_id)
        base = env["base_url"].rstrip("/")
        if not base.startswith(("https://", "http://")):
            raise HTTPException(422, "请先配置当前环境的 Base URL")
        token = (await ensure_token(payload.environment_id))["token"]
        headers = {**env["headers"], "Authorization": f"Bearer {token}"}
        steps, linked = [], {"recording_id": payload.recording_id}
        name = payload.highlight_name

        async def send(title, path, body):
            path = path.replace("{{recording_id}}", payload.recording_id)
            result = await scenario_request(client, "POST", base + path, headers, body=body)
            parsed = result.pop("json", None)
            result.update(name=title, method="POST", path=path)
            steps.append(result)
            if result["status"] != "passed" or not isinstance(parsed, dict) or parsed.get("code") != 200:
                return None
            data = parsed.get("data")
            return data if isinstance(data, dict) else None

        def fail(reason):
            steps[-1].update(status="failed", error=reason)
            return {"status": "failed", "message": reason + "。请核查已执行步骤，避免重复提交。",
                    "steps": steps, "linked": linked}

        async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
            tag = await send("录像打点", TAG_PATH, payload.model_dump(include=set(TAG_FIELDS)))
            if not tag or str(tag.get("recording_id")) != payload.recording_id:
                return fail("打点失败或录像 ID 不一致")
            tag_id = tag.get("recording_tags_id")
            start, end = tag.get("clip_start_time"), tag.get("clip_end_time")
            if (type(tag_id) is not int or tag_id <= 0 or type(start) not in (int, float)
                    or type(end) not in (int, float) or not 0 <= start < end):
                return fail("缺少有效打点 ID 或片段区间")
            linked.update(recording_tags_id=tag_id, clip_start_time=start, clip_end_time=end)

            created = await send("创建集锦", CREATE_PATH, {"highlights_name": name, "groups_ids": []})
            highlight_id = created.get("highlights_id") if created else None
            if type(highlight_id) is not int or highlight_id <= 0:
                return fail("创建集锦失败或未返回有效集锦 ID")
            linked["highlight_id"] = highlight_id

            task = await send("下发剪辑任务", CLIP_PATH, clip_body(
                name, highlight_id, tag_id, start, end, payload.perspective_type))
            if (not task or str(task.get("recording_id")) != payload.recording_id
                    or task.get("highlight_id") not in (None, highlight_id)
                    or task.get("tags_count", 1) != 1 or not isinstance(task.get("task_id"), str)
                    or not task["task_id"].strip()):
                return fail("未确认剪辑任务 ID、录像或集锦关联")
            linked["task_id"] = task["task_id"]
            message = "剪辑任务已下发，视频处理尚未确认完成。"
            if task.get("highlight_id") is None:
                message += "服务端未回传集锦 ID，请在处理后核对归属。"
            return {"status": "passed", "message": message, "steps": steps, "linked": linked}
