"""Cleaning, normalization, and deduplication for RIS records."""

from __future__ import annotations

import logging
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

import rispy
import rispy.writer

from risforge.exceptions import RisParsingError
from risforge.io_utils import atomic_write_text, read_text_utf8

logger = logging.getLogger(__name__)

RisRecord = dict[str, Any]

_RECORD_START = re.compile(r"^(?=TY\s+-)", re.MULTILINE)
_NON_WORD = re.compile(r"[^\w\s]", flags=re.UNICODE)
_WHITESPACE = re.compile(r"\s+")


class CleanRisWriter(rispy.writer.RisWriter):
    """RIS writer without record numbering and with standard CRLF line endings."""

    NEWLINE = "\r\n"

    def set_header(self, count: int) -> str:
        return ""


def _canonicalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).lower()
    normalized = _NON_WORD.sub("", normalized).replace("_", "")
    return _WHITESPACE.sub(" ", normalized).strip()


def normalize_title(title: str | None) -> str:
    """Normalize a title for deduplication comparison."""
    if not isinstance(title, str) or not title:
        return ""
    return _canonicalize(title)


def extract_first_author(author_list: list[str] | None) -> str:
    """Extract a normalized first-author key: surname plus initials."""
    if not author_list or not isinstance(author_list[0], str):
        return ""

    parts = author_list[0].split(",")
    last_name = parts[0].strip()
    initials = ""

    if len(parts) > 1:
        tokens = re.split(r"[\s.\-]+", parts[1].strip())
        initials = "".join(token[0] for token in tokens if token)

    return _canonicalize(f"{last_name} {initials}".strip())


def normalize_doi(doi: str | None) -> str:
    """Normalize a DOI by removing URL prefixes and trailing punctuation."""
    if not isinstance(doi, str) or not doi:
        return ""

    cleaned = doi.strip().lower()
    cleaned = re.sub(r"^(https?://)?(dx\.)?doi\.org/|^doi:", "", cleaned)
    return re.sub(r"[\s.,;:]+$", "", cleaned)


def count_fields(record: RisRecord) -> int:
    """Count populated fields in a record."""
    total = 0
    for key, value in record.items():
        if key == "unknown_tag":
            for values in value.values():
                total += sum(bool(item) for item in values)
        elif isinstance(value, list):
            total += sum(bool(item) for item in value)
        elif value:
            total += 1
    return total


def _copy_record(record: RisRecord) -> RisRecord:
    copied: RisRecord = {}
    for key, value in record.items():
        if key == "unknown_tag":
            copied[key] = defaultdict(
                list,
                {tag: list(items) for tag, items in value.items()},
            )
        elif isinstance(value, list):
            copied[key] = list(value)
        else:
            copied[key] = value
    return copied


def merge_cluster(cluster: list[RisRecord]) -> RisRecord:
    """Merge duplicate records into one record without losing fields."""
    if len(cluster) == 1:
        return cluster[0]

    best = max(cluster, key=count_fields)
    merged = _copy_record(best)

    unknown = merged.setdefault("unknown_tag", defaultdict(list))

    for record in cluster:
        if record is best:
            continue

        for key, value in record.items():
            if key == "unknown_tag":
                for tag, items in value.items():
                    target = unknown.setdefault(tag, [])
                    for item in items:
                        if item not in target:
                            target.append(item)
            elif key not in merged or not merged[key]:
                merged[key] = list(value) if isinstance(value, list) else value
            elif isinstance(merged[key], list) and isinstance(value, list):
                for item in value:
                    if item not in merged[key]:
                        merged[key].append(item)

    return merged


class RecordUnionFind:
    """Disjoint-set structure for clustering duplicate records."""

    def __init__(self, records: list[RisRecord]) -> None:
        self._parents = list(range(len(records)))
        self._root_dois = [normalize_doi(record.get("doi", "")) for record in records]

    def find(self, index: int) -> int:
        root = index
        while self._parents[root] != root:
            root = self._parents[root]

        current = index
        while current != root:
            next_index = self._parents[current]
            self._parents[current] = root
            current = next_index

        return root

    def union(self, first: int, second: int) -> bool:
        root_first = self.find(first)
        root_second = self.find(second)

        if root_first == root_second:
            return False

        doi_first = self._root_dois[root_first]
        doi_second = self._root_dois[root_second]

        if doi_first and doi_second and doi_first != doi_second:
            return False

        self._parents[root_first] = root_second
        self._root_dois[root_second] = doi_first or doi_second
        return True


