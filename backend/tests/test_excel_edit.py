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
