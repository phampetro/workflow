"""Logic cho khối "Xử lý Excel" (`excel_edit`): xóa dòng/cột, lọc theo cột, xóa dòng trống/trùng,
sắp xếp, dọn dữ liệu trong ô, thêm cột.

File Excel được đọc thành LƯỚI THÔ (header=None) để số dòng / chữ cái cột khớp
đúng với những gì người dùng thấy trong Excel (dòng 1 = dòng đầu tiên kể cả dòng
tiêu đề, cột A = cột đầu). Các bước chạy lần lượt từ trên xuống nên số dòng/cột ở
bước sau tính theo kết quả của bước trước.

Module không biết gì về log/ngôn ngữ: lỗi người dùng được ném dưới dạng
`ExcelEditError(code, **params)`, executor dịch qua `tr("excel_edit_err_<code>")`.
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd


class ExcelEditError(Exception):
    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code = code
        self.params = params


OPS = ("delete_rows", "filter", "delete_cols", "delete_blank", "dedupe", "sort", "clean", "add_col")
# Kiểu so khớp của bước lọc. "contains" là mặc định (bước cũ không có field match).
MATCHES = ("contains", "exact", "starts", "ends", "empty", "not_empty", "gt", "lt", "between", "regex")

_SPLIT = re.compile(r"[,\s;]+")
_NUM_TOKEN = re.compile(r"^(\d+)(?:-(\d+))?$")
_COL_TOKEN = re.compile(r"^([A-Za-z]{1,3})(?:-([A-Za-z]{1,3}))?$")


def col_to_index(letters: str) -> int:
    """'A' -> 0, 'Z' -> 25, 'AA' -> 26."""
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _tokens(spec: str) -> list:
    # "1 - 10" -> "1-10" để khoảng trắng quanh dấu gạch không bị tách thành 3 token
    spec = re.sub(r"\s*-\s*", "-", str(spec or "").strip())
    return [t for t in _SPLIT.split(spec) if t]


def parse_row_spec(spec: str) -> list:
    """'1,2' / '1-10' / '1,3,5-8' -> [(1,1), (3,3), (5,8)] (số dòng 1-based)."""
    toks = _tokens(spec)
    if not toks:
        raise ExcelEditError("bad_rows", spec=spec)
    out = []
    for t in toks:
        m = _NUM_TOKEN.match(t)
        if not m:
            raise ExcelEditError("bad_rows", spec=spec)
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if min(a, b) < 1:
            raise ExcelEditError("bad_rows", spec=spec)
        out.append((min(a, b), max(a, b)))
    return out


def parse_col_spec(spec: str) -> list:
    """'A B C' / 'A,C' / 'A-C' -> [(0,0), (1,1), ...] (chỉ số cột 0-based)."""
    toks = _tokens(spec)
    if not toks:
        raise ExcelEditError("bad_cols", spec=spec)
    out = []
    for t in toks:
        m = _COL_TOKEN.match(t)
        if not m:
            raise ExcelEditError("bad_cols", spec=spec)
        a = col_to_index(m.group(1))
        b = col_to_index(m.group(2)) if m.group(2) else a
        out.append((min(a, b), max(a, b)))
    return out


def _cell_text(v) -> str:
    if v is None or pd.isna(v):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))  # 123.0 -> "123" để lọc "123" khớp ô số
    return str(v)


def _delete_rows(df: pd.DataFrame, spec: str) -> pd.DataFrame:
    n = len(df)
    keep = np.ones(n, dtype=bool)
    for a, b in parse_row_spec(spec):
        lo, hi = a - 1, min(b, n)  # dòng vượt quá số dòng hiện có thì bỏ qua
        if lo < hi:
            keep[lo:hi] = False
    return df[keep].reset_index(drop=True)


def _delete_cols(df: pd.DataFrame, spec: str) -> pd.DataFrame:
    n = df.shape[1]
    keep = np.ones(n, dtype=bool)
    for a, b in parse_col_spec(spec):
        lo, hi = a, min(b + 1, n)  # cột vượt quá số cột hiện có thì bỏ qua
        if lo < hi:
            keep[lo:hi] = False
    out = df.iloc[:, np.flatnonzero(keep)].copy()
    out.columns = range(out.shape[1])
    return out


def _single_col(spec: str, df: pd.DataFrame) -> int:
    """'A' -> chỉ số cột 0-based; chỉ nhận đúng 1 cột và phải tồn tại."""
    toks = _tokens(spec)
    m = _COL_TOKEN.match(toks[0]) if len(toks) == 1 else None
    if not m or m.group(2):
        raise ExcelEditError("bad_cols", spec=spec)
    idx = col_to_index(m.group(1))
    if idx >= df.shape[1]:
        raise ExcelEditError("col_out_of_range", col=m.group(1).upper(), max=df.shape[1])
    return idx


def _col_indexes(spec: str, df: pd.DataFrame) -> list:
    """Danh sách cột 0-based từ 'A,C-E'; rỗng = mọi cột. Cột vượt quá dữ liệu thì bỏ qua."""
    if not str(spec or "").strip():
        return list(range(df.shape[1]))
    out = []
    for a, b in parse_col_spec(spec):
        out += [i for i in range(a, b + 1) if i < df.shape[1]]
    return sorted(set(out))


def _to_number(v):
    """Ô -> float, hoặc NaN nếu không phải số. Ô số của Excel giữ nguyên; ô chữ '1 234.5' cũng được."""
    if isinstance(v, bool):
        return np.nan
    if isinstance(v, (int, float, np.integer, np.floating)):
        return float(v)
    try:
        return float(str(v).strip().replace(" ", "").replace("\xa0", ""))
    except ValueError:
        return np.nan


def _parse_num(text: str, col: str) -> float:
    try:
        return float(str(text).strip().replace(" ", ""))
    except ValueError:
        raise ExcelEditError("bad_number", col=col, text=text) from None


def _filter_rows(df: pd.DataFrame, column: str, mode: str, text: str,
                 case_sensitive: bool, keep_header_rows: int, match: str = "contains") -> pd.DataFrame:
    idx = _single_col(column, df)
    col = column.strip().upper()
    if match not in MATCHES:
        match = "contains"
    # "Để trống / Không trống" không cần nội dung; các kiểu còn lại bắt buộc có.
    if match not in ("empty", "not_empty") and not str(text).strip():
        raise ExcelEditError("empty_filter_text", col=col)
    if len(df) == 0:
        return df

    raw = df.iloc[:, idx]
    cells = raw.map(_cell_text)
    hit = np.zeros(len(df), dtype=bool)

    if match in ("empty", "not_empty"):
        hit = (cells.str.strip() == "").to_numpy(dtype=bool)
        if match == "not_empty":
            hit = ~hit
    elif match in ("gt", "lt", "between"):
        # So sánh SỐ (ô không phải số thì không khớp). gt/lt: "100"; between: "10,100" (gồm 2 đầu).
        nums = raw.map(_to_number).to_numpy(dtype=float)
        if match == "between":
            parts = [x for x in str(text).split(",") if x.strip()]
            if len(parts) != 2:
                raise ExcelEditError("bad_between", col=col, text=text)
            lo, hi = sorted(_parse_num(x, col) for x in parts)
            with np.errstate(invalid="ignore"):
                hit = (nums >= lo) & (nums <= hi)
        else:
            limit = _parse_num(text, col)
            with np.errstate(invalid="ignore"):
                hit = (nums > limit) if match == "gt" else (nums < limit)
    elif match == "regex":
        try:
            rx = re.compile(str(text), 0 if case_sensitive else re.IGNORECASE)
        except re.error as e:
            raise ExcelEditError("bad_regex", col=col, text=text, error=str(e)) from None
        hit = cells.map(lambda c: rx.search(c) is not None).to_numpy(dtype=bool)
    else:
        # Nhiều giá trị cách nhau dấu phẩy: ô khớp khi thoả BẤT KỲ giá trị nào (giữ/xoá dòng
        # có NVNPP015 hoặc NVNPP017…). Bỏ khoảng trắng 2 đầu mỗi giá trị, bỏ giá trị rỗng.
        # Giá trị lấy từ {{biến}} chứa danh sách cách dấu phẩy cũng được tách y vậy.
        values = [v.strip() for v in str(text).split(",")]
        values = [v for v in values if v]
        if not values:
            raise ExcelEditError("empty_filter_text", col=col)
        if not case_sensitive:
            cells, values = cells.str.lower(), [v.lower() for v in values]
        if match == "exact":
            # "Bằng chính xác": cả ô (bỏ khoảng trắng 2 đầu) phải đúng bằng 1 giá trị. "Có chứa"
            # với "0" từng xoá oan 960, 60, 720… (898/3965 dòng thật, 12/2026). Ô số 960.0 so
            # theo "960" (_cell_text), nên gõ "0" khớp ô số 0.
            cells = cells.str.strip()
            for v in values:
                hit |= (cells == v).to_numpy(dtype=bool)
        elif match == "starts":
            cells = cells.str.lstrip()
            for v in values:
                hit |= cells.str.startswith(v).to_numpy(dtype=bool)
        elif match == "ends":
            cells = cells.str.rstrip()
            for v in values:
                hit |= cells.str.endswith(v).to_numpy(dtype=bool)
        else:
            for v in values:
                hit |= cells.str.contains(v, regex=False).to_numpy(dtype=bool)

    keep = hit if mode == "keep" else ~hit
    keep = np.array(keep, dtype=bool)
    keep[:max(0, keep_header_rows)] = True  # dòng tiêu đề luôn được giữ lại
    return df[keep].reset_index(drop=True)


def _split_header(df: pd.DataFrame, keep_header_rows: int):
    n = max(0, min(int(keep_header_rows or 0), len(df)))
    return df.iloc[:n], df.iloc[n:]


def _join(head: pd.DataFrame, body: pd.DataFrame) -> pd.DataFrame:
    return pd.concat([head, body], ignore_index=True) if len(head) else body.reset_index(drop=True)


def _delete_blank(df: pd.DataFrame, keep_header_rows: int) -> pd.DataFrame:
    """Xoá dòng mà MỌI ô đều trống (hoặc chỉ khoảng trắng). Dòng tiêu đề được giữ nguyên."""
    head, body = _split_header(df, keep_header_rows)
    if not len(body):
        return df
    blank = body.apply(lambda col: col.map(lambda v: _cell_text(v).strip() == "")).all(axis=1)
    return _join(head, body[~blank.to_numpy(dtype=bool)])


def _dedupe(df: pd.DataFrame, cols: str, keep: str, keep_header_rows: int) -> pd.DataFrame:
    """Xoá dòng trùng theo các cột (rỗng = cả dòng). Giữ dòng ĐẦU (mặc định) hoặc CUỐI."""
    head, body = _split_header(df, keep_header_rows)
    idxs = _col_indexes(cols, df)
    if not idxs or not len(body):
        return df
    key = body.iloc[:, idxs].apply(lambda col: col.map(lambda v: _cell_text(v).strip()))
    dup = key.duplicated(keep="last" if keep == "last" else "first").to_numpy(dtype=bool)
    return _join(head, body[~dup])


def _sort(df: pd.DataFrame, column: str, order: str, kind: str, keep_header_rows: int) -> pd.DataFrame:
    """Sắp xếp theo 1 cột; dòng tiêu đề đứng yên trên cùng, ô trống luôn xuống cuối.

    kind: 'auto' (cột toàn số thì sắp theo số, không thì theo chữ) | 'number' | 'text'.
    """
    idx = _single_col(column, df)
    head, body = _split_header(df, keep_header_rows)
    if len(body) < 2:
        return df
    raw = body.iloc[:, idx]
    blank = raw.map(lambda v: _cell_text(v).strip() == "").to_numpy(dtype=bool)
    nums = raw.map(_to_number)
    as_number = kind == "number" or (kind != "text" and bool(nums[~blank].notna().all()))
    key = nums if as_number else raw.map(lambda v: _cell_text(v).strip().lower())
    frame = pd.DataFrame({"b": blank, "k": key.to_numpy()})
    order_idx = frame.sort_values(["b", "k"], ascending=[True, order != "desc"],
                                  kind="stable", na_position="last").index
    return _join(head, body.iloc[order_idx])


def _clean(df: pd.DataFrame, step: dict, keep_header_rows: int) -> pd.DataFrame:
    """Dọn ô CHỮ: cắt khoảng trắng thừa, đổi hoa/thường, tìm-và-thay. Ô số giữ nguyên."""
    idxs = _col_indexes(step.get("cols", ""), df)
    trim = bool(step.get("trim", True))
    case = step.get("case", "")
    find, repl = str(step.get("find", "")), str(step.get("replace", ""))
    head, body = _split_header(df, keep_header_rows)
    if not idxs or not len(body):
        return df
    body = body.copy()

    def fix(v):
        if not isinstance(v, str):
            return v
        if trim:
            v = re.sub(r"[ \t\xa0]+", " ", v).strip()     # gộp khoảng trắng + bỏ 2 đầu (cả khoảng trắng cứng)
        if find:
            v = v.replace(find, repl)
        if case == "upper":
            v = v.upper()
        elif case == "lower":
            v = v.lower()
        elif case == "title":
            v = v.title()
        return v

    for i in idxs:
        body[body.columns[i]] = body.iloc[:, i].map(fix)
    return _join(head, body)


_COL_REF = re.compile(r"\{([A-Za-z]{1,3})\}")


def _add_col(df: pd.DataFrame, step: dict, keep_header_rows: int) -> pd.DataFrame:
    """Thêm 1 cột mới: giá trị cố định hoặc ghép từ các cột khác, VD '{A}-{B}'.

    Đúng 1 tham chiếu '{A}' và không có chữ khác = chép nguyên ô (số vẫn là số).
    `at` = cột chèn TRƯỚC nó (rỗng = thêm cuối); `header` = tiêu đề ở dòng tiêu đề cuối.
    """
    value = str(step.get("value", ""))
    for c in _COL_REF.findall(value):
        if col_to_index(c) >= df.shape[1]:
            raise ExcelEditError("col_out_of_range", col=c.upper(), max=df.shape[1])
    at = str(step.get("at", "")).strip()
    pos = min(_single_col(at, df), df.shape[1]) if at else df.shape[1]
    n_head = max(0, min(int(keep_header_rows or 0), len(df)))

    whole = _COL_REF.fullmatch(value.strip())
    if whole:
        new = df.iloc[:, col_to_index(whole.group(1))].astype(object).reset_index(drop=True)
    else:
        def fmt(row):
            return _COL_REF.sub(lambda m: _cell_text(row.iloc[col_to_index(m.group(1))]), value)
        new = pd.Series([fmt(df.iloc[i]) for i in range(len(df))], dtype=object)
    new = new.astype(object)
    if n_head:
        new.iloc[:n_head] = ""
        new.iloc[n_head - 1] = str(step.get("header", ""))
    out = df.copy()
    out.insert(pos, "__new__", new.to_numpy())
    out.columns = range(out.shape[1])
    return out


def apply_step(df: pd.DataFrame, step: dict, keep_header_rows: int) -> pd.DataFrame:
    op = step.get("op")
    if op == "delete_rows":
        return _delete_rows(df, step.get("rows", ""))
    if op == "delete_cols":
        return _delete_cols(df, step.get("cols", ""))
    if op == "delete_blank":
        return _delete_blank(df, keep_header_rows)
    if op == "dedupe":
        return _dedupe(df, step.get("cols", ""), "last" if step.get("keep") == "last" else "first", keep_header_rows)
    if op == "sort":
        return _sort(df, step.get("column", ""), "desc" if step.get("order") == "desc" else "asc",
                     step.get("kind", "auto"), keep_header_rows)
    if op == "clean":
        return _clean(df, step, keep_header_rows)
    if op == "add_col":
        return _add_col(df, step, keep_header_rows)
    if op == "filter":
        mode = "remove" if step.get("mode") == "remove" else "keep"
        match = step.get("match") if step.get("match") in MATCHES else "contains"   # mặc định = như cũ
        return _filter_rows(df, step.get("column", ""), mode, str(step.get("text", "")),
                            bool(step.get("caseSensitive")), keep_header_rows, match)
    raise ExcelEditError("unknown_op", op=op)


def _header_rows_left(n_rows: int, spec: str, header_rows: int) -> int:
    """Số dòng tiêu đề còn lại sau khi bước 'Xóa dòng' xoá `spec` trên bảng n_rows dòng."""
    gone = np.zeros(min(header_rows, n_rows), dtype=bool)
    for a, b in parse_row_spec(spec):
        gone[a - 1:min(b, len(gone))] = True
    return int((~gone).sum())


def apply_steps(df: pd.DataFrame, steps: list, keep_header_rows: int, on_step=None) -> pd.DataFrame:
    # "Số dòng tiêu đề giữ lại" là các dòng tiêu đề CỦA FILE GỐC: bước 'Xóa dòng' xoá bớt
    # dòng nào trong số đó thì số dòng được bảo vệ ở các bước LỌC sau giảm theo. Trước đây
    # con số cố định cho mọi bước: đặt 4, bước 3 xoá dòng 1-3 → tới bước lọc chỉ còn 1 dòng
    # tiêu đề mà dòng 2-4 (dữ liệu thật, VD NVBH0005) vẫn được giữ, lọt khỏi bộ lọc
    # (gặp thật 12/2026).
    header = max(0, int(keep_header_rows or 0))
    for i, step in enumerate(steps):
        if step.get("op") == "delete_rows":
            header = _header_rows_left(len(df), step.get("rows", ""), header)
        df = apply_step(df, step, header)
        if on_step:
            on_step(i, step, df)
    return df


def resolve_steps(steps: list, ctx: dict) -> list:
    """Thay {{biến}} trong các ô của từng bước, đúng 1 lượt re.sub.

    KHÔNG dùng `interpolate()` của executor cho danh sách bước: nó có nhánh "gõ tên
    trần" (giá trị trùng tên biến thì bị thay bằng giá trị biến) nên cột "A" hay chữ
    "CV" sẽ bị đổi nếu workflow tình cờ có biến tên `A`/`CV`.
    """
    def sub(text):
        return re.sub(r"\{\{(\w+)\}\}", lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0), text)

    out = []
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        out.append({k: (sub(v) if isinstance(v, str) else v) for k, v in step.items()})
    return out


def normalize_output_name(name: str) -> str:
    """Đảm bảo đuôi .xlsx (df.to_excel ghi .csv/.xls sẽ lỗi hoặc ra file sai định dạng)."""
    p = Path(name)
    if p.suffix.lower() == ".xlsx":
        return name
    if p.suffix.lower() in (".xls", ".csv", ".xlsm"):
        return p.stem + ".xlsx"
    return name + ".xlsx"


def read_grid(path: Path, sheet_name: str = "") -> pd.DataFrame:
    """Đọc file thành lưới thô, giữ nguyên kiểu từng ô (số vẫn là số)."""
    if path.suffix.lower() == ".csv":
        df = pd.read_csv(path, header=None, dtype=str, keep_default_na=False)
    else:
        df = pd.read_excel(path, sheet_name=sheet_name or 0, header=None, dtype=object)
    df.columns = range(df.shape[1])
    return df


def write_grid(df: pd.DataFrame, out_path: Path, sheet_name: str = "") -> None:
    df.to_excel(out_path, index=False, header=False, sheet_name=sheet_name or "Sheet1")
