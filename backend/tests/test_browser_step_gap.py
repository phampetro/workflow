"""Khối Trình duyệt: nghỉ STEP_GAP_SEC sau bước THAO TÁC, không nghỉ sau bước chỉ đọc/chờ.

Chạy Playwright THẬT (headless) trên một trang HTML cục bộ; đếm số lần nghỉ.
"""
import pytest

from services import browser_executor as be


def _chromium_available():
    try:
        return bool(be.find_installed_chromium() or be._find_system_browser())
    except Exception:
        return False


_needs_browser = pytest.mark.skipif(not _chromium_available(), reason="máy không có Chromium/Chrome")


@_needs_browser
def test_gap_only_after_interaction_steps(tmp_path, monkeypatch):
    page = tmp_path / "p.html"
    page.write_text('<html><body><input id="q"><p id="t">xin chao</p></body></html>', encoding="utf-8")
    gaps = []
    monkeypatch.setattr(be, "_sleep_unless_stopped", lambda sec, ev: gaps.append(sec) or False)
    steps = [
        {"action": "navigate", "value": page.as_uri()},          # thao tác → nghỉ trước bước 2
        {"action": "get_text", "selector": "#t", "key_name": "a"},  # chỉ đọc → không nghỉ trước bước 3
        {"action": "fill", "selector": "#q", "value": "abc"},  # bước 3 (thao tác)
        {"action": "wait", "value": "0"},                     # "Dừng chờ": không cộng thêm nghỉ
        {"action": "get_url", "key_name": "u"},               # sau wait (bị động) → không nghỉ
    ]
    try:
        res = be.run_browser_block("b1", "wf", "run-gap-test", steps, headless=True, output_dir=str(tmp_path))
    finally:
        be.cleanup_browser("run-gap-test")
    assert res["success"], res
    assert res["output_data"]["a"] == "xin chao"
    # nghỉ: trước bước 2 (sau navigate). Trước bước 3: không (sau get_text). Trước bước 4:
    # không (bước wait). Trước bước 5: không (sau wait). → đúng 1 lần.
    assert gaps == [be.STEP_GAP_SEC]


def test_page_load_steps_default_to_longer_timeout():
    """Mở URL / Tải lại… mặc định chờ PAGE_LOAD_TIMEOUT_MS (trang SPA nặng như Bravo cần
    19-29s, mốc 20s cũ làm lúc được lúc không); ô Thời gian chờ của bước vẫn ghi đè được."""
    calls = []

    class FakePage:
        def goto(self, url, timeout, wait_until):
            calls.append(("goto", timeout))

        def reload(self, timeout):
            calls.append(("reload", timeout))

    for step in ({"action": "navigate", "value": "http://x"},
                 {"action": "navigate", "value": "http://x", "timeout": "90000"},
                 {"action": "reload"}):
        be.execute_step(FakePage(), step, {}, None, "b")
    assert calls == [("goto", be.PAGE_LOAD_TIMEOUT_MS), ("goto", 90000), ("reload", be.PAGE_LOAD_TIMEOUT_MS)]
    assert be.PAGE_LOAD_TIMEOUT_MS == 60000
