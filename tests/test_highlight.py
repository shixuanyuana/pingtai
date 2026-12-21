import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "test.db")
    main.init_db()
    monkeypatch.setattr(main, "ensure_token", AsyncMock(return_value={"token": "mock"}))
    session = TestClient(main.app)
    yield session
    session.close()


def mock_requests(monkeypatch, *data):
    request = AsyncMock(side_effect=[httpx.Response(200, json={"code": 200, "data": item}) for item in data])
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    return request


TAG = dict(recording_id="00test", recording_tags_id=72, clip_start_time=0, clip_end_time=7)
CREATE = dict(highlights_id=23)
TASK = dict(recording_id="00test", highlight_id=None, task_id="job", tags_count=1)
PAYLOAD = dict(environment_id=1, allow_write=True, recording_id="00test", tag_id=1,
               recording_tag_panels_id=3, video_time=3, duration_start=5, duration_end=5,
               highlight_name="demo")
URL = "/api/scenarios/create-highlight/run"


@pytest.mark.parametrize("choice", [0, 72])
def test_bind_then_reuse_point(client, monkeypatch, choice):
    panel = dict(recording_tag_panels_id=3, tag_panels_id=72, tags=[dict(tags_id=1)])
    binding = dict(recording_id="00test", tag_panel_id=72, recording_tag_panels_id=3)
    request = mock_requests(monkeypatch, [], binding, [panel], TAG, [TAG], [panel], [TAG], TASK)
    result = client.post("/api/scenarios/panel-point/run", json=dict(
        environment_id=1, recording_id="00test", allow_write=True, account_panel=choice)).json()
    assert result["linked"] == dict(panel=3, tag=1, recording_tags_id=72)
    assert request.await_args_list[1].kwargs["json"] == ({"tag_panel_id": 72} if choice else {})
    assert request.await_args_list[3].kwargs["json"]["recording_tag_panels_id"] == 3
    clip = client.post(URL, json=dict(PAYLOAD, extra_points=[], existing_tag=72, reuse_point=True)).json()
    assert clip["status"] == "passed"
    assert request.await_count == 8
    assert request.call_args.kwargs["json"]["tags"][0]["recording_tags_id"] == 72


def test_existing_panel_no_rebind(client, monkeypatch):
    panel = dict(recording_tag_panels_id=3, tag_panels_id=72, tags=[dict(tags_id=1)])
    request = mock_requests(monkeypatch, [panel], TAG, [TAG])
    result = client.post("/api/scenarios/panel-point/run", json=dict(
        environment_id=1, recording_id="00test", allow_write=True, account_panel=72)).json()
    assert result["status"] == "passed"
    assert request.await_count == 3


def test_batch_and_view(client, monkeypatch):
    panel = dict(recording_tag_panels_id=3, tags=[dict(tags_id=1)])
    video = dict(highlight_videos_id=10, recording_id="00test", recording_tags_id=72, highlights_id=23)
    request = mock_requests(monkeypatch, [panel], TAG, [TAG], TASK,
                            {"result": [dict(CREATE, highlights_name="demo")]},
                            dict(CREATE, videos=[video]), video)
    result = client.post(URL, json=dict(PAYLOAD, extra_points=[])).json()
    assert result["status"] == "passed"
    assert request.call_args.kwargs["json"]["highlight_id"] is None
    view = client.post("/api/scenarios/view-highlight/run", json=dict(
        environment_id=1, recording_id="00test", recording_tags_id=72, highlight_name="demo"))
    assert view.json()["status"] == "passed"
    assert request.call_args.args[1].endswith("/highlight-videos/10")
    assert request.await_count == 7


def test_wrong_panel_prevents_writes(client, monkeypatch):
    request = mock_requests(monkeypatch, [])
    assert client.post(URL, json=dict(PAYLOAD, extra_points=[])).json()["status"] == "failed"
    assert request.await_count == 1 and request.call_args.args[0] == "GET"


def test_linked_highlight(client, monkeypatch):
    request = mock_requests(monkeypatch, TAG, CREATE, TASK)
    assert client.post(URL, json=dict(PAYLOAD, allow_write=False)).status_code == 403
    assert client.post(URL, json=dict(PAYLOAD, recording_id="../x")).status_code == 422
    request.assert_not_called()
    result = client.post(URL, json=PAYLOAD).json()
    assert result["status"] == "passed"
    assert result["linked"]["task_id"] == "job"
    tag, create, clip = request.await_args_list
    assert tag.args[1].endswith("/develop/recordings/00test/tags")
    assert tag.kwargs["json"] == {k: PAYLOAD[k] for k in main.highlight.TAG_FIELDS}
    assert create.kwargs["json"] == {"highlights_name": "demo", "groups_ids": []}
    assert clip.args[1].endswith("/develop/recordings/00test/tags/add-to-highlight")
    assert clip.kwargs["json"] == {
        "highlight_id": 23, "highlight_name": "demo", "perspective_type": "normal_algo",
        "tags": [{"recording_tags_id": 72, "highlight_clip_start_time": 0, "highlight_clip_end_time": 7}]}
    run = client.get("/api/smoke-reports?environment_id=1").json()["runs"][0]
    assert run["name"] == "打点创建集锦" and len(run["request_response"]["步骤"]) == 3


@pytest.mark.parametrize("responses", [
    [dict(TAG, recording_id="other")], [dict(TAG, clip_end_time=0)], [TAG, {}],
    [TAG, CREATE, dict(TASK, highlight_id=7)], [TAG, CREATE, dict(TASK, task_id="")],
])
def test_invalid_association_stops(client, monkeypatch, responses):
    request = mock_requests(monkeypatch, *responses)
    result = client.post(URL, json=PAYLOAD).json()
    assert result["status"] == result["steps"][-1]["status"] == "failed"
    assert request.await_count == len(responses)


def test_standalone_highlight_cases(client, monkeypatch):
    main.sync_templates("highlight")
    cases = main.list_cases(category="录像集锦")
    assert len(cases) == 3
    variables = {**PAYLOAD, **TAG, "perspective_type": "normal_algo"}
    with main.db() as conn:
        conn.execute("UPDATE environments SET variables=? WHERE id=1", (json.dumps(variables),))
    request = mock_requests(monkeypatch, {}, {}, {})
    for case in cases:
        assert case["method"] == "POST"
        url = f"/api/cases/{case['id']}/run?environment_id=1"
        assert client.post(url).status_code == 403
        assert client.post(url + "&allow_write=true").json()["status"] == "passed"
    clip = next(c for c in request.await_args_list if c.args[1].endswith("add-to-highlight"))
    assert clip.kwargs["json"]["highlight_id"] is None
