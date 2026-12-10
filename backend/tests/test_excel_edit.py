"""Khối Xử lý Excel — bước lọc theo cột (services/excel_edit.py)."""
import pandas as pd
import pytest

from services.excel_edit import ExcelEditError, apply_step


def _grid():
    return pd.DataFrame([["Mã NPP", "Doanh số"],
                         ["NVNPP015", 1], ["NVNPP017", 2], ["NVNPP099", 3], ["nvnpp023-B", 4]])


def _keep(df, text, mode="keep", case=False):
    out = apply_step(df, {"op": "filter", "column": "A", "mode": mode, "text": text, "caseSensitive": case},
                     keep_header_rows=1)
    return out.iloc[:, 0].tolist()


def test_single_value_unchanged():
    assert _keep(_grid(), "NVNPP015") == ["Mã NPP", "NVNPP015"]


def test_many_values_comma_separated_keep_any():
    """Ảnh người dùng 12/2026: 'NVNPP023,NVNPP015,...' — trước đây so cả chuỗi nên không giữ dòng nào."""
    assert _keep(_grid(), "NVNPP023,NVNPP015,NVNPP017") == ["Mã NPP", "NVNPP015", "NVNPP017", "nvnpp023-B"]


def test_spaces_and_empty_items_ignored():
    assert _keep(_grid(), " NVNPP015 , ,NVNPP017,") == ["Mã NPP", "NVNPP015", "NVNPP017"]


def test_many_values_remove_any():
    assert _keep(_grid(), "NVNPP015,NVNPP017", mode="remove") == ["Mã NPP", "NVNPP099", "nvnpp023-B"]


def test_case_sensitive_applies_to_each_value():
    assert _keep(_grid(), "NVNPP023,NVNPP099", case=True) == ["Mã NPP", "NVNPP099"]


def test_only_commas_is_empty_filter():
    with pytest.raises(ExcelEditError) as e:
        _keep(_grid(), " , ,")
    assert e.value.code == "empty_filter_text"


def test_header_rows_shrink_when_earlier_step_deletes_them():
    """Gặp thật 12/2026: giữ 4 dòng tiêu đề, bước 'Xóa dòng 1-3' rồi lọc giữ NVNPP… →
    3 dòng dữ liệu NVBH0005 (dòng 2-4 sau khi xoá) lọt qua vì vẫn được coi là tiêu đề."""
    from services.excel_edit import apply_steps
    df = pd.DataFrame([["Tiêu đề 1"], ["Tiêu đề 2"], ["Tiêu đề 3"], ["Mã"],
                       ["NVBH0005"], ["NVNPP015"], ["NVBH0005"], ["NVNPP017"]])
    steps = [{"op": "delete_rows", "rows": "1-3"},
             {"op": "filter", "column": "A", "mode": "keep", "text": "NVNPP015,NVNPP017"}]
    assert apply_steps(df, steps, keep_header_rows=4)[0].tolist() == ["Mã", "NVNPP015", "NVNPP017"]


def test_header_rows_unchanged_when_deletion_is_below_header():
    from services.excel_edit import apply_steps
    df = pd.DataFrame([["Mã"], ["X"], ["NVNPP015"], ["Y"]])
    steps = [{"op": "delete_rows", "rows": "2"},
             {"op": "filter", "column": "A", "mode": "keep", "text": "NVNPP"}]
    assert apply_steps(df, steps, keep_header_rows=1)[0].tolist() == ["Mã", "NVNPP015"]


def test_exact_match_does_not_hit_numbers_that_merely_contain_the_digit():
    """Gặp thật 12/2026: 'Xóa dòng có chứa 0' ở cột số lượng xoá oan 960, 60, 720…
    (898/3965 dòng). 'Bằng chính xác' chỉ xoá ô đúng bằng 0 (kể cả ô số 0.0)."""
    df = pd.DataFrame([["SL"], [0], [960.0], [60], ["0"], [" 0 "], [0.0], [10]])
    step = {"op": "filter", "column": "A", "mode": "remove", "text": "0", "match": "exact"}
    assert apply_step(df, step, keep_header_rows=1)[0].tolist() == ["SL", 960.0, 60, 10]
    step["match"] = "contains"                         # như cũ: xoá mọi ô có chữ số 0
    assert apply_step(df, step, keep_header_rows=1)[0].tolist() == ["SL"]


def test_exact_match_keep_many_values_and_case():
    df = pd.DataFrame([["Mã"], ["NVNPP015"], ["NVNPP015-A"], ["nvnpp017"]])
    step = {"op": "filter", "column": "A", "mode": "keep", "text": "NVNPP015,NVNPP017", "match": "exact"}
    assert apply_step(df, step, keep_header_rows=1)[0].tolist() == ["Mã", "NVNPP015", "nvnpp017"]
    step["caseSensitive"] = True
    assert apply_step(df, step, keep_header_rows=1)[0].tolist() == ["Mã", "NVNPP015"]


def test_missing_match_defaults_to_contains():
    df = pd.DataFrame([["Mã"], ["NVNPP015-A"]])
    assert apply_step(df, {"op": "filter", "column": "A", "mode": "keep", "text": "NVNPP015"}, 1)[0].tolist() \
        == ["Mã", "NVNPP015-A"]
