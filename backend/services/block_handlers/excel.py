"""Khối Excel: Ghép file (merge), Pivot, Xử lý Excel (excel_edit), Tách Excel (split_excel).

Merge/Pivot chạy script cố định trong ``services/block_scripts/`` (xem sql.py).
"""
from services import executor_blocks as eb
from services.excel_edit import (
    MATCHES, ExcelEditError, apply_steps as excel_edit_apply_steps, normalize_output_name,
    read_grid, resolve_steps as excel_edit_resolve_steps, write_grid,
)

from services.excel_split import SplitExcelError, split_excel

from .common import ensure_block_packages, finish_script, run_script, script_code


def handle_merge_excel(ctx, step):
    bdata, bid, label = step.bdata, step.bid, step.label
    header_rows = int(bdata.get("headerRows", 3))
    excel_filename = eb.safe_filename(bdata.get("excelFileName", ""), "merged_excel.xlsx") or "merged_excel.xlsx"
    merge_mode = bdata.get("mergeMode") or ("all_input" if bdata.get("mergeAllInput", True) else "custom")
    merge_all = merge_mode in ("all_input", "all_output")
    selected_files = bdata.get("selectedFiles", [])

    if not merge_all and not selected_files:
        ctx.log(bid, "error", "merge_excel_no_files")
        return ctx.fail(step, "No files selected")

    ensure_block_packages(ctx, step)
    ctx.log(bid, "info", "merge_excel_running", label=label)

    code = script_code("merge_excel", {
        "header_rows": header_rows, "merge_mode": merge_mode,
        "selected_files": selected_files, "excel_filename": excel_filename,
    })
    return finish_script(ctx, step, run_script(ctx, step, code))


def handle_pivot_excel(ctx, step):
    bdata, bid, label = step.bdata, step.bid, step.label
    excel_filename = eb.safe_filename(bdata.get("excelFileName", ""), "pivot.xlsx") or "pivot.xlsx"
    selected_files = bdata.get("pivotInputFiles", [])
    pivot_index = bdata.get("pivotIndex", "")
    pivot_columns = bdata.get("pivotColumns", "")
    pivot_values = bdata.get("pivotValues", "")
    pivot_agg = bdata.get("pivotAgg", "sum")
    pivot_fillna = bdata.get("pivotFillNa", True)
    pivot_grand_total = bdata.get("pivotGrandTotal", True)
    pivot_header_row = int(bdata.get("pivotHeaderRow", 1))
    pivot_enable_sort = bdata.get("pivotEnableSort", False)
    pivot_sort_column = bdata.get("pivotSortColumn", "").strip()
    pivot_sort_order = bdata.get("pivotSortOrder", "asc")
    pivot_sort_custom = bdata.get("pivotSortCustom", [])

    if not selected_files:
        ctx.log(bid, "error", "pivot_excel_no_files")
        return ctx.fail(step, "No files selected")

    ensure_block_packages(ctx, step)
    ctx.log(bid, "info", "pivot_excel_running", label=label)

    code = script_code("pivot_excel", {
        "selected_files": selected_files, "excel_filename": excel_filename,
        "index": pivot_index, "columns": pivot_columns, "values": pivot_values,
        "agg": pivot_agg, "fillna": bool(pivot_fillna), "grand_total": bool(pivot_grand_total),
        "header_row": pivot_header_row, "enable_sort": bool(pivot_enable_sort),
        "sort_column": pivot_sort_column, "sort_order": pivot_sort_order,
        "sort_custom": pivot_sort_custom,
    })
    return finish_script(ctx, step, run_script(ctx, step, code))


