"""
Browser Executor — Chạy các bước tự động hóa web qua Playwright.
Sử dụng mô hình đồng bộ (sync_playwright) để có thể "treo" trình duyệt qua nhiều khối.
"""
import base64
import json
import logging
import os
import re
import threading
import time
from typing import Optional, Callable

from services.log_messages import tr, tr_action

_VAR_PATTERN = re.compile(r"\{\{(\w+)\}\}")

# Nghỉ cố định giữa 2 bước liên tiếp của khối Trình duyệt (giây). Cố ý KHÔNG có ô cấu
# hình: cần chờ lâu hơn ở chỗ nào thì thêm bước "Dừng chờ" ngay chỗ đó.
STEP_GAP_SEC = 1.0

# Bước chờ TẢI TRANG: mặc định chờ lâu hơn bước thao tác phần tử. Trang SPA nặng (VD
# Bravo: 19-29 giây tới domcontentloaded với trình duyệt sạch, không cache — đo 11/2026)
# vượt mốc 20s cũ nên lúc được lúc không, dễ tưởng nhầm là trang chặn bot. Người dùng
# vẫn đặt riêng được ở ô "Thời gian chờ" của bước.
PAGE_LOAD_ACTIONS = frozenset({"navigate", "go_back", "go_forward", "reload", "wait_for_load", "wait_for_url"})
PAGE_LOAD_TIMEOUT_MS = 60000

# Bước KHÔNG làm trang thay đổi (chỉ đọc / chỉ chờ): sau chúng không cần nhịp nghỉ —
# trang không có gì mới để "ổn định". Trước đây nghỉ 1s sau MỌI bước nên khối 9 bước
# chậm thêm 8s dù phần lớn là lấy dữ liệu. Sau bước thao tác (click, điền, mở URL…)
# vẫn nghỉ đủ STEP_GAP_SEC như cũ.
PASSIVE_ACTIONS = frozenset({
    "get_text", "get_attribute", "get_all_text", "get_url", "screenshot",
    "wait", "wait_for_selector", "wait_for_url", "wait_for_load",
})


def _sleep_unless_stopped(seconds: float, stop_event) -> bool:
    """Ngủ `seconds` giây; trả True nếu bị Dừng giữa chừng.

    stop_event lúc chạy thật là SyncStopEvent (executor.py) — CHỈ có is_set()/set(), không
    có wait() như threading.Event. Nên phải kiểm tra từng lát ngắn (giống action `wait`).
    """
    end = time.monotonic() + seconds
    while True:
        if stop_event and stop_event.is_set():
            return True
        left = end - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(0.1, left))


# Dự phòng khi không đọc được màn hình (VD chạy như Windows service không có desktop).
HEADLESS_FALLBACK = {"width": 1920, "height": 1080, "scale": 1.0}


def headless_screen() -> dict:
    """Kích thước "cửa sổ phóng to" của CHÍNH máy này, để chạy ẩn giống hệt chế độ debug.

    Trả {"width", "height", "scale"}: width/height là vùng làm việc (trừ taskbar) tính
    theo pixel CSS — đúng đơn vị trang web thấy; scale là tỉ lệ Windows (175% → 1.75).
    Không dùng số cố định: máy 1920x1080 đặt scale 175% thì cửa sổ phóng to chỉ rộng
    ~1097px CSS, còn laptop 2880px scale 175% rộng ~1646px — headless phải khớp đúng
    máy đang chạy thì menu responsive mới thu/mở giống lúc dựng bước ở chế độ debug.
    """
    try:
        import ctypes
        import ctypes.wintypes as wt
        user32 = ctypes.windll.user32
        rect = wt.RECT()
        if not user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
            return dict(HEADLESS_FALLBACK)
        width, height = rect.right - rect.left, rect.bottom - rect.top
        scale = ctypes.windll.shcore.GetScaleFactorForDevice(0) / 100.0 or 1.0
        # Process đã DPI-aware (VD manifest của exe) → Windows trả pixel VẬT LÝ, phải quy
        # về pixel CSS. Process thường (DPI-unaware) đã nhận sẵn số đã chia scale.
        ctx = user32.GetThreadDpiAwarenessContext()
        if user32.GetAwarenessFromDpiAwarenessContext(ctx) != 0:
            width, height = round(width / scale), round(height / scale)
        if width < 800 or height < 600:
            return dict(HEADLESS_FALLBACK)
        return {"width": width, "height": height, "scale": scale}
    except Exception as e:
        logging.getLogger("pyflow.browser").warning("Không đọc được kích thước màn hình: %s", e)
        return dict(HEADLESS_FALLBACK)


def _hide_headless_user_agent(context, page) -> None:
    """Đổi "HeadlessChrome" → "Chrome" trong User-Agent của MỌI tab.

    Đã che cờ automation (navigator.webdriver, --enable-automation) nhưng User-Agent
    headless vẫn tự khai "HeadlessChrome/…" — nhiều hệ thống/WAF thấy chữ này là trả
    trang khác hoặc chặn đăng nhập, nên bật debug chạy được mà tắt debug thì lỗi.
    Dùng CDP Network.setUserAgentOverride: đổi cả header HTTP lẫn navigator.userAgent.
    """
    try:
        ua = page.evaluate("navigator.userAgent")
    except Exception as e:
        logging.getLogger("pyflow.browser").warning("Không đọc được User-Agent: %s", e)
        return
    if "HeadlessChrome" not in ua:
        return
    real_ua = ua.replace("HeadlessChrome", "Chrome")

    def _apply(p):
        try:
            context.new_cdp_session(p).send("Network.setUserAgentOverride", {"userAgent": real_ua})
        except Exception as e:  # tab đóng ngay/không hỗ trợ CDP — không được làm chết lượt chạy
            logging.getLogger("pyflow.browser").warning("Không đổi được User-Agent cho tab: %s", e)

    _apply(page)
    context.on("page", _apply)   # tab/popup mở sau cũng phải đồng nhất


def _save_failure_screenshot(page, output_dir, block_id, step_no, log, language) -> None:
    """Chạy ẩn không nhìn thấy gì → chụp lại trang lúc bước lỗi để biết trang đang hiện gì."""
    if not output_dir:
        return
    try:
        name = f"loi_trinh_duyet_{block_id}_buoc_{step_no}.png"
        page.screenshot(path=os.path.join(output_dir, name), full_page=True, timeout=10000)
        log("warning", tr(language, "browser_failure_screenshot", name=name))
    except Exception as e:
        logging.getLogger("pyflow.browser").warning("Không chụp được màn hình lúc lỗi: %s", e)


