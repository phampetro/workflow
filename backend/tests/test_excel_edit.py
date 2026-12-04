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
