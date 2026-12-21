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


class Point(BaseModel):
    tag_id: int = Field(gt=0)
    video_time: int = Field(ge=0)
    duration_start: int = Field(ge=0)
    duration_end: int = Field(ge=0)


class ViewHighlight(BaseModel):
    environment_id: int
    recording_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    highlight_id: int | None = Field(None, gt=0)
    highlight_name: str = ""
    video_id: int | None = Field(None, gt=0)
    recording_tags_id: int | None = Field(None, gt=0)


class HighlightIn(BaseModel):
    reuse_point: bool = False
    environment_id: int
    allow_write: bool = False
    extra_points: list[Point] | None = Field(None, max_length=20)
    existing_tag: int | None = Field(None, gt=0)
    recording_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$", max_length=255)
    highlight_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    perspective_type: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = "normal_algo"
    tag_id: int = Field(gt=0)
    recording_tag_panels_id: int = Field(gt=0)
    video_time: int = Field(ge=0)
    duration_start: int = Field(ge=0)
    duration_end: int = Field(ge=0)


from app import links


class PanelPoint(BaseModel):
    environment_id: int
    allow_write: bool = False
    recording_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$", max_length=255)
    panel: int = Field(0, ge=0)
    account_panel: int = Field(0, ge=0)
    tag: int = Field(0, ge=0)
    second: int = Field(14, ge=0)