def _interpolate_once(text: str, ctx: dict) -> str:
    """Thay {{ten_bien}} bằng giá trị, QUÉT ĐÚNG MỘT LƯỢT.

    Bản cũ lặp `for k, v in ctx.items(): text.replace(...)` nên giá trị vừa thay
    xong lại bị các vòng sau quét tiếp (chain-replace). Kịch bản thật đã trả giá:
    bước `fill` có value = "{{text}}"; người lạ nhắn cho bot đúng chuỗi
    "{{password_web}}" → tới lượt key password_web, mật khẩu trong input.json bị
    gõ thẳng vào ô input của trang web bên ngoài.

    executor_blocks.interpolate() đã chuyển sang re.sub một lượt từ trước; chỗ này
    bị bỏ sót nên vẫn giữ nguyên lỗ hổng.
    """
    if not text or "{{" not in text:
        return text
    return _VAR_PATTERN.sub(
        lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0),
        text,
    )


# ─── Cấu hình action types ──────────────────────────────────────────────────

ACTION_LABELS = {
    # Điều hướng
    "navigate":         "🌐 Mở URL",
    "go_back":          "⬅️ Quay lại",
    "go_forward":       "➡️ Tiến tới",
    "reload":           "🔄 Tải lại trang",
    "wait_for_load":    "⌛ Chờ trang tải",
    # Tương tác
    "click":            "🖱️ Click",
    "double_click":     "🖱️ Double click",
    "right_click":      "🖱️ Right click",
    "hover":            "🖱️ Hover",
    "scroll_to":        "📜 Cuộn đến phần tử",
    "scroll_page":      "📜 Cuộn trang",
    # Nhập liệu
    "fill":             "⌨️ Nhập văn bản",
    "type_slowly":      "⌨️ Gõ từng ký tự",
    "clear":            "✂️ Xóa nội dung",
    "press_key":        "⌨️ Nhấn phím",
    "upload_file":      "📎 Upload file",
    "click_and_download": "📥 Tải file",
    "click_and_upload": "📤 Click & chọn file",
    # Form & Select
    "select_option":    "📋 Chọn dropdown",
    "check":            "☑️ Tick checkbox",
    "uncheck":          "☐ Bỏ tick checkbox",
    # Modal & Popup
    "wait_for_selector": "⏳ Chờ phần tử",
    "accept_dialog":    "✅ Chấp nhận dialog",
    "dismiss_dialog":   "❌ Đóng dialog",
    # Thu thập dữ liệu
    "get_text":         "📝 Lấy text",
    "get_attribute":    "🏷️ Lấy attribute",
    "get_all_text":     "📝 Lấy tất cả text",
    "get_url":          "🔗 Lấy URL hiện tại",
    "screenshot":       "📷 Chụp màn hình",
    "evaluate_js":      "⚡ Chạy JavaScript",
    # Chờ đợi
    "wait":             "⏱️ Dừng chờ",
    "wait_for_url":     "⏳ Chờ URL thay đổi",
}


class BrowserStepResult:
    def __init__(self, success: bool, output=None, error: str = None, stopped: bool = False):
        self.success = success
        self.output = output
        self.error = error
        self.stopped = stopped


def get_locator(page, selector: str):
    """Phân giải selector đặc biệt như label=..., placeholder=..."""
    if not selector:
        return page.locator("")
    s = selector.strip()
    if s.startswith("label="):
        return page.get_by_label(s[6:].strip())
    elif s.startswith("placeholder="):
        return page.get_by_placeholder(s[12:].strip())
    elif s.startswith("alt="):
        return page.get_by_alt_text(s[4:].strip())
    elif s.startswith("title="):
        return page.get_by_title(s[6:].strip())
    return page.locator(selector)


# Các action có dùng selector và được hưởng lợi từ fallback chain.
# (Không gồm wait_for_selector vì nó có state hidden/detached, không nên pre-check attached.)
_SELECTOR_FALLBACK_ACTIONS = {
    "click", "double_click", "right_click", "hover", "scroll_to",
    "fill", "type_slowly", "clear", "press_key", "upload_file", "click_and_download", "click_and_upload",
    "select_option", "check", "uncheck",
    "get_text", "get_attribute", "get_all_text",
}


def resolve_selector(page, candidates, timeout: int) -> str:
    """Thử lần lượt các selector (bền → giòn), trả về cái đầu tiên gắn được vào DOM.

    Đây là "self-healing" chống React/Angular re-render: nếu selector chính đã đổi
    (class băm, id auto...), executor tự chuyển sang selector dự phòng còn hợp lệ.
    Cái cuối cùng luôn được trả về (kể cả chưa attach) để action tự chờ full timeout.
    """
    valid = [c for c in candidates if c]
    if not valid:
        return ""
    if len(valid) == 1:
        return valid[0]
    per = max(800, int(timeout / len(valid)))
    for i, sel in enumerate(valid):
        if i == len(valid) - 1:
            return sel
        try:
            get_locator(page, sel).first.wait_for(state="attached", timeout=per)
            return sel
        except Exception:
            continue
    return valid[-1]


def _explain_select_timeout(base, wanted, timeout_ms: int, language: str) -> str:
    """Lý do bước select_option hết giờ: ô không tồn tại / ẩn / bị vô hiệu / thiếu option.

    `base` là locator CHƯA .first — cần biết selector khớp bao nhiêu phần tử, vì bước luôn
    lấy phần tử ĐẦU TIÊN: selector rút gọn kiểu `app-xyz select` khớp cả những <select>
    ẩn/không liên quan nằm trước ô cần chọn, rồi báo "ẩn" khiến người dùng tưởng web lỗi.
    """
    secs = round(timeout_ms / 1000)
    try:
        total = base.count()
    except Exception:
        total = 0
    if total > 1:
        rows = []
        visible_idx = []
        for i in range(min(total, 12)):
            try:
                d = base.nth(i).evaluate(
                    "e => ({ vis: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length),"
                    " id: e.id || '', name: e.getAttribute('name') || e.getAttribute('formcontrolname') || '',"
                    " opts: e.tagName === 'SELECT' ? [...e.options].slice(0, 3).map(o => o.text.trim()).join('/') : '' })",
                    timeout=1500,
                )
            except Exception:
                continue
            if d["vis"]:
                visible_idx.append(i)
            tag = (f"#{d['id']}" if d["id"] else "") + (f"[{d['name']}]" if d["name"] else "")
            rows.append(f"nth={i} {'HIỆN' if d['vis'] else 'ẨN'}{(' ' + tag) if tag else ''} ({d['opts'] or '—'})")
        if 0 not in visible_idx:
            return tr(language, "select_timeout_multi", wanted=wanted, seconds=secs, count=total,
                      details="; ".join(rows) + ("; …" if total > 12 else ""))
    loc = base.first
    try:
        info = loc.evaluate(
            "e => ({ tag: e.tagName, disabled: !!e.disabled,"
            " visible: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length),"
            " options: e.tagName === 'SELECT' ? [...e.options].map(o => o.text.trim() + ' [' + o.value + ']') : null })",
            timeout=2000,
        )
    except Exception:
        return tr(language, "select_timeout_missing", wanted=wanted, seconds=secs)
    if info.get("tag") != "SELECT":
        return tr(language, "select_timeout_not_select", wanted=wanted, tag=info.get("tag"))
    if info.get("disabled"):
        return tr(language, "select_timeout_disabled", wanted=wanted, seconds=secs)
    if not info.get("visible"):
        return tr(language, "select_timeout_hidden", wanted=wanted, seconds=secs)
    opts = info.get("options") or []
    shown = "; ".join(opts[:15]) + (f"; … (+{len(opts) - 15})" if len(opts) > 15 else "")
    return tr(language, "select_timeout_no_option", wanted=wanted, seconds=secs, count=len(opts), options=shown or "—")


