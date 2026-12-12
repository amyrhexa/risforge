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
_YEAR = re.compile(r"\b(1[5-9]\d\d|20\d\d)\b")

# Preprint and print years often differ by one; treat that as the same year.
_YEAR_TOLERANCE = 1
# Another abstract only replaces ours when it is clearly longer (truncated copy).
_ABSTRACT_REPLACE_RATIO = 1.5


class CleanRisWriter(rispy.writer.RisWriter):
    """RIS writer without record numbering and with standard CRLF line endings."""

    NEWLINE = "\r\n"

    def set_header(self, count: int) -> str:
        return ""


def _canonicalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).lower()
    normalized = re.sub(r"[-_/]", " ", normalized)  # "Deep-Learning" == "Deep Learning"
    normalized = _NON_WORD.sub("", normalized)
    return _WHITESPACE.sub(" ", normalized).strip()


def normalize_title(title: str | None) -> str:
    """Normalize a title for deduplication comparison."""
    if not isinstance(title, str) or not title:
        return ""
    return _canonicalize(title)


def _initials(given: str) -> str:
    return "".join(token[0] for token in re.split(r"[\s.\-]+", given) if token)


def split_author(name: str) -> tuple[str, str]:
    """Split an author string into (surname, initials).

    Understands "Last, First M.", "Last AB" (PubMed style) and "First M. Last".
    """
    name = name.strip()
    if "," in name:
        surname, _, given = name.partition(",")
        return surname.strip(), _initials(given.strip())

    tokens = name.split()
    if len(tokens) < 2:
        return name, ""

    last = tokens[-1]
    bare = last.replace(".", "")
    if bare.isalpha() and bare.isupper() and len(bare) <= 3:
        return " ".join(tokens[:-1]), bare
    return last, _initials(" ".join(tokens[:-1]))


def extract_first_author(author_list: list[str] | None) -> str:
    """Extract a normalized first-author key: surname plus initials."""
    if not author_list or not isinstance(author_list[0], str):
        return ""

    surname, initials = split_author(author_list[0])
    return _canonicalize(f"{surname} {initials}".strip())


def normalize_doi(doi: str | None) -> str:
    """Normalize a DOI by removing URL prefixes and trailing punctuation."""
    if not isinstance(doi, str) or not doi:
        return ""

    cleaned = doi.strip().lower()
    cleaned = re.sub(r"^(https?://)?(dx\.)?doi\.org/|^doi:", "", cleaned)

    while True:
        stripped = re.sub(r"[\s.,;:>\]]+$", "", cleaned)
        # A closing bracket is only noise when it has no opening partner.
        if stripped.endswith(")") and stripped.count(")") > stripped.count("("):
            stripped = stripped[:-1]
        if stripped == cleaned:
            return cleaned
        cleaned = stripped


def _year_of(record: RisRecord) -> int | None:
    match = _YEAR.search(str(record.get("year") or record.get("date") or ""))
    return int(match.group(1)) if match else None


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


def _same_author(first: str, second: str) -> bool:
    surname_a, initials_a = split_author(first)
    surname_b, initials_b = split_author(second)
    if _canonicalize(surname_a) != _canonicalize(surname_b):
        return False
    a, b = initials_a.lower(), initials_b.lower()
    return not a or not b or a.startswith(b) or b.startswith(a)


def _merge_list(key: str, target: list[Any], incoming: list[Any]) -> None:
    """Add new items to target, treating variants of one author as the same."""
    for item in incoming:
        if not isinstance(item, str):
            if item not in target:
                target.append(item)
            continue

        for index, existing in enumerate(target):
            if not isinstance(existing, str):
                continue
            if key == "authors":
                same = _same_author(existing, item)
            else:
                same = existing.casefold() == item.casefold()
            if same:
                if key == "authors" and len(item) > len(existing):
                    target[index] = item  # keep the fuller form: "John A." > "J.A."
                break
        else:
            target.append(item)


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
                _merge_list(key, merged[key], value)
            elif (
                key == "abstract"
                and isinstance(value, str)
                and isinstance(merged[key], str)
                and len(value) >= _ABSTRACT_REPLACE_RATIO * len(merged[key])
            ):
                merged[key] = value

    return merged


class RecordUnionFind:
    """Disjoint-set structure for clustering duplicate records."""

    def __init__(self, records: list[RisRecord]) -> None:
        self._parents = list(range(len(records)))
        self._root_dois = [normalize_doi(record.get("doi", "")) for record in records]
        self._root_years = [_year_of(record) for record in records]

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

    def union(self, first: int, second: int, check_year: bool = False) -> bool:
        root_first = self.find(first)
        root_second = self.find(second)

        if root_first == root_second:
            return False

        doi_first = self._root_dois[root_first]
        doi_second = self._root_dois[root_second]

        if doi_first and doi_second and doi_first != doi_second:
            return False

        year_first = self._root_years[root_first]
        year_second = self._root_years[root_second]

        if (
            check_year
            and year_first is not None
            and year_second is not None
            and abs(year_first - year_second) > _YEAR_TOLERANCE
        ):
            return False

        self._parents[root_first] = root_second
        self._root_dois[root_second] = doi_first or doi_second
        self._root_years[root_second] = year_first or year_second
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


def _prune_empty(records: list[RisRecord]) -> list[RisRecord]:
    """Drop empty fields so the RIS file has no blank 'XX  - ' lines."""
    pruned: list[RisRecord] = []
    for record in records:
        clean: RisRecord = {}
        for key, value in record.items():
            if key == "unknown_tag":
                tags = {t: [i for i in v if i] for t, v in value.items()}
                tags = {t: v for t, v in tags.items() if v}
                if tags:
                    clean[key] = tags
            elif isinstance(value, list):
                items = [item for item in value if item]
                if items:
                    clean[key] = items
            elif value not in ("", None):
                clean[key] = value
        pruned.append(clean)
    return pruned


def write_ris_records(records: list[RisRecord], output_path: str | Path) -> None:
    """Write records crash-safely to disk using atomic replacement."""
    target = Path(output_path)
    text = rispy.dumps(_prune_empty(records), implementation=CleanRisWriter)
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
            if union_find.union(index, composite_map[composite_key], check_year=True):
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
