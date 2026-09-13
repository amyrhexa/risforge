"""Merge multiple RIS files into one file without deduplication."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from risforge.cleaning import RisRecord, parse_ris_records, write_ris_records

logger = logging.getLogger(__name__)


@dataclass
class MergeResult:
    """Result of merging one or more RIS files."""

    input_file_count: int
    record_count: int
    errors: list[tuple[Path, int, str]] = field(default_factory=list)
    file_failures: list[tuple[Path, str]] = field(default_factory=list)
    output_path: Path = field(default_factory=Path)


def merge_ris_files(
    input_paths: str | Path | Sequence[str | Path],
    output_path: str | Path,
) -> MergeResult:
    """Combine RIS files into one output file, isolating per-file failures."""
    if isinstance(input_paths, (str, Path)):
        input_paths = [input_paths]

    paths = [Path(p).expanduser() for p in input_paths]

    if not paths:
        raise ValueError("merge_ris_files() requires at least one input path.")

    out_file = Path(output_path).expanduser()

    all_records: list[RisRecord] = []
    all_errors: list[tuple[Path, int, str]] = []
    file_failures: list[tuple[Path, str]] = []
    successful_count = 0

    for path in paths:
        if not path.exists():
            raise FileNotFoundError(f"Input file '{path}' not found.")

        logger.info("Reading %s", path)

        try:
            records, errors = parse_ris_records(path)
        except FileNotFoundError:
            raise
        except Exception as err:  # noqa: BLE001
            logger.error("Failed to process input file %s: %s", path, err)
            file_failures.append((path, str(err)))
            continue

        all_errors.extend((path, block_number, msg) for block_number, msg in errors)
        all_records.extend(records)
        successful_count += 1
        logger.debug("Parsed %d record(s) from %s.", len(records), path)

    write_ris_records(all_records, out_file)

    logger.info(
        "Merge complete: successful_files=%d failed_files=%d records=%d output=%s",
        successful_count,
        len(file_failures),
        len(all_records),
        out_file,
    )

    return MergeResult(
        input_file_count=successful_count,
        record_count=len(all_records),
        errors=all_errors,
        file_failures=file_failures,
        output_path=out_file,
    )