def execute_step(page, step: dict, collected_data: dict, log_callback, block_id: str, output_dir: str = "", stop_event=None, language: str = "vi") -> BrowserStepResult:
    """Thực thi một bước browser action."""
    action = step.get("action", "")
    selector = step.get("selector", "")
    value = step.get("value", "")
    attribute = step.get("attribute", "")
    key_name = step.get("key_name", "result")
    default_timeout = PAGE_LOAD_TIMEOUT_MS if action in PAGE_LOAD_ACTIONS else 20000
    try:
        timeout = int(step.get("timeout") or default_timeout)
    except (TypeError, ValueError):
        timeout = default_timeout

    # Fallback selector chain (do recorder sinh ra): thử lần lượt để chống UI đổi DOM.
    # CHỈ áp dụng khi `selector` hiện tại vẫn là 1 trong các selector đã ghi — nếu
    # người dùng sửa tay `selector` (hoặc đổi action) sang giá trị khác, đó là họ cố
    # ý trỏ sang phần tử khác, chuỗi dự phòng cũ (trỏ phần tử lúc ghi) không còn hợp
    # lệ nữa và phải bỏ qua, nếu không nó âm thầm đè lại giá trị user vừa sửa — đây
    # là lý do sửa 1 step cũ không ăn, phải xoá thêm step mới mới chạy đúng.
    raw_selectors = step.get("selectors")
    if isinstance(raw_selectors, list) and action in _SELECTOR_FALLBACK_ACTIONS:
        recorded = [str(s) for s in raw_selectors if s]
        if len(recorded) > 1 and selector in recorded:
            selector = resolve_selector(page, recorded, timeout)

    label = tr_action(action, language, ACTION_LABELS.get(action, f"[{action}]"))

    def log(level, msg):
        if log_callback:
            log_callback(block_id, level, f"   {label}: {msg}")

    try:
        # ── Điều hướng ────────────────────────────────────────────────────
        if action == "navigate":
            log("info", f"→ {value}")
            page.goto(value, timeout=timeout, wait_until="domcontentloaded")

        elif action == "go_back":
            page.go_back(timeout=timeout)
            log("info", "OK")

        elif action == "go_forward":
            page.go_forward(timeout=timeout)
            log("info", "OK")

        elif action == "reload":
            page.reload(timeout=timeout)
            log("info", "OK")

        elif action == "wait_for_load":
            # "load" chỉ chờ sự kiện window.load — web SPA (Angular/React) nạp dữ liệu bằng
            # XHR SAU đó nên bước này trả về gần như ngay dù trang còn đang quay. Chờ thêm
            # "networkidle" (không còn request nào trong 500ms) mới đúng nghĩa "hết loading".
            # Site có polling/websocket không bao giờ idle → hết timeout thì cảnh báo rồi đi
            # tiếp, không làm hỏng step.
            from playwright.sync_api import TimeoutError as PlaywrightTimeout
            page.wait_for_load_state("load", timeout=timeout)
            try:
                page.wait_for_load_state("networkidle", timeout=timeout)
                log("info", tr(language, "page_loaded"))
            except PlaywrightTimeout:
                log("warning", tr(language, "page_network_not_idle", seconds=round(timeout / 1000)))

        # ── Tương tác ─────────────────────────────────────────────────────
        elif action == "click":
            get_locator(page, selector).first.click(timeout=timeout)
            log("info", f"'{selector}' ✓")

        elif action == "double_click":
            get_locator(page, selector).first.dblclick(timeout=timeout)
            log("info", f"'{selector}' ✓")

        elif action == "right_click":
            get_locator(page, selector).first.click(button="right", timeout=timeout)
            log("info", f"'{selector}' ✓")

        elif action == "hover":
            get_locator(page, selector).first.hover(timeout=timeout)
            log("info", f"'{selector}' ✓")

        elif action == "scroll_to":
            get_locator(page, selector).first.scroll_into_view_if_needed(timeout=timeout)
            log("info", f"'{selector}' ✓")

        elif action == "scroll_page":
            if value == "down":
                page.evaluate("window.scrollBy(0, window.innerHeight)")
            elif value == "up":
                page.evaluate("window.scrollBy(0, -window.innerHeight)")
            elif value == "bottom":
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            elif value == "top":
                page.evaluate("window.scrollTo(0, 0)")
            else:
                try:
                    px = int(value)
                    page.evaluate(f"window.scrollBy(0, {px})")
                except Exception:
                    pass
            log("info", f"→ {value} ✓")

        # ── Nhập liệu ─────────────────────────────────────────────────────
        elif action == "fill":
            get_locator(page, selector).first.fill(value, timeout=timeout)
            log("info", f"'{selector}' = '{value}' ✓")

        elif action == "type_slowly":
            get_locator(page, selector).first.type(value, delay=80, timeout=timeout)
            log("info", f"'{selector}' = '{value}' ✓")

        elif action == "clear":
            get_locator(page, selector).first.fill("", timeout=timeout)
            log("info", tr(language, "field_cleared", selector=selector))

        elif action == "press_key":
            actual_key = value if value else "Enter"
            if selector:
                get_locator(page, selector).first.press(actual_key, timeout=timeout)
            else:
                page.keyboard.press(actual_key)
            log("info", f"Key '{actual_key}' ✓")

        elif action == "upload_file":
            get_locator(page, selector).first.set_input_files(value, timeout=timeout)
            log("info", tr(language, "file_uploaded", value=value))

        elif action == "click_and_upload":
            # Click vùng tải lên rồi chặn hộp thoại chọn file của Windows ngay từ sự kiện
            # filechooser (hộp thoại không bao giờ hiện, khỏi cần thao tác ngoài trình duyệt).
            # CHỈ nhận TÊN FILE trong output/ hoặc input/ của workflow: value đi qua nội suy
            # {{var}} nên có thể do người ngoài điều khiển — cho đường dẫn tuyệt đối là
            # bot gửi được file bất kỳ trên máy (pyflow.db, mật khẩu…) lên web bên ngoài.
            name = os.path.basename(str(value).replace("\\", "/")).strip()
            wf_dir = os.path.dirname(os.path.normpath(output_dir)) if output_dir else ""
            path = next((p for p in (os.path.join(output_dir, name), os.path.join(wf_dir, "input", name))
                         if name and output_dir and os.path.isfile(p)), None)
            if not path:
                raise FileNotFoundError(tr(language, "upload_file_not_found", name=name or value))
            log("info", tr(language, "waiting_upload_click", selector=selector))
            with page.expect_file_chooser(timeout=timeout) as chooser_info:
                get_locator(page, selector).first.click(timeout=timeout)
            chooser_info.value.set_files(path)
            log("success", tr(language, "file_uploaded", value=name))

        elif action == "click_and_download":
            log("info", tr(language, "waiting_download_click", selector=selector))
            with page.expect_download(timeout=timeout) as download_info:
                get_locator(page, selector).first.click(timeout=timeout)
            
            download = download_info.value
            
            custom_file_name = step.get("file_name", "").strip()
            if custom_file_name:
                custom_file_name = re.sub(r'[\\/*?:"<>|]', '_', custom_file_name)
                _, ext = os.path.splitext(download.suggested_filename)
                if not custom_file_name.lower().endswith(ext.lower()):
                    original_filename = f"{custom_file_name}{ext}"
                else:
                    original_filename = custom_file_name
            else:
                original_filename = download.suggested_filename
            
            target_dir = output_dir if output_dir else os.getcwd()
            os.makedirs(target_dir, exist_ok=True)
            
            save_path = os.path.join(target_dir, original_filename)
            download.save_as(save_path)
            
            collected_data[key_name] = save_path
            log("success", tr(language, "download_done", filename=original_filename))

        # ── Form & Select ─────────────────────────────────────────────────
        elif action == "select_option":
            # Không cần click mở <select> trước: select_option tự đặt giá trị + bắn sự kiện
            # input/change. Click trước còn gây hại — ở chế độ có cửa sổ, Chrome mở danh sách
            # gốc của hệ điều hành (Playwright không điều khiển được), nhìn như "chưa chọn".
            from playwright.sync_api import TimeoutError as PlaywrightTimeout
            base = get_locator(page, selector)
            loc = base.first
            try:
                try:
                    loc.select_option(index=int(value), timeout=timeout)
                except (ValueError, TypeError):
                    # Chuỗi thường khớp CẢ nhãn hiển thị lẫn value của <option> (trước đây chỉ
                    # khớp nhãn → TimeoutError khi người dùng gõ đúng value).
                    loc.select_option(str(value), timeout=timeout)
            except PlaywrightTimeout as e:
                # Playwright CHỜ tới hết timeout nếu ô chưa hiện/đang bị vô hiệu hóa/chưa có
                # option khớp, rồi mới báo một câu chung chung "Timeout" → người dùng chỉ thấy
                # log đứng im. Nói rõ nó đang kẹt ở đâu và web đang có những option nào.
                raise RuntimeError(_explain_select_timeout(base, value, timeout, language)) from e
            # Đọc lại: nhiều web (Angular/React) tự đặt lại giá trị ngay sau sự kiện change.
            # Bước "✓" mà trang không giữ lựa chọn từng không để lại dấu vết nào trong log.
            page.wait_for_timeout(200)
            picked = loc.evaluate(
                "e => (e.tagName === 'SELECT' && e.selectedIndex >= 0) "
                "? [e.options[e.selectedIndex].text.trim(), e.value] : null"
            )
            if picked:
                wanted = str(value).strip().lower()
                by_index = str(value).strip().lstrip("-").isdigit()
                if not by_index and wanted not in (picked[0].lower(), picked[1].lower()):
                    log("warning", tr(language, "select_not_kept", text=picked[0], wanted=value))
                else:
                    log("info", tr(language, "select_picked", selector=selector, text=picked[0], value=picked[1]))
            else:
                log("info", f"'{selector}' = '{value}' ✓")

        elif action == "check":
            get_locator(page, selector).first.check(timeout=timeout)
            log("info", f"'{selector}' ✓")

        elif action == "uncheck":
            get_locator(page, selector).first.uncheck(timeout=timeout)
            log("info", f"'{selector}' ✓")

        # ── Modal & Dialog ────────────────────────────────────────────────
        elif action == "wait_for_selector":
            wait_state = step.get("state", "visible")
            if wait_state not in ("visible", "hidden", "attached", "detached"):
                wait_state = "visible"
            get_locator(page, selector).first.wait_for(state=wait_state, timeout=timeout)
            state_label = tr(language, f"wait_state_{wait_state}")
            log("info", tr(language, "selector_state_reached", selector=selector, state=state_label))

        elif action == "accept_dialog":
            page.once("dialog", lambda d: d.accept())
            log("info", tr(language, "dialog_accept_registered"))

        elif action == "dismiss_dialog":
            page.once("dialog", lambda d: d.dismiss())
            log("info", tr(language, "dialog_dismiss_registered"))

        # ── Thu thập dữ liệu ──────────────────────────────────────────────
        elif action == "get_text":
            text = get_locator(page, selector).first.inner_text(timeout=timeout)
            collected_data[key_name] = text.strip()
            log("info", f"'{selector}' → '{text.strip()[:80]}' ✓")

        elif action == "get_attribute":
            attr_val = get_locator(page, selector).first.get_attribute(attribute, timeout=timeout)
            collected_data[key_name] = attr_val
            log("info", f"'{selector}'.{attribute} → '{attr_val}' ✓")

        elif action == "get_all_text":
            elements = get_locator(page, selector)
            count = elements.count()
            texts = []
            for i in range(count):
                t = elements.nth(i).inner_text()
                texts.append(t.strip())
            collected_data[key_name] = texts
            log("info", tr(language, "get_all_text_result", selector=selector, count=len(texts)))

        elif action == "get_url":
            collected_data[key_name] = page.url
            log("info", f"→ '{page.url}' ✓")

        elif action == "screenshot":
            screenshot_bytes = page.screenshot(full_page=True)
            b64 = base64.b64encode(screenshot_bytes).decode("utf-8")
            collected_data[key_name] = f"data:image/png;base64,{b64}"
            log("info", tr(language, "screenshot_taken", key_name=key_name))

        elif action == "evaluate_js":
            result = page.evaluate(value)
            collected_data[key_name] = result
            log("info", f"JS executed → '{key_name}' ✓")

        # ── Chờ đợi ───────────────────────────────────────────────────────
        elif action == "wait":
            seconds = float(value) if value else 1
            log("info", tr(language, "waiting_seconds", seconds=seconds))
            waited = 0.0
            interval = 0.3
            while waited < seconds:
                if stop_event and stop_event.is_set():
                    log("warning", tr(language, "step_stopped_by_user"))
                    return BrowserStepResult(success=False, error="stopped", stopped=True)
                sleep_time = min(interval, seconds - waited)
                time.sleep(sleep_time)
                waited += sleep_time
            log("info", "Done ✓")

        elif action == "wait_for_url":
            page.wait_for_url(value, timeout=timeout)
            log("info", tr(language, "url_contains", value=value))

        else:
            log("warning", tr(language, "action_not_recognized", action=action))

        return BrowserStepResult(success=True)

    except Exception as e:
        error_msg = str(e)
        log("error", f"✗ {error_msg[:200]}")
        return BrowserStepResult(success=False, error=error_msg)


