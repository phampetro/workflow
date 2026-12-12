"""Khối Xử lý Excel — các bước mới: lọc nâng cao, xoá dòng trống/trùng, sắp xếp, dọn ô, thêm cột."""
import numpy as np
import pandas as pd
import pytest

from conftest import graph
from services.excel_edit import ExcelEditError, apply_step, apply_steps


def col(df, i=0):
    return [None if (isinstance(v, float) and np.isnan(v)) else v for v in df.iloc[:, i].tolist()]


def flt(df, match, text="", mode="keep", column="A", case=False):
    return apply_step(df, {"op": "filter", "column": column, "mode": mode, "match": match, "text": text,
                           "caseSensitive": case}, keep_header_rows=1)


# ── lọc nâng cao ─────────────────────────────────────────────────────
def test_starts_and_ends_with():
    df = pd.DataFrame([["Mã"], ["NVNPP015"], ["  NVNPP017"], ["XNVNPP"], ["nvnpp023"]])
    assert col(flt(df, "starts", "NVNPP")) == ["Mã", "NVNPP015", "  NVNPP017", "nvnpp023"]
    assert col(flt(df, "ends", "NPP")) == ["Mã", "XNVNPP"]
    assert col(flt(df, "starts", "NVNPP", case=True)) == ["Mã", "NVNPP015", "  NVNPP017"]


def test_empty_and_not_empty_need_no_text():
    df = pd.DataFrame([["Mã"], ["a"], [None], ["  "], [0]])
    assert col(flt(df, "empty")) == ["Mã", None, "  "]
    assert col(flt(df, "not_empty")) == ["Mã", "a", 0]
    assert col(flt(df, "empty", mode="remove")) == ["Mã", "a", 0]


def test_numeric_comparisons_ignore_non_numbers():
    df = pd.DataFrame([["SL"], [5], [100], ["abc"], [100.5], ["1 000"], [None]])
    assert col(flt(df, "gt", "100")) == ["SL", 100.5, "1 000"]
    assert col(flt(df, "lt", "100")) == ["SL", 5]
    assert col(flt(df, "between", "5,100")) == ["SL", 5, 100]
    assert col(flt(df, "between", "100, 5")) == ["SL", 5, 100]          # thứ tự 2 đầu không quan trọng
    # xoá số lớn hơn 100 thì ô chữ/ô trống vẫn còn (chúng không phải số lớn hơn 100)
    assert col(flt(df, "gt", "100", mode="remove")) == ["SL", 5, 100, "abc", None]


def test_numeric_filter_errors():
    df = pd.DataFrame([["SL"], [1]])
    with pytest.raises(ExcelEditError) as e:
        flt(df, "gt", "abc")
    assert e.value.code == "bad_number"
    with pytest.raises(ExcelEditError) as e:
        flt(df, "between", "5")
    assert e.value.code == "bad_between"


def test_regex_and_bad_regex():
    df = pd.DataFrame([["Mã"], ["NV001"], ["KH002"], ["nv9"]])
    assert col(flt(df, "regex", r"^NV\d+$")) == ["Mã", "NV001", "nv9"]
    assert col(flt(df, "regex", r"^NV\d+$", case=True)) == ["Mã", "NV001"]
    with pytest.raises(ExcelEditError) as e:
        flt(df, "regex", "([")
    assert e.value.code == "bad_regex"


def test_text_still_required_except_empty_kinds():
    with pytest.raises(ExcelEditError) as e:
        flt(pd.DataFrame([["Mã"], ["a"]]), "contains", "")
    assert e.value.code == "empty_filter_text"


# ── xoá dòng trống / trùng ───────────────────────────────────────────
def test_delete_blank_rows_keeps_header_and_partial_rows():
    df = pd.DataFrame([["Mã", "SL"], [None, None], ["a", None], ["  ", ""], [None, 0]])
    out = apply_step(df, {"op": "delete_blank"}, keep_header_rows=1)
    assert col(out) == ["Mã", "a", None] and col(out, 1) == ["SL", None, 0]


