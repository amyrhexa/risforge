from __future__ import annotations

import openpyxl

from risforge.excel_export import COLUMNS, export_records_to_xlsx, export_ris_to_xlsx


def _rows(path):
    ws = openpyxl.load_workbook(path).active
    return ws, list(ws.iter_rows(values_only=True))


def test_export_columns_ids_and_values(sample_ris_path, tmp_path) -> None:
    out = tmp_path / "articles.xlsx"
    assert export_ris_to_xlsx(sample_ris_path, out) == 5

    ws, rows = _rows(out)
    header = list(rows[0])
    assert header[:5] == ["Article ID", "Title", "First Author", "Year", "Journal"]
    assert [r[0] for r in rows[1:]] == [1, 2, 3, 4, 5]
    assert rows[1][2] == "Smith, John A."
    assert rows[1][3] == 2021
    assert rows[1][4] == "NeuroImage"
    assert ws.freeze_panes == "C2"
    assert ws.auto_filter.ref == "A1:N6"


def test_export_is_safe_for_awkward_text(tmp_path) -> None:
    out = tmp_path / "x.xlsx"
    export_records_to_xlsx(
        [
            {
                "title": "=1+1",
                "authors": ["A\x00B, C"],
                "abstract": "x" * 40000,
                "doi": "10.1/abc",
                "start_page": "1",
                "end_page": "9",
            }
        ],
        out,
    )
    ws, rows = _rows(out)
    assert rows[1][1] == "=1+1" and ws["B2"].data_type == "s"
    assert rows[1][2] == "AB, C"
    assert len(rows[1][len(COLUMNS) - 1]) < 32767
    assert ws["K2"].hyperlink.target == "https://doi.org/10.1/abc"
    assert not list(tmp_path.glob(".*.tmp"))


def test_export_empty_list_still_has_header(tmp_path) -> None:
    out = tmp_path / "e.xlsx"
    assert export_records_to_xlsx([], out) == 0
    _, rows = _rows(out)
    assert len(rows) == 1