def _find_system_browser():
    import os
    paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    for p in paths:
        if os.path.exists(p):
            return p
    return None


# Vị trí binary Chromium bên trong <registry>/chromium-<rev>/ theo từng OS.
_CHROMIUM_BINARIES = (
    os.path.join("chrome-win64", "chrome.exe"),
)


def playwright_registry_dir() -> str:
    """Thư mục Playwright chứa các bản browser đã tải.

    Tôn trọng PLAYWRIGHT_BROWSERS_PATH (main.py set khi có thư mục ms-playwright
    portable cạnh exe) — nếu biến này được set thì Playwright CHỈ tìm ở đó, nên
    không được fallback về cache mặc định.
    """
    env_dir = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if env_dir:
        return env_dir
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
    return os.path.join(base, "ms-playwright")


def find_installed_chromium() -> str:
    """Đường dẫn Chromium riêng đã tải, hoặc "" nếu chưa có.

    Quét thẳng filesystem thay vì gọi ``sync_playwright()``: ở chế độ frozen
    (PyInstaller) việc khởi động driver chỉ để hỏi đường dẫn không đáng tin —
    đã gặp trường hợp exe báo "chưa cài" trong khi Chromium có sẵn. Cấu trúc
    ``<registry>/chromium-<rev>/chrome-win64/chrome.exe`` thì ổn định.
    """
    import glob
    root = playwright_registry_dir()
    if not root or not os.path.isdir(root):
        return ""
    for d in sorted(glob.glob(os.path.join(root, "chromium-*")), reverse=True):
        for rel in _CHROMIUM_BINARIES:
            p = os.path.join(d, rel)
            if os.path.exists(p):
                return p
    return ""


