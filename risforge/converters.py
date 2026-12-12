"""Converters for NBIB/PubMed and plain-text citations into valid RIS files."""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from risforge.cleaning import RisRecord, normalize_doi, write_ris_records
from risforge.exceptions import ConversionError
from risforge.io_utils import atomic_write_text, read_text_utf8

logger = logging.getLogger(__name__)

DOI_PATTERN = re.compile(r"(10\.\d{4,9}/[-._;()/:A-Z0-9]+)", re.IGNORECASE)
YEAR_PATTERN = re.compile(r"\b(19\d\d|20\d\d)\b")
NBIB_TAG_LINE = re.compile(r"^([A-Za-z0-9_]{2,32})\s*-(?:\s+(.*))?$")

_NBIB_TYPE_MAP: dict[str, str] = {
    "journal article": "JOUR",
    "review": "JOUR",
    "editorial": "JOUR",
    "letter": "JOUR",
    "book": "BOOK",
    "book chapter": "CHAP",
    "clinical trial": "JOUR",
    "meta-analysis": "JOUR",
}

_APA_REGEX = re.compile(
    r"^(?P<authors>.+?)\s*\((?P<year>(?:19|20)\d{2}[a-z]?)\)\.\s*"
    r"(?P<title>.+?\??)\.\s*"
    r"(?P<journal>[^,\d]+)"
    r"(?:,\s*(?P<volume>\d+)(?:\((?P<issue>[^)]+)\))?)?"
    r"(?:,\s*(?:pp?\.?\s*)?(?P<pages>\d+[\d\-–—]+))?",
    re.DOTALL,
)

_VANCOUVER_REGEX = re.compile(
    r"^(?P<authors>.+?)\.\s*"
    r"(?P<title>.+?\??)\.\s*"
    r"(?P<journal>[^.\d]+)\.?\s*"
    r"(?P<year>(?:19|20)\d{2});\s*"
    r"(?P<volume>\d+)(?:\((?P<issue>[^)]+)\))?"
    r"(?::(?P<pages>\d+[\d\-–—]+))?",
    re.DOTALL,
)


@dataclass
class ConversionRecordResult:
    """Status and metadata for a single converted record."""

    record_index: int
    status: str
    title: str | None = None
    doi: str | None = None
    warnings: list[str] = field(default_factory=list)
    raw_snippet: str | None = None


@dataclass
class FileConversionReport:
    """Summary of records converted from a single input file."""

    input_file: str
    format: str
    total_records: int
    converted_records: int
    skipped_records: int
    warnings_count: int
    records: list[ConversionRecordResult] = field(default_factory=list)


@dataclass
class ConversionReport:
    """Full conversion report across all processed files."""

    summary: dict[str, int]
    files: list[FileConversionReport] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def write_json(self, destination: str | Path) -> None:
        path = Path(destination).expanduser()
        text = json.dumps(self.to_dict(), indent=2, ensure_ascii=False)
        atomic_write_text(path, text)

    @classmethod
    def from_file_reports(cls, files: list[FileConversionReport]) -> ConversionReport:
        summary = {
            "total_input_files": len(files),
            "total_records_processed": sum(f.total_records for f in files),
            "successful_records": sum(f.converted_records for f in files),
            "skipped_records": sum(f.skipped_records for f in files),
            "warnings_count": sum(f.warnings_count for f in files),
        }
        return cls(summary=summary, files=files)


def _read_text_safely(file_path: Path) -> str:
    if not file_path.exists():
        raise FileNotFoundError(f"Input file '{file_path}' not found.")

    try:
        return read_text_utf8(file_path)
    except UnicodeDecodeError as error:
        raise ConversionError(
            f"Could not read '{file_path}' as UTF-8. Please re-save as UTF-8."
        ) from error


def _extract_doi_from_value(value: str) -> str | None:
    if not value:
        return None
    match = DOI_PATTERN.search(value)
    return normalize_doi(match.group(1)) if match else None


def _summarize_reports(reports: list[ConversionRecordResult]) -> tuple[int, int, int]:
    converted = sum(1 for r in reports if r.status in ("converted", "warning"))
    skipped = sum(1 for r in reports if r.status == "skipped")
    warnings = sum(len(r.warnings) for r in reports)
    return converted, skipped, warnings


