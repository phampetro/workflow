"""Khối "Tách Excel": chia 1 file thành nhiều file trong thư mục output.

3 cách tách:
- ``files``  : chia đều thành N file (phần dư dồn vào các file đầu: 10 dòng / 3 = 4+3+3).
- ``rows``   : mỗi file M dòng dữ liệu, file cuối lấy phần còn lại.
- ``column`` : mỗi giá trị khác nhau ở 1 cột thành 1 file (theo thứ tự xuất hiện).

N dòng tiêu đề đầu file được LẶP LẠI ở đầu mỗi file. File .xlsx/.xlsm đọc bằng openpyxl
để giữ định dạng tiêu đề (font, màu, ô gộp, độ rộng cột, cố định dòng) và định dạng số
của dữ liệu (ngày, tiền); .xls/.csv đọc bằng pandas (không có định dạng để giữ).

Tên file: ``<gốc>_1.xlsx``, ``<gốc>_2.xlsx``… (từ 10 file đánh số ``_01``, ``_02`` để sắp
xếp đúng); tách theo cột: ``<gốc>_<giá trị>.xlsx``.

File cũ của lần tách trước được XOÁ trước khi ghi (tách 5 file rồi lần sau còn 3 thì
``_4``, ``_5`` không còn nằm lại để bị gửi nhầm). Chỉ xoá đúng các file chính khối này
đã tạo, ghi trong ``.<gốc>.split.json`` — KHÔNG xoá theo mẫu ``<gốc>_*`` vì sẽ trúng
file của khối khác (VD ``andiem_edited.xlsx`` khi tách ``andiem``).
"""
import json
import re
from copy import copy
from pathlib import Path

import pandas as pd

from services.excel_edit import _cell_text, col_to_index, read_grid, write_grid

MODES = ("files", "rows", "column")
MAX_FILES = 1000            # chặn tách theo cột có hàng nghìn giá trị khác nhau
_BAD_NAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


class SplitExcelError(Exception):
    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code = code
        self.params = params


# ── Chia dòng ────────────────────────────────────────────────────────────────

def plan_chunks(n_data: int, mode: str, amount: int) -> list:
    """[(start, end)] chỉ số dòng dữ liệu (0-based, end loại trừ) cho mode files/rows."""
    if amount is None or amount < 1:
        raise SplitExcelError("bad_count" if mode == "files" else "bad_rows_per_file")
    if mode == "files":
        n = min(amount, n_data)                 # không tạo file rỗng
        size, extra = divmod(n_data, n)
        out, start = [], 0
        for i in range(n):
            end = start + size + (1 if i < extra else 0)
            out.append((start, end))
            start = end
        return out
    return [(s, min(s + amount, n_data)) for s in range(0, n_data, amount)]


def group_by_value(values: list) -> list:
    """[(khoá, [chỉ số dòng])] theo thứ tự xuất hiện; ô trống thành khoá ''."""
    groups: dict = {}
    for i, v in enumerate(values):
        groups.setdefault(_cell_text(v).strip(), []).append(i)
    return list(groups.items())


def _safe_part(text: str) -> str:
    s = _BAD_NAME_CHARS.sub("_", text).strip(" .")
    return (s[:80] or "trong")


def part_names(base: str, keys: list, numbered: bool) -> list:
    if numbered:
        width = len(str(len(keys))) if len(keys) >= 10 else 1
        return [f"{base}_{i:0{width}d}.xlsx" for i in range(1, len(keys) + 1)]
    names, seen = [], set()
    for k in keys:
        stem = f"{base}_{_safe_part(k)}"
        name, n = f"{stem}.xlsx", 2
        while name.lower() in seen:              # "a/b" và "a_b" ra cùng tên → thêm số
            name, n = f"{stem}_{n}.xlsx", n + 1
        seen.add(name.lower())
        names.append(name)
    return names


# ── Dọn file của lần tách trước ──────────────────────────────────────────────

def _manifest(out_dir: Path, base: str) -> Path:
    return out_dir / f".{base}.split.json"


