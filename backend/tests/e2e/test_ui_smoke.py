"""Test đầu-cuối giao diện: backend THẬT (dữ liệu tạm, PYFLOW_DATA_DIR) phục vụ
frontend/dist, trình duyệt THẬT (Playwright) bấm như người dùng.

Luồng chính: tạo user → tạo project → tạo workflow → mở editor (không được tự ghi khi
chưa sửa) → mở form cấu hình khối → quay lại. Bắt cả lỗi console.

Chạy: cần frontend/dist (npm run build) và cổng 8000 trống (CSRF guard chỉ nhận
origin 7000/8000/9000). CI chạy ở job "e2e".
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
DIST = BACKEND.parent / "frontend" / "dist" / "index.html"
PORT = 8000
BASE = f"http://127.0.0.1:{PORT}"


def _port_busy():
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", PORT)) == 0


pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not DIST.exists(), reason="chưa build frontend/dist"),
    pytest.mark.skipif(_port_busy(), reason=f"cổng {PORT} đang bận"),
]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    data = tmp_path_factory.mktemp("e2e_data")
    env = dict(os.environ, PYFLOW_DATA_DIR=str(data))
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1",
                             "--port", str(PORT)], cwd=BACKEND, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"{BASE}/health", timeout=2)
                break
            except Exception:
                time.sleep(0.5)
        else:
            pytest.fail("backend không lên")
        yield data
    finally:
        proc.terminate()
        proc.wait(timeout=20)


@pytest.fixture(scope="module")
def page(server):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)   # Chrome cài sẵn (máy dev, CI Windows)
        except Exception:
            browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1400, "height": 900}, locale="vi-VN")
        pg = ctx.new_page()
        pg.console_errors = []
        pg.on("console", lambda m: m.type == "error" and pg.console_errors.append(m.text))
        pg.on("pageerror", lambda e: pg.console_errors.append(str(e)))
        pg.writes = []
        pg.on("request", lambda r: r.method in ("POST", "PUT", "PATCH", "DELETE") and pg.writes.append(f"{r.method} {r.url}"))
        yield pg
        browser.close()


def test_main_flow(page, server):
    pg = page
    pg.goto(BASE)

    # 1. Tạo user đầu tiên rồi chọn nó
    pg.get_by_role("button", name="Thêm người dùng mới").click()
    pg.get_by_placeholder("Nhập tên người dùng...").fill("E2E")
    pg.get_by_role("button", name="Tạo", exact=True).click()
    pg.locator(".ant-modal").get_by_text("E2E", exact=True).click()
    pg.wait_for_timeout(500)

    # 2. Tạo project
    pg.get_by_role("button", name="Tạo Project").first.click()
    pg.get_by_placeholder("VD: Data ETL Pipeline").fill("Du an E2E")
    pg.locator(".ant-modal").get_by_role("button", name="Tạo Project").click()
    pg.get_by_role("button", name="Mở project Du an E2E").click()

    # 3. Tạo workflow (trang project tải theo nhu cầu — React.lazy)
    pg.get_by_role("button", name="Workflow mới").click()
    modal = pg.locator(".ant-modal").filter(has=pg.locator("input")).last
    modal.locator("input").first.fill("WF E2E")
    modal.get_by_role("button").filter(has_text="Tạo").last.click()

    # 4. Mở editor. Workflow MỚI chưa có graph trong DB → lần mở đầu lưu graph mặc định
    # (Bắt đầu → Kết thúc) đúng 1 lần — cần có để chạy được. Mở LẠI mà không sửa gì thì
    # KHÔNG được ghi (autosave chỉ khi graph đổi — trước đây mở là PUT).
    pg.get_by_role("button", name="Mở workflow WF E2E").click()
    pg.locator(".react-flow__node").first.wait_for()
    pg.wait_for_timeout(3000)                                   # > debounce autosave 1.5s
    assert pg.locator(".react-flow__node").count() >= 2         # start + end mặc định
    pg.get_by_role("button", name="Quay lại").first.click()
    pg.get_by_role("button", name="Mở workflow WF E2E").click()
    pg.locator(".react-flow__node").first.wait_for()
    writes_before = len(pg.writes)
    pg.wait_for_timeout(3000)
    assert pg.writes[writes_before:] == [], pg.writes[writes_before:]

    # 4b. Kéo-thả thêm 1 khối từ bảng khối → có khối mới VÀ autosave ghi (thay đổi thật)
    before_nodes = pg.locator(".react-flow__node").count()
    pg.evaluate("""() => {
        const pane = document.querySelector('.react-flow__pane');
        const r = pane.getBoundingClientRect(), dt = new DataTransfer();
        dt.setData('application/reactflow', 'delay');
        for (const t of ['dragover', 'drop'])
            pane.dispatchEvent(new DragEvent(t, {dataTransfer: dt, clientX: r.x + r.width / 2,
                clientY: r.y + r.height * 0.8, bubbles: true, cancelable: true}));
    }""")
    pg.wait_for_timeout(2500)
    assert pg.locator(".react-flow__node").count() == before_nodes + 1
    assert any(w.startswith("PUT") for w in pg.writes[writes_before:]), pg.writes[writes_before:]

    # 5. Mở form cấu hình khối (BlockEditorModal) rồi đóng
    pg.locator(".react-flow__node").first.dblclick()
    drawer = pg.locator(".ant-drawer-open")
    drawer.wait_for()
    assert "blockEditor." not in drawer.inner_text()           # không lộ key dịch thô
    drawer.locator(".ant-drawer-close").click()

    # 5b. Form 2 khối Telegram: bảng cú pháp (block-editor/TelegramSyntaxTables.jsx) hiện đủ
    for btype, expect, fx in (("telegram_listener", "<tg-spoiler>text</tg-spoiler>", 0.25),
                              ("telegram", "<b><i>text</i></b>", 0.7)):
        pg.evaluate("""([t, fx]) => {
            const pane = document.querySelector('.react-flow__pane');
            const r = pane.getBoundingClientRect(), dt = new DataTransfer();
            dt.setData('application/reactflow', t);
            for (const ev of ['dragover', 'drop'])
                pane.dispatchEvent(new DragEvent(ev, {dataTransfer: dt, clientX: r.x + r.width * fx,
                    clientY: r.y + r.height * 0.3, bubbles: true, cancelable: true}));
        }""", [btype, fx])
        node = pg.locator(f'.react-flow__node[data-id^="{btype}-"]').last
        node.wait_for()
        node.dblclick()
        drawer = pg.locator(".ant-drawer-open")
        drawer.get_by_text(expect, exact=True).wait_for()
        drawer.locator(".ant-drawer-close").click()
        drawer.wait_for(state="detached")

    # 5c. Khối Trình duyệt: bước "Mở URL" phải có ô Thời gian chờ (gợi ý 60000). Trước
    # đây ô này chỉ hiện ở bước có selector → người dùng gõ nhầm 60000 vào ô Ghi chú.
    pg.evaluate("""() => {
        const pane = document.querySelector('.react-flow__pane');
        const r = pane.getBoundingClientRect(), dt = new DataTransfer();
        dt.setData('application/reactflow', 'browser');
        for (const ev of ['dragover', 'drop'])
            pane.dispatchEvent(new DragEvent(ev, {dataTransfer: dt, clientX: r.x + r.width * 0.5,
                clientY: r.y + r.height * 0.15, bubbles: true, cancelable: true}));
    }""")
    bnode = pg.locator('.react-flow__node[data-id^="browser-"]').last
    bnode.wait_for()
    bnode.dblclick()
    drawer = pg.locator(".ant-drawer-open")
    drawer.get_by_role("button", name="Thêm bước thủ công").click()
    if drawer.locator('input[placeholder="60000"]').count() == 0:     # bước mới chưa mở rộng
        drawer.get_by_text("Mở URL").first.click()
    drawer.locator('input[placeholder="60000"]').first.wait_for()
    drawer.locator(".ant-drawer-close").click()
    drawer.wait_for(state="detached")

    # 5d. Khối Xử lý Excel: bước "Lọc theo cột" có hướng dẫn nhiều giá trị cách dấu phẩy
    pg.evaluate("""() => {
        const pane = document.querySelector('.react-flow__pane');
        const r = pane.getBoundingClientRect(), dt = new DataTransfer();
        dt.setData('application/reactflow', 'excel_edit');
        for (const ev of ['dragover', 'drop'])
            pane.dispatchEvent(new DragEvent(ev, {dataTransfer: dt, clientX: r.x + r.width * 0.15,
                clientY: r.y + r.height * 0.55, bubbles: true, cancelable: true}));
    }""")
    enode = pg.locator('.react-flow__node[data-id^="excel_edit-"]').last
    enode.wait_for()
    enode.dblclick()
    drawer = pg.locator(".ant-drawer-open")
    drawer.get_by_role("button", name="Thêm bước").click()
    drawer.locator(".ant-select").filter(has_text="Xóa dòng").first.click()
    pg.locator(".ant-select-dropdown").get_by_text("Lọc theo cột", exact=True).click()
    drawer.get_by_text("cách nhau dấu phẩy", exact=False).wait_for()
    # Điều kiện lọc: "bằng chính xác" rồi "số lớn hơn" (đổi gợi ý nhập), "để trống" (ẩn ô nội dung)
    drawer.locator(".ant-select").filter(has_text="có chứa").first.click()
    pg.locator(".ant-select-dropdown").get_by_text("bằng chính xác", exact=True).click()
    drawer.locator(".ant-select").filter(has_text="bằng chính xác").first.click()
    pg.locator(".ant-select-dropdown").get_by_text("số lớn hơn", exact=True).click()
    drawer.get_by_text("Nhập 1 số", exact=False).wait_for()
    drawer.locator(".ant-select").filter(has_text="số lớn hơn").first.click()
    pg.locator(".ant-select-dropdown").get_by_text("để trống", exact=True).click()
    drawer.get_by_label("Nội dung").wait_for(state="detached")
    # Các loại bước mới có trong danh sách
    drawer.locator(".ant-select").filter(has_text="Lọc theo cột").first.click()
    for name in ("Xóa dòng trống", "Xóa dòng trùng", "Sắp xếp", "Dọn dữ liệu trong ô", "Thêm cột"):
        pg.locator(".ant-select-dropdown").get_by_text(name, exact=True).wait_for()
    pg.locator(".ant-select-dropdown").get_by_text("Lọc theo cột", exact=True).click()

    # Kéo thả đổi vị trí bước bằng chuột THẬT (giữ tay nắm): thêm 2 bước Xóa dòng "1" và
    # "2" → thứ tự [Lọc, Xóa 1, Xóa 2]; kéo bước 3 lên bước 1 → [Xóa 2, Lọc, Xóa 1].
    for v in ("1", "2"):
        drawer.get_by_role("button", name="Thêm bước").click()
        drawer.locator('input[aria-label="Dòng cần xóa"]').last.fill(v)
    grips = drawer.locator('span[title="Giữ tay nắm này rồi kéo để đổi vị trí bước"]')
    assert grips.count() == 3
    cards = grips.locator("xpath=ancestor::div[@draggable][1]")
    grips.nth(2).drag_to(cards.nth(0))
    first_card = drawer.locator('span[title="Giữ tay nắm này rồi kéo để đổi vị trí bước"]').nth(0) \
        .locator("xpath=ancestor::div[@draggable][1]")
    assert first_card.locator('input[aria-label="Dòng cần xóa"]').input_value() == "2"
    drawer.locator(".ant-drawer-close").click()
    drawer.wait_for(state="detached")

    # 5e. Khối Tách Excel: đổi cách tách → hiện đúng ô tương ứng
    pg.evaluate("""() => {
        const pane = document.querySelector('.react-flow__pane');
        const r = pane.getBoundingClientRect(), dt = new DataTransfer();
        dt.setData('application/reactflow', 'split_excel');
        for (const ev of ['dragover', 'drop'])
            pane.dispatchEvent(new DragEvent(ev, {dataTransfer: dt, clientX: r.x + r.width * 0.4,
                clientY: r.y + r.height * 0.55, bubbles: true, cancelable: true}));
    }""")
    snode = pg.locator('.react-flow__node[data-id^="split_excel-"]').last
    snode.wait_for()
    assert "Tách thành 2 file" in snode.inner_text() or "Tách" in snode.inner_text()
    snode.dblclick()
    drawer = pg.locator(".ant-drawer-open")
    drawer.get_by_text("Số file muốn tách").wait_for()                 # mặc định: theo số file
    drawer.locator(".ant-select").filter(has_text="Theo số file").first.click()
    pg.locator(".ant-select-dropdown").get_by_text("Theo giá trị một cột", exact=True).click()
    drawer.get_by_text("Cột để tách").wait_for()
    assert drawer.get_by_text("Số file muốn tách").count() == 0
    assert "blockEditor." not in drawer.inner_text()
    drawer.locator(".ant-drawer-close").click()
    drawer.wait_for(state="detached")

    # 6. Quay lại danh sách
    pg.get_by_role("button", name="Quay lại").first.click()
    pg.get_by_role("button", name="Mở workflow WF E2E").wait_for()

    assert pg.console_errors == [], pg.console_errors