def pick_browser(pw):
    """Chọn trình duyệt cho automation → trả về ``(executable_path, warning)``.

    Ưu tiên **Chromium riêng của Playwright** (``executable_path=None`` → Playwright tự
    dùng bản bundled) để automation tách biệt hoàn toàn khỏi Chrome/Edge cá nhân của
    người dùng: không dùng chung profile, không ảnh hưởng phiên đăng nhập/tab đang mở,
    và **không bị group policy / tiện ích của máy can thiệp**.

    Nếu máy chưa tải Chromium bundled thì fallback về Chrome/Edge hệ thống, nhưng phải
    cảnh báo: đây là nguồn gốc của kiểu bug "máy này chạy được, máy khách thì không"
    (Chrome chính hãng bị policy công ty, tiện ích, phiên bản khác… chặn đăng nhập).
    """
    expected = ""
    try:
        expected = pw.chromium.executable_path or ""
        if expected and os.path.exists(expected):
            return None, ""
    except Exception:
        pass

    # Lớp 2: driver không trả được đường dẫn (đã gặp ở chế độ frozen) nhưng
    # Chromium vẫn nằm trên đĩa → chỉ thẳng vào binary, đừng tụt xuống Chrome hệ thống.
    scanned = find_installed_chromium()
    if scanned:
        return scanned, ""

    exe = _find_system_browser()
    if exe:
        warn = (
            f"⚠️ Chưa tải Chromium riêng của Playwright → đang tạm dùng trình duyệt hệ thống: {exe}. "
            "Trình duyệt hệ thống chịu ảnh hưởng bởi group policy / tiện ích / phiên bản của máy "
            "nên có thể bị chặn đăng nhập. Chạy `pyflow-backend.exe install-browser` để cài Chromium riêng."
        )
    else:
        warn = (
            "⚠️ Không tìm thấy Chromium riêng lẫn Chrome/Edge hệ thống. "
            "Chạy `pyflow-backend.exe install-browser` để cài Chromium riêng."
        )
    warn += f" (đường dẫn cần có: {expected or playwright_registry_dir()})"
    return exe, warn


# Các policy hay khiến Chrome/Edge "chính hãng" chặn automation.
_BLOCKING_POLICIES = (
    "BrowserSignin", "ForceBrowserSignin", "RestrictSigninToPattern",
    "CloudManagementEnrollmentToken", "ExtensionInstallForcelist",
    "URLBlocklist", "URLAllowlist", "IncognitoModeAvailability",
    "ManagedAccountsSigninRestriction", "ProfileSeparationSettings",
)


def chrome_policy_hint() -> str:
    """Cảnh báo nếu Chrome/Edge của máy đang bị group policy quản lý.

    Đây là nguyên nhân hay gặp của "máy dev chạy được, máy khách treo ở màn hình
    đăng nhập rồi lỗi": policy như ``BrowserSignin=2`` buộc đăng nhập Chrome trên
    profile mới, automation không bấm qua được nên đứng luôn ở màn hình đó tới khi
    timeout — không có bước điều hướng nào chạy. Chromium riêng của Playwright đọc
    key ``Policies\\Chromium`` nên không bị các policy dành cho Chrome/Edge chi phối.
    """
    try:
        import winreg
    except Exception:
        return ""

    hits: list = []
    total = 0
    targets = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Google\Chrome", "Chrome/HKLM"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Policies\Google\Chrome", "Chrome/HKCU"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Edge", "Edge/HKLM"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Policies\Microsoft\Edge", "Edge/HKCU"),
    )
    for root, sub, tag in targets:
        try:
            with winreg.OpenKey(root, sub) as key:
                n_sub, n_val, _ = winreg.QueryInfoKey(key)
                total += n_sub + n_val
                for i in range(n_val):
                    name, value, _ = winreg.EnumValue(key, i)
                    if name in _BLOCKING_POLICIES:
                        hits.append(f"{tag}:{name}={value}")
                for i in range(n_sub):
                    name = winreg.EnumKey(key, i)
                    if name in _BLOCKING_POLICIES:
                        hits.append(f"{tag}:{name}(danh sách)")
        except Exception:
            continue

    if not total:
        return ""
    msg = f"⚠️ Chrome/Edge của máy này đang bị group policy quản lý ({total} thiết lập)"
    if hits:
        msg += " — trong đó có policy dễ chặn automation: " + ", ".join(hits[:6])
    msg += (
        ". Policy kiểu bắt buộc đăng nhập Chrome sẽ giữ cửa sổ ở màn hình đăng nhập và "
        "automation không đi tiếp được bước nào. Cài Chromium riêng "
        "(`pyflow-backend.exe install-browser`) để không bị policy của máy can thiệp."
    )
    return msg