def test_dedupe_whole_row_and_by_column_keep_first_or_last():
    df = pd.DataFrame([["Mã", "SL"], ["a", 1], ["b", 2], ["a", 1], ["a", 3], [" b ", 9]])
    whole = apply_step(df, {"op": "dedupe", "cols": ""}, 1)
    assert len(whole) == 5                                             # chỉ 1 dòng (a,1) trùng hẳn
    first = apply_step(df, {"op": "dedupe", "cols": "A", "keep": "first"}, 1)
    assert col(first, 1) == ["SL", 1, 2]                               # ' b ' trùng 'b' sau khi bỏ khoảng trắng
    last = apply_step(df, {"op": "dedupe", "cols": "A", "keep": "last"}, 1)
    assert col(last, 1) == ["SL", 3, 9]


def test_dedupe_never_touches_header_rows():
    df = pd.DataFrame([["Mã"], ["Mã"], ["x"]])
    assert col(apply_step(df, {"op": "dedupe", "cols": "A"}, keep_header_rows=2)) == ["Mã", "Mã", "x"]


# ── sắp xếp ──────────────────────────────────────────────────────────
def test_sort_numbers_ascending_desc_and_blanks_last():
    df = pd.DataFrame([["SL"], [10], [2], [None], [33]])
    asc = apply_step(df, {"op": "sort", "column": "A", "order": "asc"}, 1)
    assert col(asc) == ["SL", 2, 10, 33, None]                         # số sắp theo giá trị, không theo chữ ('10' < '2')
    desc = apply_step(df, {"op": "sort", "column": "A", "order": "desc"}, 1)
    assert col(desc) == ["SL", 33, 10, 2, None]


def test_sort_text_case_insensitive_and_keeps_rows_together():
    df = pd.DataFrame([["Tên", "SL"], ["b", 1], ["A", 2], ["c", 3]])
    out = apply_step(df, {"op": "sort", "column": "A", "kind": "text"}, 1)
    assert col(out) == ["Tên", "A", "b", "c"] and col(out, 1) == ["SL", 2, 1, 3]


def test_sort_mixed_column_falls_back_to_text_and_stable():
    df = pd.DataFrame([["H", "k"], ["10", 1], ["9", 2], ["x", 3], ["x", 4]])
    out = apply_step(df, {"op": "sort", "column": "A"}, 1)
    assert col(out, 1) == ["k", 1, 2, 3, 4]                            # 'x' trùng nhau giữ nguyên thứ tự gốc


# ── dọn ô ────────────────────────────────────────────────────────────
def test_clean_trim_case_replace_only_text_cells_and_not_header():
    df = pd.DataFrame([["  Tên  ", "Mã"], ["  an   binh\xa0", 5], [" CÔNG ty ", 960.0], [None, " x "]])
    out = apply_step(df, {"op": "clean", "cols": "A", "trim": True, "case": "title"}, 1)
    assert col(out) == ["  Tên  ", "An Binh", "Công Ty", None]
    assert col(out, 1) == ["Mã", 5, 960.0, " x "]                      # cột B không đụng tới
    both = apply_step(df, {"op": "clean", "trim": True, "find": "x", "replace": "y"}, 1)
    assert col(both, 1) == ["Mã", 5, 960.0, "y"] and col(both)[0] == "  Tên  "


def test_clean_find_replace_without_trim():
    df = pd.DataFrame([["H"], [" a-b "], ["c-d"]])
    out = apply_step(df, {"op": "clean", "cols": "A", "trim": False, "find": "-", "replace": "/", "case": "upper"}, 1)
    assert col(out) == ["H", " A/B ", "C/D"]


# ── thêm cột ─────────────────────────────────────────────────────────
def test_add_col_constant_with_header_at_end():
    df = pd.DataFrame([["Mã"], ["a"], ["b"]])
    out = apply_step(df, {"op": "add_col", "value": "MT", "header": "Kênh"}, 1)
    assert out.shape == (3, 2) and col(out, 1) == ["Kênh", "MT", "MT"]


