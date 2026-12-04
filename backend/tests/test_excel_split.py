"""Khối "Tách Excel" (services/excel_split.py + handler split_excel)."""
import json
from datetime import datetime

import openpyxl
import pandas as pd
import pytest
from openpyxl.styles import Font, PatternFill

from conftest import graph
from services.excel_split import SplitExcelError, part_names, plan_chunks, split_excel


def _make_xlsx(path, n_data=10, header_rows=1):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "DSDH"
    if header_rows == 2:
        ws.append(["BÁO CÁO ĐƠN HÀNG"])
        ws.merge_cells("A1:C1")
    ws.append(["Mã NPP", "Ngày", "Số lượng"])
    for c in ws[header_rows]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="FFFF00")
    ws.column_dimensions["A"].width = 25
    npp = ["NVNPP015", "NVNPP017", "NVNPP015", "NVBH0005", "NVNPP017"]
    for i in range(n_data):
        ws.append([npp[i % len(npp)], datetime(2026, 12, 1 + i % 28), i + 1])
        ws.cell(row=ws.max_row, column=2).number_format = "DD/MM/YYYY"
    wb.save(path)


def _rows(path):
    return [list(r) for r in openpyxl.load_workbook(path).active.iter_rows(values_only=True)]


def test_plan_chunks_even_split_and_remainder():
    assert plan_chunks(10, "files", 3) == [(0, 4), (4, 7), (7, 10)]
    assert plan_chunks(10, "rows", 4) == [(0, 4), (4, 8), (8, 10)]
    assert plan_chunks(2, "files", 5) == [(0, 1), (1, 2)]          # không tạo file rỗng
    with pytest.raises(SplitExcelError):
        plan_chunks(10, "files", 0)


def test_part_names_zero_padded_from_ten_and_safe_column_values():
    assert part_names("a", ["1", "2"], numbered=True) == ["a_1.xlsx", "a_2.xlsx"]
    assert part_names("a", [str(i) for i in range(10)], numbered=True)[0] == "a_01.xlsx"
    assert part_names("a", ["x/y", "x_y", ""], numbered=False) == ["a_x_y.xlsx", "a_x_y_2.xlsx", "a_trong.xlsx"]


def test_split_by_file_count_repeats_header_and_keeps_formatting(tmp_path):
    src = tmp_path / "andiem.xlsx"
    _make_xlsx(src, n_data=10)
    out = tmp_path / "output"
    res = split_excel(src, out, "andiem", "files", amount=3)
    assert res["files"] == ["andiem_1.xlsx", "andiem_2.xlsx", "andiem_3.xlsx"] and res["rows"] == 10
    sizes = [len(_rows(out / f)) - 1 for f in res["files"]]
    assert sizes == [4, 3, 3]
    ws = openpyxl.load_workbook(out / "andiem_2.xlsx").active
    assert ws.title == "DSDH" and [c.value for c in ws[1]] == ["Mã NPP", "Ngày", "Số lượng"]
    assert ws["A1"].font.bold and ws["A1"].fill.fgColor.rgb.endswith("FFFF00")
    assert ws.column_dimensions["A"].width == 25
    assert ws["B2"].number_format == "DD/MM/YYYY"                 # ngày giữ đúng định dạng


def test_split_by_rows_per_file(tmp_path):
    src = tmp_path / "a.xlsx"
    _make_xlsx(src, n_data=10)
    res = split_excel(src, tmp_path / "o", "a", "rows", amount=4)
    assert [len(_rows(tmp_path / "o" / f)) - 1 for f in res["files"]] == [4, 4, 2]


def test_split_by_column_value_with_multi_row_header(tmp_path):
    src = tmp_path / "a.xlsx"
    _make_xlsx(src, n_data=10, header_rows=2)
    res = split_excel(src, tmp_path / "o", "a", "column", column="A", header_rows=2)
    assert res["files"] == ["a_NVNPP015.xlsx", "a_NVNPP017.xlsx", "a_NVBH0005.xlsx"]
    rows = _rows(tmp_path / "o" / "a_NVBH0005.xlsx")
    assert rows[0][0] == "BÁO CÁO ĐƠN HÀNG" and rows[1][0] == "Mã NPP"
    assert {r[0] for r in rows[2:]} == {"NVBH0005"} and len(rows) == 2 + 2
    assert "A1:C1" in [str(r) for r in openpyxl.load_workbook(tmp_path / "o" / "a_NVBH0005.xlsx").active.merged_cells.ranges]


def test_previous_parts_removed_but_other_files_untouched(tmp_path):
    src = tmp_path / "andiem.xlsx"
    _make_xlsx(src, n_data=10)
    out = tmp_path / "output"
    split_excel(src, out, "andiem", "files", amount=5)
    (out / "andiem_edited.xlsx").write_text("file của khối khác", encoding="utf-8")
    res = split_excel(src, out, "andiem", "files", amount=3)
    assert sorted(res["removed"]) == [f"andiem_{i}.xlsx" for i in range(1, 6)]
    left = sorted(p.name for p in out.glob("*.xlsx"))
    assert left == ["andiem_1.xlsx", "andiem_2.xlsx", "andiem_3.xlsx", "andiem_edited.xlsx"]


def test_csv_source_and_errors(tmp_path):
    src = tmp_path / "a.csv"
    pd.DataFrame({"Ma": ["x", "y", "z"], "SL": [1, 2, 3]}).to_csv(src, index=False)
    res = split_excel(src, tmp_path / "o", "a", "rows", amount=2)
    assert len(res["files"]) == 2 and _rows(tmp_path / "o" / "a_1.xlsx")[0] == ["Ma", "SL"]
    with pytest.raises(SplitExcelError) as e:
        split_excel(src, tmp_path / "o", "a", "column", column="Z")
    assert e.value.code == "col_out_of_range"
    x = tmp_path / "x.xlsx"
    _make_xlsx(x, n_data=1)
    with pytest.raises(SplitExcelError) as e:
        split_excel(x, tmp_path / "o", "x", "rows", amount=1, sheet="KhongCo")
    assert e.value.code == "sheet_not_found"


def test_block_runs_in_workflow_and_returns_named_vars(engine):
    _make_xlsx(engine.input_dir / "andiem.xlsx", n_data=6)
    engine.python_behaviors["py"] = lambda inp, env: (True, None, None)
    status, _ = engine.run(graph(
        [("s", "start", {}),
         ("sp", "split_excel", {"splitSourceFile": "andiem.xlsx", "splitMode": "files", "splitFileCount": 2,
                                "splitFilesVarName": "ds_file", "splitCountVarName": "so_file"}),
         ("py", "python", {"code": "x"})],
        [("s", "sp"), ("sp", "py")],
    ))
    assert status == "success"
    inp = engine.called("py")[0][1]
    assert inp == {"ds_file": "andiem_1.xlsx,andiem_2.xlsx", "so_file": 2}
    assert (engine.wf_dir / "output" / ".andiem.split.json").exists()
    assert json.loads((engine.wf_dir / "output" / ".andiem.split.json").read_text(encoding="utf-8")) == \
        ["andiem_1.xlsx", "andiem_2.xlsx"]


def test_block_rejects_path_traversal_source(engine):
    status, err = engine.run(graph(
        [("s", "start", {}), ("sp", "split_excel", {"splitSourceFile": "../../pyflow.db", "splitMode": "rows",
                                                     "splitRowsPerFile": 1})],
        [("s", "sp")],
    ))
    assert status == "error"