# Windows/macOS: KHÔNG được truyền --no-sandbox. Playwright tự thêm cờ này khi
# chromium_sandbox != True, và Chrome/Edge **chính hãng** sẽ hiện thanh vàng
# "You are using an unsupported command-line flag: --no-sandbox" (đo được: infobar
# +56px, đẩy layout xuống) — vừa xấu vừa là dấu hiệu automation cho site bot-detect.
# Chromium bundled của Playwright không hiện thanh này nên trước đây không ai thấy.
# Chỉ Linux (container/root) mới thực sự cần tắt sandbox.
CHROMIUM_SANDBOX = True
SANDBOX_ARGS = [] if CHROMIUM_SANDBOX else ["--no-sandbox", "--disable-dev-shm-usage"]


# Flag tắt hộp thoại "Lưu mật khẩu?" và các popup gây nhiễu automation.
# Dùng chung cho cả lúc chạy workflow và lúc ghi thao tác (recorder).
QUIET_BROWSER_ARGS = [
    "--disable-save-password-bubble",       # tắt bong bóng "Lưu mật khẩu?"
    "--password-store=basic",               # không gọi keyring/credential manager của OS
    "--disable-notifications",
    "--no-default-browser-check",
    "--no-first-run",
    "--disable-features=PasswordLeakDetection,AutofillServerCommunication",
    "--test-type",                          # Ẩn cảnh báo "--no-sandbox"
]


