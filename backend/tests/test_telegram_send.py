"""Gửi Telegram: lỗi tạm thời (hết thời gian, đứt kết nối, 5xx, 429) được thử lại;
lỗi vĩnh viễn (sai token/chat id) trả ngay mô tả của Telegram.

Gặp thật 12/2026: 'Telegram - Gửi thất bại: The read operation timed out' làm dừng cả workflow.
"""
import io
import json
import socket
import urllib.error
import urllib.request

import pytest

from conftest import graph
from services.block_handlers import telegram as tg


class _Resp:
    def __init__(self, body):
        self._b = json.dumps(body).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(code, body):
    return urllib.error.HTTPError("https://api.telegram.org/x", code, "msg", {}, io.BytesIO(json.dumps(body).encode()))


@pytest.fixture
def net(monkeypatch):
    """Điều khiển kết quả từng lần gọi urlopen; ghi lại số lần gọi và thời gian đã 'ngủ'."""
    state = {"script": [], "calls": 0, "slept": []}

    def fake_urlopen(req, timeout=None, context=None):
        state["calls"] += 1
        item = state["script"].pop(0)
        if isinstance(item, BaseException):
            raise item
        return _Resp(item)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(tg, "_sleep_unless_stopped", lambda sec, ev: state["slept"].append(sec) or False)
    return state


OK = {"ok": True, "result": {"message_id": 7}}


def test_read_timeout_then_success_retries(net):
    net["script"] = [TimeoutError("The read operation timed out"), socket.timeout("timed out"), OK]
    seen = []
    res = tg._tg_send_message("T", "1", "hi", "", retry={"on_retry": lambda *a: seen.append(a)})
    assert res == OK and net["calls"] == 3
    assert net["slept"] == [2, 5]                                   # chờ tăng dần giữa các lần
    assert [a[0] for a in seen] == [2, 3] and seen[0][1] == 4       # "lần 2/4", "lần 3/4"


def test_gives_up_after_all_retries_with_original_message(net):
    net["script"] = [TimeoutError("The read operation timed out")] * 4
    with pytest.raises(TimeoutError, match="read operation timed out"):
        tg._tg_send_message("T", "1", "hi", "")
    assert net["calls"] == 4 and net["slept"] == [2, 5, 10]


def test_connection_errors_and_5xx_are_retried(net):
    net["script"] = [urllib.error.URLError("Connection reset"), _http_error(502, {"description": "Bad Gateway"}), OK]
    assert tg._tg_send_message("T", "1", "hi", "") == OK and net["calls"] == 3


def test_permanent_error_returns_telegram_description_without_retry(net):
    body = {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}
    net["script"] = [_http_error(400, body)]
    assert tg._tg_send_message("T", "1", "hi", "") == body
    assert net["calls"] == 1 and net["slept"] == []


def test_429_waits_retry_after_capped(net):
    net["script"] = [_http_error(429, {"description": "Too Many Requests", "parameters": {"retry_after": 7}}),
                     _http_error(429, {"description": "Too Many Requests", "parameters": {"retry_after": 999}}), OK]
    assert tg._tg_send_message("T", "1", "hi", "") == OK
    assert net["slept"] == [7, tg.RETRY_AFTER_CAP]


def test_stop_button_aborts_retry_wait(monkeypatch):
    import threading
    stop = threading.Event()
    stop.set()
    calls = []
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(TimeoutError("timed out")))
    with pytest.raises(ConnectionError):
        tg._tg_send_message("T", "1", "hi", "", retry={"stop_event": stop})
    assert len(calls) == 1                                          # dừng → không thử lại


def test_block_in_workflow_survives_transient_failure(engine, net):
    net["script"] = [TimeoutError("The read operation timed out"), OK]
    engine.python_behaviors["py"] = lambda inp, env: (True, None, None)
    status, _ = engine.run(graph(
        [("s", "start", {}),
         ("tg", "telegram", {"telegramBotToken": "T", "telegramChatId": "-100", "telegramMessage": "xin chào"}),
         ("py", "python", {"code": "x"})],
        [("s", "tg"), ("tg", "py")],
    ))
    assert status == "success" and net["calls"] == 2
    assert engine.called("py")[0][1]["sent_message_id"] == 7
    assert any("thử lại lần 2/4" in str(m) for _bid, _lvl, m, *_ in engine.logs)


def test_block_fails_with_clear_message_on_permanent_error(engine, net):
    net["script"] = [_http_error(401, {"ok": False, "description": "Unauthorized"})]
    status, err = engine.run(graph(
        [("s", "start", {}), ("tg", "telegram", {"telegramBotToken": "bad", "telegramChatId": "1",
                                                   "telegramMessage": "x"})],
        [("s", "tg")],
    ))
    assert status == "error" and "Unauthorized" in err and net["calls"] == 1