def test_add_col_concat_columns_and_insert_before():
    df = pd.DataFrame([["Mã", "Tên", "SL"], ["a", "x", 1.0], ["b", None, 2]])
    out = apply_step(df, {"op": "add_col", "value": "{A}-{B}-{C}", "at": "B", "header": "Khoá"}, 1)
    assert col(out, 0) == ["Mã", "a", "b"] and col(out, 1) == ["Khoá", "a-x-1", "b--2"]
    assert col(out, 2) == ["Tên", "x", None]                           # các cột cũ dịch sang phải


def test_add_col_single_reference_copies_numbers_as_is():
    df = pd.DataFrame([["Mã", "SL"], ["a", 960.5], ["b", 7]])
    out = apply_step(df, {"op": "add_col", "value": "{B}", "header": "SL2"}, 1)
    assert col(out, 2) == ["SL2", 960.5, 7]


def test_add_col_bad_reference_and_multi_header_rows():
    df = pd.DataFrame([["T"], ["Mã"], ["a"]])
    with pytest.raises(ExcelEditError) as e:
        apply_step(df, {"op": "add_col", "value": "{Z}"}, 1)
    assert e.value.code == "col_out_of_range"
    out = apply_step(df, {"op": "add_col", "value": "k", "header": "H"}, 2)
    assert col(out, 1) == ["", "H", "k"]                               # tiêu đề nằm ở dòng tiêu đề CUỐI


# ── ghép nhiều bước ──────────────────────────────────────────────────
def test_pipeline_clean_dedupe_sort_with_header_tracking():
    df = pd.DataFrame([["Báo cáo", None], ["Mã", "SL"], [" b ", 2], ["a", 1], ["B", 2], [None, None]])
    steps = [{"op": "delete_rows", "rows": "1"},
             {"op": "delete_blank"},
             {"op": "clean", "cols": "A", "trim": True, "case": "upper"},
             {"op": "dedupe", "cols": "A"},
             {"op": "sort", "column": "A"}]
    out = apply_steps(df, steps, keep_header_rows=2)
    assert col(out) == ["Mã", "A", "B"] and col(out, 1) == ["SL", 1, 2]


def test_block_runs_all_new_ops_and_logs_readable_descriptions(engine):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in (["Mã", "SL"], [" b ", 2], ["a", 1], ["B", 2], [None, None], ["c", 500]):
        ws.append(r)
    wb.save(engine.input_dir / "in.xlsx")
    steps = [
        {"op": "delete_blank"},
        {"op": "clean", "cols": "A", "trim": True, "case": "upper", "find": "", "replace": ""},
        {"op": "dedupe", "cols": "A", "keep": "first"},
        {"op": "filter", "column": "B", "mode": "remove", "match": "gt", "text": "100"},
        {"op": "sort", "column": "A", "order": "desc", "kind": "auto"},
        {"op": "add_col", "value": "{A}-{B}", "header": "Khoá", "at": ""},
    ]
    engine.python_behaviors["py"] = lambda inp, env: (True, None, None)
    status, err = engine.run(graph(
        [("s", "start", {}),
         ("ex", "excel_edit", {"excelEditSourceFile": "in.xlsx", "excelFileName": "out.xlsx", "excelEditSteps": steps}),
         ("py", "python", {"code": "x"})],
        [("s", "ex"), ("ex", "py")],
    ))
    assert status == "success", err
    rows = [list(r) for r in openpyxl.load_workbook(engine.wf_dir / "output" / "out.xlsx").active.iter_rows(values_only=True)]
    assert rows == [["Mã", "SL", "Khoá"], ["B", 2, "B-2"], ["A", 1, "A-1"]]
    text = "\n".join(str(m) for m in engine.logs)
    for frag in ("Xóa dòng trống", "Xóa dòng trùng theo A, giữ dòng đầu", "lớn hơn 100", "Sắp xếp theo cột A (giảm dần)",
                 "Thêm cột 'Khoá'", "cắt khoảng trắng, CHỮ HOA"):
        assert frag in text, frag
