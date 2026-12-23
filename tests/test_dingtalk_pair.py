import json
from unittest.mock import Mock, patch

from app import dingtalk_pair as pairing


def callback(kind="1", user="self"):
    data = {
        "conversationType": kind,
        "senderStaffId": user,
        "senderNick": "昵称",
        "robotCode": "bot",
    }
    msg = {
        "type": "CALLBACK",
        "headers": {"topic": pairing.TOPIC, "messageId": "mock"},
        "data": json.dumps(data),
    }
    return 1, Mock(data=json.dumps(msg))


def test_pair_only_confirmed_person_after_reconnect():
    ws = Mock()
    ws.recv_data_frame.side_effect = [
        (10, Mock()),
        callback("2"),
        callback(user=""),
        callback(user="other"),
        callback(),
    ]
    with (
        patch.object(
            pairing.messagebox, "askyesno", side_effect=[False, True]
        ) as confirm,
        patch.object(pairing, "connect", side_effect=[ConnectionError(), ws]),
        patch.object(pairing.time, "sleep"),
    ):
        cfg = pairing.pair("mock", "mock", Mock())
    assert cfg["userId"] == "self" and cfg["robotCode"] == "bot"
    assert confirm.call_count == 2
    ws.ping.assert_called_once()
    ws.close.assert_called_once()