def _parse_nbib_raw_records(text: str) -> list[dict[str, list[str]]]:
    records: list[dict[str, list[str]]] = []
    current_record: dict[str, list[str]] = defaultdict(list)
    current_tag: str | None = None

    for raw_line in text.splitlines():
        line = raw_line.rstrip()

        if not line:
            if current_record:
                records.append(current_record)
                current_record = defaultdict(list)
                current_tag = None
            continue

        match = NBIB_TAG_LINE.match(line)
        if match:
            tag, val = match.group(1), (match.group(2) or "").strip()

            if tag == "ER":
                if current_record:
                    records.append(current_record)
                    current_record = defaultdict(list)
                    current_tag = None
                continue

            is_header = (
                (tag == "PMID" and "PMID" in current_record)
                or (tag == "OWN" and "OWN" in current_record)
                or (
                    tag in ("PMID", "OWN")
                    and ("TI" in current_record or "TT" in current_record)
                )
            )

            if is_header and current_record:
                records.append(current_record)
                current_record = defaultdict(list)

            current_tag = tag
            current_record[tag].append(val)
        elif current_tag and line.startswith(("    ", "  ", "\t")):
            continuation = line.strip()
            if continuation and current_record[current_tag]:
                current_record[current_tag][-1] += " " + continuation

    if current_record:
        records.append(current_record)

    return records


def _convert_single_nbib_record(
    raw_tags: dict[str, list[str]],
    index: int,
) -> tuple[RisRecord | None, ConversionRecordResult]:
    warnings: list[str] = []

    title = ""
    if raw_tags.get("TI"):
        title = " ".join(raw_tags["TI"]).strip()
    elif raw_tags.get("TT"):
        title = " ".join(raw_tags["TT"]).strip()

    authors: list[str] = []
    if raw_tags.get("FAU"):
        authors = [a.strip() for a in raw_tags["FAU"] if a.strip()]
    elif raw_tags.get("AU"):
        authors = [a.strip() for a in raw_tags["AU"] if a.strip()]

    journal = ""
    if raw_tags.get("JT"):
        journal = raw_tags["JT"][0].strip()
    elif raw_tags.get("TA"):
        journal = raw_tags["TA"][0].strip()

    date_pub = " ".join(raw_tags.get("DP", []))
    year: str | None = None
    if date_pub:
        match = YEAR_PATTERN.search(date_pub)
        if match:
            year = match.group(1)

    if not year and raw_tags.get("DEP"):
        match = YEAR_PATTERN.search(" ".join(raw_tags["DEP"]))
        if match:
            year = match.group(1)

    volume = raw_tags.get("VI", [None])[0]
    issue = raw_tags.get("IP", [None])[0]
    pages = raw_tags.get("PG", [None])[0]

    start_page: str | None = None
    end_page: str | None = None
    if pages:
        parts = re.split(r"[-–—]+", pages.strip(), maxsplit=1)
        start_page = parts[0].strip()
        end_page = parts[1].strip() if len(parts) > 1 else None

    abstract = "\n".join(raw_tags.get("AB", [])).strip() or None

    doi: str | None = None
    for tag_key in ("LID", "AID"):
        for candidate in raw_tags.get(tag_key, []):
            extracted = _extract_doi_from_value(candidate)
            if extracted:
                doi = extracted
                break
        if doi:
            break

    urls: list[str] = []
    pmid = raw_tags.get("PMID", [None])[0]
    if pmid:
        urls.append(f"https://pubmed.ncbi.nlm.nih.gov/{pmid.strip()}/")

    keywords: list[str] = []
    for kw in raw_tags.get("OT", []) + raw_tags.get("MH", []):
        cleaned_kw = kw.strip().lstrip("*")
        if cleaned_kw and cleaned_kw not in keywords:
            keywords.append(cleaned_kw)

    types = [p.lower().strip() for p in raw_tags.get("PT", [])]
    ref_type = "JOUR"
    for item in types:
        if item in _NBIB_TYPE_MAP:
            ref_type = _NBIB_TYPE_MAP[item]
            break

    mapped_keys = {
        "TI",
        "TT",
        "FAU",
        "AU",
        "JT",
        "TA",
        "DP",
        "DEP",
        "VI",
        "IP",
        "PG",
        "AB",
        "LID",
        "AID",
        "PMID",
        "OT",
        "MH",
        "PT",
    }

    # PubMed tags are up to four letters long, which RIS cannot represent, so
    # anything we do not map is kept as readable notes ("SO: J Med ...").
    notes = [
        f"{tag}: {val}"
        for tag, vals in raw_tags.items()
        if tag not in mapped_keys
        for val in vals
        if val
    ]

    if not title and not doi and not authors:
        return None, ConversionRecordResult(
            record_index=index,
            status="skipped",
            warnings=["Record lacked title, author, and DOI"],
            raw_snippet=str(dict(raw_tags))[:200],
        )

    if not doi:
        warnings.append("No DOI found or extracted from record")

    record: RisRecord = {
        "type_of_reference": ref_type,
        "title": title,
        "authors": authors,
        "secondary_title": journal,
        "year": year or "",
        "date": date_pub or "",
        "volume": volume or "",
        "number": issue or "",
        "start_page": start_page or "",
        "end_page": end_page or "",
        "abstract": abstract or "",
        "doi": doi or "",
        "urls": urls,
        "keywords": keywords,
        "notes": notes,
    }

    result = ConversionRecordResult(
        record_index=index,
        status="warning" if warnings else "converted",
        title=title or None,
        doi=doi or None,
        warnings=warnings,
    )

    return record, result