def handle_excel_edit(ctx, step):
    """Chạy INLINE trong backend (pandas) như excel_read, không sinh script con."""
    bdata, bid, label = step.bdata, step.bid, step.label
    language = ctx.language
    try:
        src_name = eb.safe_filename(bdata.get("excelEditSourceFile", ""), "")
        if not src_name:
            raise ExcelEditError("no_source")
        raw_steps = bdata.get("excelEditSteps") or []
        if not raw_steps:
            raise ExcelEditError("no_steps")

        src_path = ctx.input_dir / src_name
        if not src_path.exists():
            src_path = ctx.output_dir / src_name
        if not src_path.exists():
            raise ExcelEditError("file_not_found", file=src_name)

        steps = excel_edit_resolve_steps(raw_steps, step.merged_vars())
        _hdr = bdata.get("excelEditKeepHeaderRows")
        keep_header = 1 if _hdr in (None, "") else max(0, int(_hdr))

        ctx.output_dir.mkdir(parents=True, exist_ok=True)
        out_name = normalize_output_name(eb.safe_filename(bdata.get("excelFileName", ""), "edited.xlsx"))
        sheet = str(bdata.get("excelEditSheetName") or "").strip()

        ctx.log(bid, "info", "excel_edit_running", label=label, file=src_name)

        def _desc(s):
            tr = lambda key, **kw: eb.tr(language, key, **kw)   # noqa: E731
            op = s.get("op")
            if op == "delete_rows":
                return tr("excel_edit_desc_delete_rows", spec=s.get("rows", ""))
            if op == "delete_cols":
                return tr("excel_edit_desc_delete_cols", spec=s.get("cols", ""))
            if op == "delete_blank":
                return tr("excel_edit_desc_delete_blank")
            if op == "dedupe":
                cols = str(s.get("cols", "")).upper() or tr("excel_edit_desc_dedupe_all")
                keep = tr("excel_edit_desc_dedupe_last" if s.get("keep") == "last" else "excel_edit_desc_dedupe_first")
                return tr("excel_edit_desc_dedupe", cols=cols, keep=keep)
            if op == "sort":
                order = tr("excel_edit_desc_sort_desc" if s.get("order") == "desc" else "excel_edit_desc_sort_asc")
                return tr("excel_edit_desc_sort", col=str(s.get("column", "")).upper(), order=order)
            if op == "clean":
                parts = []
                if s.get("trim", True):
                    parts.append(tr("excel_edit_desc_clean_trim"))
                if s.get("case") in ("upper", "lower", "title"):
                    parts.append(tr(f"excel_edit_desc_clean_{s['case']}"))
                if s.get("find"):
                    parts.append(tr("excel_edit_desc_clean_replace", find=s["find"], repl=s.get("replace", "")))
                return tr("excel_edit_desc_clean", cols=str(s.get("cols", "")).upper() or tr("excel_edit_desc_clean_all"),
                          what=", ".join(parts))
            if op == "add_col":
                at = str(s.get("at", "")).strip().upper()
                where = tr("excel_edit_desc_add_col_before", col=at) if at else tr("excel_edit_desc_add_col_end")
                return tr("excel_edit_desc_add_col", header=s.get("header", ""), value=s.get("value", ""), at=where)
            match = s.get("match") if s.get("match") in MATCHES else "contains"
            cond = tr(f"excel_edit_cond_{match}", text=s.get("text", ""))
            key = "excel_edit_desc_filter_remove" if s.get("mode") == "remove" else "excel_edit_desc_filter_keep"
            return tr(key, col=str(s.get("column", "")).upper(), cond=cond)

        def _log_step(i, s, d):
            ctx.log(bid, "info", "excel_edit_step", i=i + 1, n=len(steps), desc=_desc(s),
                    rows=len(d), cols=d.shape[1])

        df = read_grid(src_path, sheet)
        df = excel_edit_apply_steps(df, steps, keep_header, _log_step)
        try:
            write_grid(df, ctx.output_dir / out_name, sheet)
        except PermissionError:
            raise ExcelEditError("file_locked", file=out_name)

        # Giống pivot/merge: output của khối thay hẳn current_input; workflow_env và
        # dòng log "Biến trả về" do vòng lặp chính lo.
        step.current_input = eb.rename_output_keys(step.btype, bdata, {"file_name": out_name})
        ctx.log(bid, "success", "excel_edit_success", src=src_name, out=out_name,
                rows=len(df), cols=df.shape[1])
    except Exception as e:
        err_text = (eb.tr(language, f"excel_edit_err_{e.code}", **e.params)
                    if isinstance(e, ExcelEditError) else str(e))
        ctx.log(bid, "error", "excel_edit_error", label=label, error=err_text)
        return ctx.fail(step, err_text)


def _int_or_none(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def handle_split_excel(ctx, step):
    """Tách 1 file Excel thành nhiều file — INLINE trong backend như excel_edit
    (openpyxl/pandas có sẵn trong backend, không cần cài gói vào venv project)."""
    bdata, bid, label = step.bdata, step.bid, step.label
    language = ctx.language
    try:
        # Tên file thuần: ô này đi qua nội suy {{var}}, "../" sẽ đọc file ngoài thư mục workflow.
        src_name = eb.safe_filename(bdata.get("splitSourceFile", ""), "")
        if not src_name:
            raise SplitExcelError("no_source")
        src_path = ctx.input_dir / src_name
        if not src_path.exists():
            src_path = ctx.output_dir / src_name
        if not src_path.exists():
            raise SplitExcelError("file_not_found", file=src_name)

        mode = bdata.get("splitMode") or "rows"
        amount = _int_or_none(bdata.get("splitFileCount") if mode == "files" else bdata.get("splitRowsPerFile"))
        _hdr = bdata.get("splitHeaderRows")
        header = 1 if _hdr in (None, "") else max(0, int(_int_or_none(_hdr) or 0))
        # Tên gốc của các file kết quả: mặc định = tên file nguồn (bỏ đuôi).
        base_raw = eb.safe_filename(str(bdata.get("splitBaseName") or ""), "") or src_name
        base = base_raw.rsplit(".", 1)[0] if base_raw.lower().endswith((".xlsx", ".xlsm", ".xls", ".csv")) else base_raw

        ctx.log(bid, "info", "split_excel_running", label=label, file=src_name)
        res = split_excel(src_path, ctx.output_dir, base, mode, amount=amount,
                          column=bdata.get("splitColumn"), sheet=str(bdata.get("splitSheetName") or "").strip(),
                          header_rows=header)
        if res["removed"]:
            ctx.log(bid, "info", "split_excel_removed_old", count=len(res["removed"]))
        files = res["files"]
        ctx.log(bid, "success", "split_excel_success", src=src_name, count=len(files), rows=res["rows"],
                first=files[0], last=files[-1])
        # 1 giá trị = 1 tên biến: danh sách tên file (cách nhau dấu phẩy) và số file.
        step.current_input = eb.rename_output_keys(
            step.btype, bdata, {"split_files": ",".join(files), "split_count": len(files)})
    except Exception as e:
        err_text = (eb.tr(language, f"split_excel_err_{e.code}", **e.params)
                    if isinstance(e, SplitExcelError) else str(e))
        ctx.log(bid, "error", "split_excel_error", label=label, error=err_text)
        return ctx.fail(step, err_text)


HANDLERS = {
    "merge_excel": handle_merge_excel,
    "split_excel": handle_split_excel,
    "pivot_excel": handle_pivot_excel,
    "excel_edit": handle_excel_edit,
}