def register(app, track, get_environment, ensure_token, scenario_request, db=None):
    @app.get("/api/scenarios/account-panels")
    async def account_panels(environment_id: int):
        env = get_environment(environment_id)
        token = (await ensure_token(environment_id))["token"]
        headers = {**env["headers"], "Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(timeout=15) as client:
            res = await scenario_request(client, "GET", env["base_url"].rstrip("/") + "/develop/tag-panels/options", headers)
        rows = ((res.get("json") or {}).get("data") or {}).get("tag_panels")
        if res["status"] != "passed" or not isinstance(rows, list):
            raise HTTPException(502, "查询账号面板失败")
        return [{"id": r["id"], "name": r.get("name")} for r in rows if r.get("id")]

    @app.post("/api/scenarios/panel-point/run")
    @track("panel-point")
    async def panel_point(payload: PanelPoint):
        if not payload.allow_write or (payload.panel and payload.account_panel):
            raise HTTPException(403, "请确认录像和面板后执行")
        env = get_environment(payload.environment_id)
        token = (await ensure_token(payload.environment_id))["token"]
        headers = {**env["headers"], "Authorization": f"Bearer {token}"}
        root = "/develop/recordings/" + payload.recording_id
        steps = []

        async def send(name, suffix, body=None):
            method = "GET" if body is None else "POST"
            path = root + suffix
            res = await scenario_request(client, method, env["base_url"].rstrip("/") + path, headers, body=body)
            data = res.pop("json", None)
            res.pop("response", None)
            steps.append(dict(res, name=name, method=method, path=path))
            return data.get("data") if res["status"] == "passed" and isinstance(data, dict) else None

        def fail(reason):
            steps[-1].update(status="failed", error=reason, name=reason)
            return dict(status="failed", message=reason, steps=steps)

        async with httpx.AsyncClient(timeout=20) as client:
            rows = await send("查询录像面板", "/tag-panels")
            if not isinstance(rows, list):
                return fail("查询录像面板失败")
            if payload.panel:
                panel = next((r for r in rows if r.get("recording_tag_panels_id") == payload.panel), None)
            elif payload.account_panel:
                panel = next((r for r in rows if r.get("tag_panels_id") == payload.account_panel), None)
            else:
                panel = next((r for r in rows if r.get("tags")), None)
            if not panel and not payload.panel:
                body = {"tag_panel_id": payload.account_panel} if payload.account_panel else {}
                bound = await send("添加录像面板", "/tag-panels", body)
                if (not isinstance(bound, dict) or str(bound.get("recording_id")) != payload.recording_id
                        or not bound.get("recording_tag_panels_id")
                        or payload.account_panel and bound.get("tag_panel_id") != payload.account_panel):
                    return fail("添加面板失败或关联不匹配")
                rows = await send("复查录像面板", "/tag-panels")
                panel = next((r for r in rows if r.get("recording_tag_panels_id") == bound["recording_tag_panels_id"]
                              and r.get("tag_panels_id") == bound.get("tag_panel_id")), None) if isinstance(rows, list) else None
            tags = (panel or {}).get("tags") or []
            tag = next((t.get("tags_id") for t in tags if not payload.tag or t.get("tags_id") == payload.tag), None)
            if not tag:
                return fail("面板没有匹配标签，请刷新后选择其他面板")
            panel_id = panel["recording_tag_panels_id"]
            point = await send("录像打点", "/tags", dict(tag_id=tag, video_time=payload.second,
                               recording_tag_panels_id=panel_id, duration_start=5, duration_end=5))
            if not isinstance(point, dict) or str(point.get("recording_id")) != payload.recording_id or not point.get("recording_tags_id"):
                return fail("打点失败或录像不匹配")
            rows = await send("复查打点", "/tags")
            key = point["recording_tags_id"]
            if not isinstance(rows, list) or not any(r.get("recording_tags_id") == key for r in rows):
                return fail("未查到本轮打点")
            return dict(status="passed", message="录像面板和打点已核对", steps=steps,
                        linked=dict(recording_tags_id=key, panel=panel_id, tag=tag))

    @app.post("/api/scenarios/view-highlight/run")
    @track("view-highlight")
    async def view_highlight(payload: ViewHighlight):
        env = get_environment(payload.environment_id)
        base = env["base_url"].rstrip("/")
        auth = await ensure_token(payload.environment_id)
        token = auth["token"]
        owner = links.scope(payload.environment_id, env, auth) if db and auth.get("username") else None
        headers = {**env["headers"], "Authorization": f"Bearer {token}", "Accept-Language": "zh_CN"}
        steps = []

        async def get(title, path, params=None):
            step = await scenario_request(client, "GET", base + path, headers, params=params)
            parsed = step.pop("json", None)
            step.pop("response", None)
            step.update(name=title, method="GET", path=path)
            steps.append(step)
            return parsed.get("data") if step["status"] == "passed" else None

        def fail(message):
            steps[-1].update(status="failed", error=message)
            return dict(status="failed", message=message, steps=steps)

        async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
            listing = await get("查询集锦列表", CREATE_PATH, {"page_num": 1, "page_size": 20})
            if not isinstance(listing, dict) or not isinstance(listing.get("result"), list):
                return fail("集锦列表查询失败")
            hid = payload.highlight_id
            if not hid:
                ids = [r.get("highlights_id") for r in listing["result"]
                       if payload.highlight_name and r.get("highlights_name") == payload.highlight_name]
                if len(ids) != 1 or type(ids[0]) is not int or ids[0] <= 0:
                    return fail("首页未找到唯一同名集锦，请等待剪辑完成或填写集锦 ID")
                hid = ids[0]
            detail = await get("查询集锦详情", f"{CREATE_PATH}/{hid}")
            if not isinstance(detail, dict) or detail.get("highlights_id") != hid:
                return fail("集锦 ID 不一致或详情查询失败")
            videos = [v for v in detail.get("videos") or []
                      if str(v.get("recording_id")) == payload.recording_id
                      and (not payload.video_id or v.get("highlight_videos_id") == payload.video_id)
                      and (not payload.recording_tags_id or v.get("recording_tags_id") == payload.recording_tags_id)]
            if len(videos) != 1:
                return fail("未匹配到唯一片段，请核对录像、打点、视频 ID 或等待剪辑完成")
            vid = videos[0].get("highlight_videos_id")
            tag = videos[0].get("recording_tags_id")
            if type(vid) is not int or vid <= 0 or type(tag) is not int or tag <= 0:
                return fail("片段缺少有效的视频或打点 ID")
            video = await get("核对集锦视频", f"/develop/highlight-videos/{vid}")
            if (not isinstance(video, dict) or video.get("highlight_videos_id") != vid
                    or video.get("highlights_id") != hid or video.get("recording_tags_id") != tag
                    or str(video.get("recording_id")) != payload.recording_id):
                return fail("视频与集锦、录像或打点不匹配")
            if owner:
                links.pending_clip(db, owner, payload.recording_id, tag, detail.get("highlights_name") or payload.highlight_name, hid)
            return dict(status="passed", highlight_id=hid, message=f"关联核对通过，集锦 {hid}，视频 {vid}，打点 {tag}", steps=steps)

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
        auth = await ensure_token(payload.environment_id)
        token = auth["token"]
        owner = links.scope(payload.environment_id, env, auth) if db and auth.get("username") else None
        headers = {**env["headers"], "Authorization": f"Bearer {token}"}
        steps, linked = [], {"recording_id": payload.recording_id}
        name = payload.highlight_name

        async def send(title, path, body=None, method="POST"):
            path = path.replace("{{recording_id}}", payload.recording_id)
            result = await scenario_request(client, method, base + path, headers, body=body)
            parsed = result.pop("json", None)
            result.update(name=title, method=method, path=path)
            if method == "GET":
                result.pop("response", None)
            steps.append(result)
            if result["status"] != "passed" or not isinstance(parsed, dict) or parsed.get("code") != 200:
                return None
            data = parsed.get("data")
            return data if isinstance(data, dict) or (method == "GET" and isinstance(data, list)) else None

        def fail(reason):
            steps[-1].update(status="failed", error=reason)
            return {"status": "failed", "message": reason + "。请核查已执行步骤，避免重复提交。",
                    "steps": steps, "linked": linked}

        async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
            if payload.extra_points is not None:
                points = [payload.model_dump(include=set(TAG_FIELDS)), *[
                    dict(p.model_dump(), recording_tag_panels_id=payload.recording_tag_panels_id)
                    for p in payload.extra_points]]
                root = "/develop/recordings/" + payload.recording_id
                panels = await send("核对录像标签面板", root + "/tag-panels", method="GET")
                panel = next((p for p in panels if p.get("recording_tag_panels_id") == payload.recording_tag_panels_id), None) if isinstance(panels, list) else None
                if not panel or any(p["tag_id"] not in {t["tags_id"] for t in panel.get("tags", [])}
                                    or not (p["duration_start"] or p["duration_end"]) for p in points):
                    return fail("请核对当前录像的面板、标签 ID 和截取时长")
                clips = []

                def add(row):
                    if not isinstance(row, dict) or str(row.get("recording_id")) != payload.recording_id:
                        return False
                    key, start, end = (row.get(k) for k in ("recording_tags_id", "clip_start_time", "clip_end_time"))
                    if (type(key) is not int or key <= 0 or type(start) not in (int, float)
                            or type(end) not in (int, float) or not 0 <= start < end
                            or any(c["recording_tags_id"] == key for c in clips)):
                        return False
                    clips.append(dict(recording_tags_id=key, highlight_clip_start_time=start, highlight_clip_end_time=end))
                    return True

                if payload.existing_tag:
                    rows = await send("核对已有打点", TAG_PATH, method="GET")
                    if not isinstance(rows, list) or not add(next((r for r in rows if r.get("recording_tags_id") == payload.existing_tag), None)):
                        return fail("已有打点不属于当前录像，请修改或清空")
                if payload.reuse_point and not clips:
                    return fail("缺少本轮打点")
                for i, point in enumerate([] if payload.reuse_point else points, 1):
                    if not add(await send(f"录像打点 {i}", TAG_PATH, point)):
                        return fail("打点返回的录像、打点 ID 或时间区间无效")
                    rows = await send(f"复查打点 {i}", TAG_PATH, method="GET")
                    if not isinstance(rows, list) or not any(r.get("recording_tags_id") == clips[-1]["recording_tags_id"] for r in rows):
                        return fail("打点列表中未找到新建打点")
                if payload.existing_tag and not payload.reuse_point:
                    clips[0], clips[1] = clips[1], clips[0]
                linked.update(recording_tags_id=clips[0]["recording_tags_id"], clips=clips,
                              clip_start_time=clips[0]["highlight_clip_start_time"],
                              clip_end_time=clips[0]["highlight_clip_end_time"])
                task = await send("下发集锦剪辑任务", CLIP_PATH, dict(highlight_name=name, highlight_id=None,
                                  perspective_type=payload.perspective_type, tags=clips))
                if (not task or not task.get("task_id") or task.get("tags_count") != len(clips)
                        or str(task.get("recording_id")) != payload.recording_id):
                    return fail("任务、录像或打点数量未确认")
                linked.update(task_id=task["task_id"], highlight_id=task.get("highlight_id"))
                if owner:
                    if linked["highlight_id"]:
                        links.remember(db, owner, "delete-highlight", linked["highlight_id"], name)
                    else:
                        links.pending_clip(db, owner, payload.recording_id, linked["recording_tags_id"], name)
                return dict(status="passed", message="任务已下发，处理完成后请查看打点集锦", steps=steps, linked=linked)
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
            if owner:
                links.remember(db, owner, "delete-highlight", highlight_id, name)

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