def convert_nbib_text(
    text: str,
) -> tuple[list[RisRecord], list[ConversionRecordResult]]:
    """Convert raw NBIB text content into RIS records and record reports."""
    raw_records = _parse_nbib_raw_records(text)
    records: list[RisRecord] = []
    reports: list[ConversionRecordResult] = []

    for index, raw_record in enumerate(raw_records, start=1):
        converted, report = _convert_single_nbib_record(raw_record, index)
        reports.append(report)
        if converted:
            records.append(converted)

    return records, reports


def convert_nbib_file(
    path: str | Path,
) -> tuple[list[RisRecord], FileConversionReport]:
    """Convert a single .nbib file into RIS records and report."""
    file_path = Path(path).expanduser()
    text = _read_text_safely(file_path)
    records, reports = convert_nbib_text(text)
    converted_count, skipped_count, warnings_count = _summarize_reports(reports)

    file_report = FileConversionReport(
        input_file=str(file_path),
        format="nbib",
        total_records=len(reports),
        converted_records=converted_count,
        skipped_records=skipped_count,
        warnings_count=warnings_count,
        records=reports,
    )

    return records, file_report


def _split_text_citations(text: str) -> list[str]:
    blocks = [b.strip() for b in re.split(r"\n\s*\n+", text) if b.strip()]
    if len(blocks) > 1:
        return blocks

    numbered = re.split(r"(?m)^\s*(?:\[\d+\]|\d+\.)\s+", text)
    cleaned_numbered = [b.strip() for b in numbered if b.strip()]
    if len(cleaned_numbered) > 1:
        return cleaned_numbered

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines if len(lines) > 1 else blocks


def _parse_authors_string(authors_str: str) -> list[str]:
    cleaned = re.sub(r"\s+and\s+|\s+&\s+", ", ", authors_str, flags=re.IGNORECASE)
    parts = re.split(r"[;,]\s*", cleaned)

    authors: list[str] = []
    temp: list[str] = []

    for part in parts:
        token = part.strip()
        if not token:
            continue

        temp.append(token)

        if len(temp) == 2 and not re.search(r"\d", temp[1]):
            authors.append(f"{temp[0]}, {temp[1]}")
            temp = []
        elif len(temp) == 1 and not re.search(r"\s", temp[0]) and len(parts) > 1:
            continue
        else:
            authors.append(" ".join(temp))
            temp = []

    if temp:
        authors.append(" ".join(temp))

    return [a for a in authors if len(a) > 1] or [authors_str.strip()]


