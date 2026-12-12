"""Export RIS records to a clean, colour-coded Excel (.xlsx) table."""

from __future__ import annotations

import contextlib
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from risforge.cleaning import RisRecord, parse_ris_records

logger = logging.getLogger(__name__)

SHEET_NAME = "Articles"
_EXCEL_CELL_LIMIT = 32_000  # Excel allows 32,767 characters per cell.
_YEAR = re.compile(r"\b(1[5-9]\d\d|20\d\d)\b")

_TYPE_NAMES = {
    "JOUR": "Journal article",
    "BOOK": "Book",
    "CHAP": "Book chapter",
    "CONF": "Conference paper",
    "CPAPER": "Conference paper",
    "THES": "Thesis",
    "RPRT": "Report",
    "ELEC": "Web page",
    "GEN": "Other",
}


@dataclass(frozen=True)
class Column:
    header: str
    width: float
    color: str  # header fill, by column group
    getter: Callable[[RisRecord, int], Any]
    align: str = "left"
    wrap: bool = False


# Colour groups: identity (navy), the essentials (teal), details (purple), text (amber).
_NAVY, _TEAL, _PURPLE, _AMBER = "1F3A5F", "0F766E", "6D28D9", "B45309"
_BAND = "F3F7FB"
_ID_TINT = "E1EAF5"
_BORDER = "D5DEE8"


def _first(record: RisRecord, *keys: str) -> str:
    for key in keys:
        value = record.get(key)
        if isinstance(value, list):
            value = next((v for v in value if v), "")
        if value:
            return str(value).strip()
    return ""


def _authors(record: RisRecord) -> list[str]:
    values = record.get("authors") or record.get("first_authors") or []
    return [str(a).strip() for a in values if str(a).strip()]


def _year(record: RisRecord) -> int | str:
    for key in ("year", "publication_year", "date"):
        match = _YEAR.search(str(record.get(key) or ""))
        if match:
            return int(match.group(1))
    return ""


def _pages(record: RisRecord) -> str:
    start, end = _first(record, "start_page"), _first(record, "end_page")
    return f"{start}-{end}" if start and end else start or end


def _link(record: RisRecord) -> str:
    urls = [str(u).strip() for u in record.get("urls") or [] if u]
    return next((u for u in urls if u.lower().startswith("http")), "")


COLUMNS: tuple[Column, ...] = (
    Column("Article ID", 11, _NAVY, lambda r, i: i, align="center"),
    Column(
        "Title", 58, _TEAL, lambda r, i: _first(r, "title", "primary_title"), wrap=True
    ),
    Column(
        "First Author",
        24,
        _TEAL,
        lambda r, i: (_authors(r) or [""])[0],
    ),
    Column("Year", 8, _TEAL, lambda r, i: _year(r), align="center"),
    Column(
        "Journal",
        34,
        _TEAL,
        lambda r, i: _first(
            r, "secondary_title", "journal_name", "alternate_title3", "alternate_title1"
        ),
        wrap=True,
    ),
    Column("All Authors", 40, _PURPLE, lambda r, i: "; ".join(_authors(r))),
    Column(
        "Type",
        16,
        _PURPLE,
        lambda r, i: _TYPE_NAMES.get(
            _first(r, "type_of_reference"), _first(r, "type_of_reference")
        ),
    ),
    Column("Volume", 9, _PURPLE, lambda r, i: _first(r, "volume"), align="center"),
    Column("Issue", 8, _PURPLE, lambda r, i: _first(r, "number"), align="center"),
    Column("Pages", 12, _PURPLE, lambda r, i: _pages(r), align="center"),
    Column("DOI", 32, _PURPLE, lambda r, i: _first(r, "doi")),
    Column("Link", 30, _PURPLE, lambda r, i: _link(r)),
    Column(
        "Keywords",
        36,
        _AMBER,
        lambda r, i: "; ".join(str(k) for k in r.get("keywords") or [] if k),
    ),
    Column("Abstract", 60, _AMBER, lambda r, i: _first(r, "abstract")),
)


def _clean_text(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    value = ILLEGAL_CHARACTERS_RE.sub("", value)
    if len(value) > _EXCEL_CELL_LIMIT:
        value = value[: _EXCEL_CELL_LIMIT - 1] + "…"
    return value


def _solid(color: str) -> PatternFill:
    return PatternFill("solid", start_color=color, end_color=color)


def build_workbook(records: list[RisRecord]) -> Workbook:
    """Build the styled workbook for the given records."""
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_NAME
    ws.sheet_properties.tabColor = _TEAL
    ws.sheet_view.showGridLines = False

    side = Side(style="thin", color=_BORDER)
    border = Border(left=side, right=side, top=side, bottom=side)
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=11, color="1F2933")
    link_font = Font(name="Calibri", size=11, color="0563C1", underline="single")

    for col_no, col in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_no, value=col.header)
        cell.font = header_font
        cell.fill = _solid(col.color)
        cell.border = border
        cell.alignment = Alignment(
            horizontal="center", vertical="center", wrap_text=True
        )
        ws.column_dimensions[get_column_letter(col_no)].width = col.width
    ws.row_dimensions[1].height = 30

    for row_no, record in enumerate(records, start=2):
        article_id = row_no - 1
        band = _solid(_BAND) if article_id % 2 == 0 else None

        for col_no, col in enumerate(COLUMNS, start=1):
            value = _clean_text(col.getter(record, article_id))
            cell = ws.cell(row=row_no, column=col_no, value=value)
            if isinstance(value, str):
                cell.data_type = "s"  # never let "=..." in a title become a formula
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(
                horizontal=col.align, vertical="top", wrap_text=col.wrap
            )

            if col_no == 1:
                cell.fill = _solid(_ID_TINT)
                cell.font = Font(name="Calibri", size=11, bold=True, color=_NAVY)
            elif band:
                cell.fill = band

            if col.header == "DOI" and value:
                cell.hyperlink = f"https://doi.org/{value}"
                cell.font = link_font
            elif col.header == "Link" and value:
                cell.hyperlink = value
                cell.font = link_font

    last_row = max(len(records) + 1, 1)
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last_row}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"
    return wb


def export_records_to_xlsx(records: list[RisRecord], output_path: str | Path) -> int:
    """Write records to an .xlsx file (atomically). Returns the row count."""
    target = Path(output_path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp")

    try:
        build_workbook(records).save(tmp)
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise

    logger.info("Exported %d record(s) to %s", len(records), target)
    return len(records)


def export_ris_to_xlsx(input_path: str | Path, output_path: str | Path) -> int:
    """Read a RIS file and export it to .xlsx. Returns the number of articles."""
    records, errors = parse_ris_records(input_path)
    if errors:
        logger.warning("Skipped %d damaged entry(ies) in %s.", len(errors), input_path)
    return export_records_to_xlsx(records, output_path)