def harden_profile_prefs(profile_dir: str):
    """Ghi Preferences của profile để Chrome KHÔNG hỏi lưu mật khẩu.

    Launch flag một mình không đủ trên Chrome mới — pref `credentials_enable_service`
    mới là thứ quyết định. Hàm này MERGE vào Preferences sẵn có (không ghi đè) để giữ
    nguyên các thiết lập/phiên đăng nhập đã lưu trong profile.
    Gọi TRƯỚC khi launch persistent context.
    """
    try:
        default_dir = os.path.join(profile_dir, "Default")
        os.makedirs(default_dir, exist_ok=True)
        pref_path = os.path.join(default_dir, "Preferences")

        data = {}
        if os.path.exists(pref_path):
            try:
                with open(pref_path, "r", encoding="utf-8") as f:
                    data = json.load(f) or {}
            except Exception:
                data = {}
        if not isinstance(data, dict):
            data = {}

        # Tắt password manager (khoá then chốt cho hộp thoại "Lưu mật khẩu?")
        data["credentials_enable_service"] = False
        data["credentials_enable_autosignin"] = False

        profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
        profile["password_manager_enabled"] = False
        profile["password_manager_leak_detection"] = False
        data["profile"] = profile

        # Tắt luôn thanh gợi ý dịch trang (hay che mất nội dung khi automation)
        translate = data.get("translate") if isinstance(data.get("translate"), dict) else {}
        translate["enabled"] = False
        data["translate"] = translate

        with open(pref_path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        # Không được để lỗi ghi pref làm chết cả lượt chạy
        pass


# Global registry for keeping browser sessions alive across blocks in the same run
_active_browser_sessions = {}


def force_kill_browser_by_marker(marker: str):
    """Tắt CỨNG tiến trình Chrome/Edge có `marker` (thường là run_id) trong command line.

    Dùng khi người dùng bấm Dừng nhưng khối Browser đang kẹt trong 1 lệnh Playwright
    (VD retry click chờ timeout) — không thể ngắt từ thread khác. Kill tiến trình khiến
    lệnh Playwright đang treo lập tức raise "browser closed" → vòng lặp thoát ngay.
    An toàn: chỉ khớp tiến trình có đúng marker (run_id là uuid, duy nhất).
    """
    if not marker:
        return
    import subprocess
    try:
        ps = (
            "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
            "Where-Object { $_.CommandLine -like '*" + marker + "*' } | "
            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass


# Thread (ident) còn sót session Playwright không đóng nổi → KHÔNG được mở
# Playwright mới trên đó nữa. Xem giải thích ở mark_thread_poisoned().
_poisoned_threads = set()


def mark_thread_poisoned(log: Optional[Callable] = None, language: str = "vi") -> bool:
    """Phát hiện & ghi nhận thread hiện tại còn sót event loop của Playwright.

    Gọi sau mỗi lần dọn Playwright. **Không cứu được thread** — chỉ đánh dấu.

    Lý do (đã trả giá bằng bug thật — chạy workflow, bấm Dừng, chạy lại là lỗi
    "It looks like you are using Playwright Sync API inside the asyncio loop"):

    - Playwright sync chạy event loop BÊN TRONG 1 greenlet
      (``greenlet_main: self._loop.run_until_complete(...)``). Trong lúc code ta
      chạy, greenlet đó treo giữa ``run_until_complete`` nên với thread này
      ``asyncio.get_running_loop()`` vẫn trả về loop và ``is_running()`` là True.
    - ``PlaywrightContextManager.__enter__`` chỉ chịu chạy khi thread KHÔNG có
      loop đang chạy, và loop chỉ được đóng ở CUỐI ``__exit__`` (``pw.stop()``).
      Nếu ``stop()`` nổ giữa đường (browser bị ``Stop-Process`` từ nút Dừng →
      greenlet dispatcher chết → ``switch()`` lỗi) thì ``loop.close()`` không bao
      giờ chạy. ``__exit__`` còn set ``_exit_was_called = True`` ngay đầu hàm nên
      gọi lại ``stop()`` cũng vô ích.
    - Thread này thuộc ``_WORKFLOW_EXECUTOR`` và được TÁI SỬ DỤNG. Sau khi 1 run
      bị Dừng, nó là thread rảnh duy nhất nên run kế tiếp chắc chắn nhận đúng nó
      → lỗi tái hiện 100%.

    ĐÃ THỬ VÀ THẤT BẠI — đừng làm lại: xoá cờ bằng
    ``asyncio.events._set_running_loop(None)`` rồi ``loop.close()`` KHÔNG cứu được.
    ``close()`` báo "Cannot close a running event loop" (``_thread_id`` của loop vẫn
    được set vì greenlet treo giữa ``run_forever``), greenlet cũ vẫn sống, nên
    ``sync_playwright().start()`` lần 2 đụng task của session cũ và **treo hẳn** —
    còn tệ hơn lỗi ban đầu vì không có thông báo gì.

    Trả về True nếu thread đang bị nhiễm.
    """
    import asyncio

    try:
        running = asyncio._get_running_loop()
    except Exception:
        running = None

    if running is None:
        return False

    _poisoned_threads.add(threading.get_ident())
    if log:
        log("warning", tr(language, "browser_thread_poisoned_warning"))
    return True


def cleanup_browser(run_id: str, log: Optional[Callable] = None, language: str = "vi"):
    """Đóng dọn dẹp browser của một lượt chạy khi workflow kết thúc.

    3 lệnh đóng đều có thể nổ khi browser đã bị force-kill từ thread khác (nút
    Dừng gọi ``force_kill_browser_by_marker``). Trước đây cả 3 bị ``except: pass``
    im lặng nên không ai biết, mà hậu quả lại hiện ra ở lượt chạy SAU dưới dạng
    lỗi "Sync API inside the asyncio loop" — nên giờ log lại.
    """
    if run_id not in _active_browser_sessions:
        return
    session = _active_browser_sessions.pop(run_id)
    try:
        for what, fn in (
            ("context", lambda: session["context"].close()),
            ("browser", lambda: session["browser"].close() if session.get("browser") else None),
            ("playwright", lambda: session["pw"].stop()),
        ):
            try:
                fn()
            except Exception as e:
                if log:
                    log("warning", tr(language, "browser_cleanup_warning", what=what, error_type=type(e).__name__, error=e))
    finally:
        # Kiểm tra DÙ pw.stop() thành công hay thất bại: nếu thread còn sót loop
        # thì đánh dấu để không mở Playwright trên nó nữa (không cứu được).
        mark_thread_poisoned(log, language)

def run_browser_block(
    block_id: str,
    workflow_id: str,
    run_id: str,
    steps: list,
    input_data=None,
    headless: bool = True,
    log_callback: Optional[Callable] = None,
    output_dir: str = "",
    stop_event=None,
    browser_profile_dir: str = "",
    language: str = "vi",
) -> dict:
    """
    Chạy một block Browser với Playwright.
    Sử dụng sync_playwright và tái sử dụng browser nếu chạy nhiều block trong cùng 1 run_id.
    """
    def log(level, msg):
        if log_callback:
            log_callback(block_id, level, msg)

    log("info", tr(language, "browser_block_header", block_id=block_id, count=len(steps), headless=headless))

    collected_data = {}
    
    # Khởi tạo sẵn giá trị rỗng cho các biến sắp được lấy
    # Tránh việc step bị lỗi/bỏ qua dẫn đến giữ nguyên giá trị của vòng lặp trước đó.
    for step in steps:
        action = step.get("action", "")
        if action in ["get_text", "get_attribute", "get_all_text", "get_url", "screenshot", "evaluate_js", "click_and_download"]:
            key = step.get("key_name", "result")
            collected_data[key] = ""

    try:
        from playwright.sync_api import sync_playwright

        if run_id not in _active_browser_sessions:
            log("info", tr(language, "browser_launching_new"))
            # KHÔNG cố "dọn rồi start lại" trên thread đã nhiễm: đã thử và thất
            # bại. loop cũ không đóng được (Cannot close a running event loop vì
            # greenlet dispatcher treo giữa run_forever), greenlet cũ vẫn sống nên
            # start() lần 2 đụng task của session cũ và TREO HẲN — tệ hơn lỗi
            # "Sync API inside the asyncio loop". Thread nhiễm là không cứu được;
            # cách đúng là đừng để thread pool bị nhiễm (xem _poisoned_threads).
            if threading.get_ident() in _poisoned_threads:
                raise RuntimeError(tr(language, "browser_thread_poisoned_error"))
            pw = sync_playwright().start()

            def _abort_playwright_startup():
                """Dọn khi mở trình duyệt THẤT BẠI, trước lúc session kịp được đăng ký.

                Bắt buộc phải có: cho tới khi `_active_browser_sessions[run_id]` được
                gán ở cuối khối này, cleanup_browser() sẽ return ngay ở nhánh
                `run_id not in _active_browser_sessions` và KHÔNG dọn gì cả. Hệ quả
                trước đây, mỗi lần launch lỗi (EDR chặn --remote-debugging-pipe,
                đường dẫn profile > 260 ký tự, group policy giữ Chrome):
                  1. tiến trình node.exe của driver Playwright sống tới khi tắt
                     backend — chạy lại lần nữa là thêm một tiến trình nữa;
                  2. thread vẫn còn event loop treo nhưng KHÔNG bị đánh dấu, nên run
                     kế tiếp trúng đúng thread đó và chết với "Sync API inside the
                     asyncio loop" — đúng lỗi mà cả docstring của
                     mark_thread_poisoned() nói là đã xử lý.
                """
                try:
                    pw.stop()
                except Exception:
                    pass
                mark_thread_poisoned(log, language)

            try:
                # Dùng Chromium riêng của Playwright (tách khỏi Chrome/Edge người dùng đang
                # mở PyFlow) để không tranh GPU gây "đen màn hình". Fallback Chrome hệ thống.
                browser_exe, browser_warn = pick_browser(pw)
            except Exception:
                _abort_playwright_startup()
                raise
            log("info", tr(language, "browser_engine_label", engine=(tr(language, "browser_engine_playwright") if browser_exe is None else browser_exe)))
            if browser_warn:
                log("warning", browser_warn)
                # Chỉ soi policy khi buộc phải dùng Chrome/Edge hệ thống — Chromium
                # riêng không đọc các policy đó nên không cần làm nhiễu log.
                policy_warn = chrome_policy_hint()
                if policy_warn:
                    log("warning", policy_warn)

            # Tắt GPU khi: (a) chạy ẩn; hoặc (b) buộc dùng Chrome/Edge hệ thống
            # (browser_exe != None) — trường hợp dễ tranh GPU với tab PyFlow gây "đen màn hình".
            launch_args = list(SANDBOX_ARGS)
            # Luôn tắt GPU hardware để tránh lỗi đen màn hình do tranh chấp GPU với UI PyFlow (WebView2).
            # BỎ CỜ --disable-software-rasterizer để WebGL có thể fallback về SwiftShader (CPU),
            # giúp vượt qua các bài kiểm tra Bot Detection (như Cloudflare) khi đăng nhập.
            launch_args += ["--disable-gpu"]

            # Ẩn cờ Automation của Chromium để vượt qua các tường lửa (như Viettel WAF/Cloudflare)
            launch_args += ["--disable-blink-features=AutomationControlled"]

            # Không hỏi "Lưu mật khẩu?" / không hiện popup gây nhiễu automation
            launch_args += QUIET_BROWSER_ARGS

            log("info", tr(language, "browser_opening_window", headless=headless))

            # Khi chạy chế độ xem trình duyệt / debug (not headless): phóng to tối đa toàn màn hình
            # và đặt no_viewport=True để Chromium tự động lấp đầy kích thước màn hình máy tính.
            if not headless:
                launch_args.append("--start-maximized")
            else:
                screen = headless_screen()
                size = {"width": screen["width"], "height": screen["height"]}
                launch_args.append(f"--window-size={size['width']},{size['height']}")

            # Cả 2 chế độ đều "toàn màn hình": debug = cửa sổ phóng to thật; headless = đúng
            # kích thước + tỉ lệ scale của màn hình máy này (headless_screen). Người dùng dựng
            # bước ở chế độ debug rồi tắt debug để chạy thật — bố cục phải y hệt. Trước đây
            # headless cố định 1280x800: trang kiểu Bravo thu menu thành icon ở bề ngang hẹp
            # → "Chờ phần tử: text=Quản lý mua hàng" hết 20s dù bật debug thì chạy được.
            if headless:
                context_viewport_args = {"viewport": size, "screen": size,
                                         "device_scale_factor": screen["scale"]}
            else:
                context_viewport_args = {"no_viewport": True}

            try:
                if browser_profile_dir:
                    os.makedirs(browser_profile_dir, exist_ok=True)
                    harden_profile_prefs(browser_profile_dir)
                    context = pw.chromium.launch_persistent_context(
                        user_data_dir=browser_profile_dir,
                        executable_path=browser_exe,
                        headless=headless,
                        args=launch_args,
                        chromium_sandbox=CHROMIUM_SANDBOX,
                        ignore_default_args=["--enable-automation"],
                        **context_viewport_args
                    )
                    page = context.pages[0] if context.pages else context.new_page()
                    browser = None
                else:
                    browser = pw.chromium.launch(
                        executable_path=browser_exe,
                        headless=headless,
                        args=launch_args,
                        chromium_sandbox=CHROMIUM_SANDBOX,
                        ignore_default_args=["--enable-automation"]
                    )
                    context = browser.new_context(
                        **context_viewport_args
                    )
                    page = context.new_page()
            except Exception as e:
                # Đây là chỗ log hay dừng lại trên máy khách mà không rõ lý do —
                # in đủ ngữ cảnh để chẩn đoán từ xa thay vì phải mò.
                log("error", tr(language, "browser_launch_failed", error=e))
                log("error", tr(language, "browser_launch_failed_engine_line", engine=(browser_exe or tr(language, "browser_engine_playwright"))))
                log("error", tr(language, "browser_launch_failed_profile_line", profile=(browser_profile_dir or tr(language, "browser_profile_not_used"))))
                log("error", tr(language, "browser_launch_failed_hint"))
                # Session chưa được đăng ký nên cleanup_browser() sẽ không dọn hộ.
                _abort_playwright_startup()
                raise
            
            # Ẩn thuộc tính webdriver trong Javascript
            context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
            if headless:
                _hide_headless_user_agent(context, page)

            # Ghi phiên bản thật đang chạy — để so máy dev vs máy khách khi có sự cố
            # (Chromium riêng và Chrome hệ thống cho ra UA khác nhau).
            try:
                ua = page.evaluate("() => navigator.userAgent")
                ver = re.search(r"Chrome/([\d.]+)", ua or "")
                log("info", tr(language, "browser_ready_with_version", version=(ver.group(1) if ver else '?')))
            except Exception:
                log("info", tr(language, "browser_ready"))


            _active_browser_sessions[run_id] = {
                "pw": pw,
                "browser": browser,
                "context": context,
                "page": page
            }
        else:
            log("info", tr(language, "browser_reusing"))

        session = _active_browser_sessions[run_id]
        page = session["page"]

        step_count = len(steps)
        log("info", tr(language, "browser_step_gap", seconds=f"{STEP_GAP_SEC:g}"))
        prev_action = None                   # bước đã chạy ngay trước (None = chưa có)
        for i, step in enumerate(steps, 1):
            if stop_event and stop_event.is_set():
                log("warning", tr(language, "browser_stopped_by_user"))
                return {
                    "success": False,
                    "output_data": collected_data if collected_data else None,
                    "error": "stopped",
                    "stopped": True,
                }

            if not step.get("action"):
                continue

            # Nghỉ giữa 2 bước liên tiếp: máy chạy nhanh hơn trang web (render lại, request
            # chạy nền, mở khóa ô nhập…) nên bước sau hay chạm vào thứ chưa sẵn sàng. Đợi theo
            # stop_event để bấm Dừng vẫn có tác dụng ngay, không phải chờ hết nhịp nghỉ.
            # Bước "Dừng chờ" tự nó đã là khoảng nghỉ → không cộng thêm.
            if (prev_action is not None and prev_action not in PASSIVE_ACTIONS
                    and step.get("action") != "wait"):
                if _sleep_unless_stopped(STEP_GAP_SEC, stop_event):
                    log("warning", tr(language, "browser_stopped_by_user"))
                    return {
                        "success": False,
                        "output_data": collected_data if collected_data else None,
                        "error": "stopped",
                        "stopped": True,
                    }
            prev_action = step.get("action")

            action = step.get("action", "")
            label = tr_action(action, language, ACTION_LABELS.get(action, action))
            note_str = f" — {step['note']}" if step.get("note") else ""
            log("info", f"   [{i}/{step_count}] {label}{note_str}")

            new_step = {**step}
            current_vars = {}
            if input_data and isinstance(input_data, dict):
                current_vars.update(input_data)
            current_vars.update(collected_data)
            
            if current_vars:
                for step_key, step_val in new_step.items():
                    # key_name là TÊN biến người dùng đặt, không phải chuỗi template
                    # → không nội suy (đồng bộ với NON_INTERPOLATED_KEYS của executor).
                    if step_key == "key_name":
                        continue
                    if isinstance(step_val, str) and "{{" in step_val:
                        new_step[step_key] = _interpolate_once(step_val, current_vars)
            step = new_step

            result = execute_step(page, step, collected_data, log_callback, block_id, output_dir, stop_event=stop_event, language=language)

            if not result.success:
                if getattr(result, "stopped", False):
                    return {
                        "success": False,
                        "output_data": collected_data if collected_data else None,
                        "error": "stopped",
                        "stopped": True,
                    }
                if step.get("continue_on_error", False):
                    log("warning", tr(language, "step_error_skipped", i=i))
                else:
                    log("error", tr(language, "step_failed_stopping", i=i))
                    if headless:
                        _save_failure_screenshot(page, output_dir, block_id, i, log, language)
                    return {
                        "success": False,
                        "output_data": collected_data if collected_data else None,
                        "error": result.error,
                    }

        out = collected_data if collected_data else None
        log("success", tr(language, "browser_block_done", count=len(collected_data)))
        return {
            "success": True,
            "output_data": out,
            "error": None,
        }

    except Exception as e:
        log("error", tr(language, "browser_block_internal_error", error=e))
        return {
            "success": False,
            "output_data": collected_data if collected_data else None,
            "error": str(e),
        }