def _convert_single_text_citation(
    citation: str,
    index: int,
) -> tuple[RisRecord | None, ConversionRecordResult]:
    warnings: list[str] = []

    clean_text = re.sub(r"^\s*(?:\[\d+\]|\d+\.)\s*", "", citation).strip()
    clean_text = re.sub(r"\s+", " ", clean_text)

    if len(clean_text) < 15:
        return None, ConversionRecordResult(
            record_index=index,
            status="skipped",
            warnings=["Citation text was too short or empty"],
            raw_snippet=clean_text[:100],
        )

    doi = _extract_doi_from_value(clean_text)
    if not doi:
        warnings.append("No DOI found in citation string")

    urls: list[str] = []
    url_match = re.search(r"https?://[^\s)\]]+", clean_text)
    if url_match:
        urls.append(url_match.group(0))

    title: str = ""
    authors: list[str] = []
    journal: str = ""
    year: str = ""
    volume: str = ""
    issue: str = ""
    start_page: str = ""
    end_page: str = ""

    match = _APA_REGEX.match(clean_text) or _VANCOUVER_REGEX.match(clean_text)

    if match:
        group = match.groupdict()
        title = group["title"].strip()
        authors = _parse_authors_string(group["authors"].strip())
        year = group["year"].strip()
        journal = (group.get("journal") or "").strip()
        volume = group.get("volume") or ""
        issue = group.get("issue") or ""
        pages = group.get("pages") or ""

        if pages:
            parts = re.split(r"[-–—]+", pages, maxsplit=1)
            start_page = parts[0].strip()
            end_page = parts[1].strip() if len(parts) > 1 else ""
    else:
        warnings.append("Pattern fallback used: manual inspection advised")
        ymatch = YEAR_PATTERN.search(clean_text)
        if ymatch:
            year = ymatch.group(1)

        quote_match = re.search(r'["“](.+?)["”]', clean_text)
        if quote_match:
            title = quote_match.group(1).strip()
            pre = clean_text[: quote_match.start()].strip().rstrip(".")
            if pre:
                authors = _parse_authors_string(pre)
        else:
            segments = [s.strip() for s in clean_text.split(". ") if s.strip()]
            if len(segments) >= 2:
                authors = _parse_authors_string(segments[0])
                title = segments[1]
                if len(segments) >= 3:
                    journal = segments[2]
            elif doi:
                title = clean_text

    if not title and not doi:
        return None, ConversionRecordResult(
            record_index=index,
            status="skipped",
            warnings=["Could not detect title or DOI with reasonable confidence"],
            raw_snippet=clean_text[:120],
        )

    record: RisRecord = {
        "type_of_reference": "JOUR",
        "title": title,
        "authors": authors,
        "secondary_title": journal,
        "year": year,
        "volume": volume,
        "number": issue,
        "start_page": start_page,
        "end_page": end_page,
        "doi": doi or "",
        "urls": urls,
        "notes": [f"Original citation: {clean_text}"],
    }

    result = ConversionRecordResult(
        record_index=index,
        status="warning" if warnings else "converted",
        title=title or None,
        doi=doi or None,
        warnings=warnings,
    )

    return record, result


def convert_plain_text(
    text: str,
) -> tuple[list[RisRecord], list[ConversionRecordResult]]:
    """Convert raw plain text citation string into RIS records and reports."""
    snippets = _split_text_citations(text)
    records: list[RisRecord] = []
    reports: list[ConversionRecordResult] = []

    for index, snippet in enumerate(snippets, start=1):
        converted, report = _convert_single_text_citation(snippet, index)
        reports.append(report)
        if converted:
            records.append(converted)

    return records, reports


def convert_text_file(
    path: str | Path,
) -> tuple[list[RisRecord], FileConversionReport]:
    """Convert a single plain text citation file into RIS records and report."""
    file_path = Path(path).expanduser()
    text = _read_text_safely(file_path)
    records, reports = convert_plain_text(text)
    converted_count, skipped_count, warnings_count = _summarize_reports(reports)

    file_report = FileConversionReport(
        input_file=str(file_path),
        format="text",
        total_records=len(reports),
        converted_records=converted_count,
        skipped_records=skipped_count,
        warnings_count=warnings_count,
        records=reports,
    )

    return records, file_report


def convert_to_ris(
    input_paths: str | Path | Sequence[str | Path],
    output_path: str | Path,
    report_path: str | Path = "conversion_report.json",
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> ConversionReport:
    """Convert multiple NBIB and plain text citation files into a valid RIS file."""
    if isinstance(input_paths, (str, Path)):
        input_paths = [input_paths]

    paths = [Path(p).expanduser() for p in input_paths]
    if not paths:
        raise ValueError("convert_to_ris() requires at least one input file.")

    for p in paths:
        if p.suffix.lower() == ".ris":
            raise ConversionError(
                f"convert_to_ris() received an existing RIS file '{p.name}'. "
                "RIS files should be processed via cleaning or merging, not converted."
            )

    output_file = Path(output_path).expanduser()
    report_file = Path(report_path).expanduser()

    all_records: list[RisRecord] = []
    file_reports: list[FileConversionReport] = []
    total_files = len(paths)

    for file_index, path in enumerate(paths, start=1):
        if progress_callback:
            progress_callback(file_index, total_files, f"Converting {path.name}...")

        suffix = path.suffix.lower()
        if suffix in (".nbib", ".medline", ".pubmed"):
            records, file_report = convert_nbib_file(path)
        else:
            records, file_report = convert_text_file(path)

        all_records.extend(records)
        file_reports.append(file_report)

    write_ris_records(all_records, output_file)

    report = ConversionReport.from_file_reports(file_reports)
    report.write_json(report_file)

    logger.info(
        "Conversion complete: %d records converted from %d files to %s (report: %s)",
        len(all_records),
        total_files,
        output_file,
        report_file,
    )

    return report