def remove_previous_parts(out_dir: Path, base: str) -> list:
    m = _manifest(out_dir, base)
    removed = []
    try:
        old = json.loads(m.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return removed
    for name in old if isinstance(old, list) else []:
        p = out_dir / Path(str(name)).name           # chỉ tên thuần, không ra ngoài output
        if p.is_file():
            try:
                p.unlink()
            except PermissionError:
                raise SplitExcelError("file_locked", file=p.name)
            removed.append(p.name)
    return removed


# ── Tách ─────────────────────────────────────────────────────────────────────

def _copy_style(src, dst):
    if src.has_style:
        dst.font, dst.border, dst.fill = copy(src.font), copy(src.border), copy(src.fill)
        dst.alignment, dst.protection = copy(src.alignment), copy(src.protection)
        dst.number_format = src.number_format


def _trim_empty_tail(rows: list) -> list:
    while rows and all(c.value in (None, "") for c in rows[-1]):
        rows.pop()
    return rows


def _write_xlsx_parts(src: Path, sheet: str, header: int, out_dir: Path, base: str, mode: str,
                      amount, column):
    import openpyxl
    wb = openpyxl.load_workbook(src, data_only=True)        # giá trị đã tính, không công thức
    if sheet:
        if sheet not in wb.sheetnames:
            raise SplitExcelError("sheet_not_found", sheet=sheet, sheets=", ".join(wb.sheetnames))
        ws = wb[sheet]
    else:
        ws = wb.active
    rows = _trim_empty_tail([list(r) for r in ws.iter_rows()])
    head, data = rows[:header], rows[header:]
    groups = _plan(data, mode, amount, column, lambda r, idx: r[idx].value if idx < len(r) else None,
                   ws.max_column)
    names = part_names(base, [k for k, _ in groups], numbered=mode != "column")
    head_merges = [str(r) for r in ws.merged_cells.ranges if r.max_row <= header]
    for (_key, idxs), name in zip(groups, names, strict=True):
        nwb = openpyxl.Workbook()
        nws = nwb.active
        nws.title = ws.title
        for key, dim in ws.column_dimensions.items():
            if dim.width:
                nws.column_dimensions[key].width = dim.width
        for r_i, row in enumerate(head, 1):
            if ws.row_dimensions[r_i].height:
                nws.row_dimensions[r_i].height = ws.row_dimensions[r_i].height
            for c in row:
                nc = nws.cell(row=r_i, column=c.column, value=c.value)
                _copy_style(c, nc)
        for rng in head_merges:
            nws.merge_cells(rng)
        if ws.freeze_panes and header:
            nws.freeze_panes = ws.freeze_panes
        for out_r, i in enumerate(idxs, header + 1):
            for c in data[i]:
                if c.value is None:
                    continue
                nc = nws.cell(row=out_r, column=c.column, value=c.value)
                if c.number_format and c.number_format != "General":
                    nc.number_format = c.number_format   # giữ ngày/tiền đúng định dạng
        try:
            nwb.save(out_dir / name)
        except PermissionError:
            raise SplitExcelError("file_locked", file=name)
    return names, len(data)


def _write_grid_parts(src: Path, sheet: str, header: int, out_dir: Path, base: str, mode: str,
                      amount, column):
    df = read_grid(src, sheet)
    head, data = df.iloc[:header], df.iloc[header:].reset_index(drop=True)
    groups = _plan([data.iloc[i].tolist() for i in range(len(data))], mode, amount, column,
                   lambda r, idx: r[idx] if idx < len(r) else None, df.shape[1])
    names = part_names(base, [k for k, _ in groups], numbered=mode != "column")
    for (_key, idxs), name in zip(groups, names, strict=True):
        try:
            write_grid(pd.concat([head, data.iloc[idxs]]), out_dir / name, sheet)
        except PermissionError:
            raise SplitExcelError("file_locked", file=name)
    return names, len(data)


def _plan(data: list, mode: str, amount, column, cell_value, n_cols) -> list:
    """[(khoá, [chỉ số dòng dữ liệu])] cho từng file sẽ tạo."""
    if not data:
        raise SplitExcelError("no_data")
    if mode == "column":
        if not re.fullmatch(r"[A-Za-z]{1,3}", str(column or "").strip()):
            raise SplitExcelError("bad_column", col=column)
        idx = col_to_index(str(column).strip())
        if idx >= n_cols:
            raise SplitExcelError("col_out_of_range", col=str(column).upper(), max=n_cols)
        groups = group_by_value([cell_value(r, idx) for r in data])
    else:
        groups = [(str(i), list(range(s, e))) for i, (s, e) in enumerate(plan_chunks(len(data), mode, amount), 1)]
    if len(groups) > MAX_FILES:
        raise SplitExcelError("too_many_files", count=len(groups), max=MAX_FILES)
    return groups


def split_excel(src: Path, out_dir: Path, base: str, mode: str, amount=None, column=None,
                sheet: str = "", header_rows: int = 1) -> dict:
    """Tách ``src`` → các file trong ``out_dir``. Trả {files, rows, removed}."""
    if mode not in MODES:
        raise SplitExcelError("bad_mode", mode=mode)
    header = max(0, int(header_rows or 0))
    out_dir.mkdir(parents=True, exist_ok=True)
    removed = remove_previous_parts(out_dir, base)
    writer = _write_xlsx_parts if src.suffix.lower() in (".xlsx", ".xlsm") else _write_grid_parts
    names, n_rows = writer(src, sheet, header, out_dir, base, mode, amount, column)
    _manifest(out_dir, base).write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
    return {"files": names, "rows": n_rows, "removed": removed}
