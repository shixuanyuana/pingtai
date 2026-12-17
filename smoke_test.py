from app.main import (
    import_match_templates,
    import_order_templates,
    import_reservation_templates,
    index,
    init_db,
    sync_templates,
    list_cases,
    list_environments,
    create_live_scenario_definition,
    create_recording_scenario_definition,
)


def main() -> None:
    init_db()
    assert len(import_reservation_templates()) == 8
    assert len(import_match_templates()) == 13
    assert len(import_order_templates()) == 9
    assert len(sync_templates("video_order")) == 3
    for group, resource, key, edit_method in [
        ("shop", "shops", "shop_id", "PUT"),
        ("store", "stores", "store_id", "PUT"),
        ("device", "devices", "device_id", "POST"),
    ]:
        create, edit, delete = sync_templates(group)
        path = "/develop/" + resource
        assert (create["method"], create["path"]) == ("POST", path)
        assert (edit["method"], edit["path"]) == (edit_method, path + "/{{" + key + "}}")
        assert (delete["method"], delete["path"]) == ("DELETE", path)
    assert str(index().path).endswith(("web\\index.html", "web/index.html"))
    assert {item["kind"] for item in list_environments()} >= {"test", "prod"}
    cases = list_cases(module="直播管理")
    counts = {
        category: len([item for item in cases if item["category"] == category])
        for category in ("直播预约", "直播列表", "直播订单")
    }
    assert counts["直播预约"] >= 7
    assert counts["直播列表"] >= 6
    assert counts["直播订单"] >= 6
    scenario = create_live_scenario_definition()
    assert [step["path"] for step in scenario["steps"]] == [
        "/develop/reservation-orders", "/develop/matches", "/develop/matches"
    ]
    assert scenario["steps"][1]["association"] == "server_sn ← 创建预约订单.data.auth_code"
    assert {field["name"] for field in scenario["fields"]} >= {
        "store_id", "start_time", "end_time", "voucher_code", "matches_name"
    }
    recording = create_recording_scenario_definition()
    assert [step["path"] for step in recording["steps"]] == [
        "/develop/recordings", "/develop/recordings?page_num=1&page_size=20&type=video"
    ]
    assert {field["name"] for field in recording["fields"]} >= {
        "recording_name", "store_id", "start_time", "end_time", "voucher_code"
    }
    assert len(sync_templates("highlight")) == 3
    print("smoke-test-ok: 8 categories, 2 scenario definitions, web page available")


if __name__ == "__main__":
    main()