def _read_ris_text(input_path: Path) -> str:
    if not input_path.exists():
        raise FileNotFoundError(f"Input file '{input_path}' not found.")

    try:
        return read_text_utf8(input_path)
    except UnicodeDecodeError as error:
        raise RisParsingError(
            f"Could not read '{input_path}' as UTF-8 text. "
            "The file may be saved in a different encoding; re-save it as UTF-8."
        ) from error


def parse_ris_records(
    input_path: str | Path,
) -> tuple[list[RisRecord], list[tuple[int, str]]]:
    """Parse RIS records block by block, tolerating malformed blocks and preamble."""
    path = Path(input_path)
    text = _read_ris_text(path)

    records: list[RisRecord] = []
    errors: list[tuple[int, str]] = []

    for block_number, block in enumerate(_RECORD_START.split(text), start=1):
        stripped = block.strip()
        if not stripped or (block_number == 1 and not stripped.startswith("TY")):
            continue

        block_text = block if stripped.startswith("TY") else f"TY  -{block}"

        try:
            parsed = rispy.loads(block_text)
        except Exception as error:  # noqa: BLE001
            errors.append((block_number, str(error)))
            continue

        if parsed:
            records.extend(parsed)
        else:
            errors.append((block_number, "Empty parse result"))

    return records, errors


def write_ris_records(records: list[RisRecord], output_path: str | Path) -> None:
    """Write records crash-safely to disk using atomic replacement."""
    target = Path(output_path)
    text = rispy.dumps(records, implementation=CleanRisWriter)
    atomic_write_text(target, text)


def clean_ris_file(
    input_path: str | Path,
    output_path: str | Path,
    strict_dedup: bool = False,
) -> tuple[list[RisRecord], list[tuple[int, str]]]:
    """Clean, deduplicate, and write a RIS file."""
    src = Path(input_path)
    dest = Path(output_path)

    records, errors = parse_ris_records(src)

    if errors:
        logger.warning("Skipped %d malformed block(s) in %s.", len(errors), src)

    if not records:
        logger.warning("No valid records found in %s. Writing empty output.", src)
        write_ris_records([], dest)
        return [], errors

    union_find = RecordUnionFind(records)
    doi_map: dict[str, int] = {}
    doi_duplicates_removed = 0

    for index, record in enumerate(records):
        doi = normalize_doi(record.get("doi", ""))
        if not doi:
            continue

        if doi in doi_map:
            if union_find.union(index, doi_map[doi]):
                doi_duplicates_removed += 1
        else:
            doi_map[doi] = index

    composite_map: dict[str, int] = {}
    title_author_duplicates_removed = 0

    for index, record in enumerate(records):
        title = normalize_title(record.get("title", ""))
        author = extract_first_author(record.get("authors", []))
        year = str(record.get("year", "")).strip()

        if not title or not author:
            continue
        if strict_dedup and not year:
            continue

        composite_key = (
            f"{title}|{author}|{year}" if strict_dedup else f"{title}|{author}"
        )

        if composite_key in composite_map:
            if union_find.union(index, composite_map[composite_key]):
                title_author_duplicates_removed += 1
            composite_map[composite_key] = union_find.find(index)
        else:
            composite_map[composite_key] = union_find.find(index)

    clusters: dict[int, list[int]] = defaultdict(list)
    for index in range(len(records)):
        clusters[union_find.find(index)].append(index)

    final_records = [
        merge_cluster([records[i] for i in indices]) for indices in clusters.values()
    ]

    write_ris_records(final_records, dest)

    total_removed = doi_duplicates_removed + title_author_duplicates_removed
    logger.info(
        "Deduplication complete: input=%d malformed=%d duplicates_removed=%d output=%s",
        len(records),
        len(errors),
        total_removed,
        dest,
    )

    return final_records, errors
