"""Unified workflow orchestrator and pipeline execution engine."""

from __future__ import annotations

import json
import logging
import os
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from risforge.cleaning import (
    RisRecord,
    clean_ris_file,
    parse_ris_records,
    write_ris_records,
)
from risforge.converters import (
    ConversionReport,
    FileConversionReport,
    convert_nbib_file,
    convert_text_file,
)
from risforge.enrichment import RisEnricher, build_cached_session
from risforge.io_utils import atomic_write_text

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".ris", ".nbib", ".medline", ".pubmed", ".txt"}

IGNORED_DIR_NAMES = {
    ".git",
    ".svn",
    ".hg",
    ".venv",
    "venv",
    "env",
    ".env",
    "__pycache__",
    ".tox",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "build",
    "dist",
    ".idea",
    ".vscode",
}


def _is_cancelled(cancel_event: Any | None) -> bool:
    return cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)()


def _convert_input_file(path: Path) -> tuple[list[RisRecord], FileConversionReport]:
    if detect_format(path) == "NBIB":
        return convert_nbib_file(path)
    return convert_text_file(path)


def detect_format(path: Path) -> str:
    """Return recognized format name for a citation file."""
    ext = path.suffix.lower()
    if ext == ".ris":
        return "RIS"
    if ext in (".nbib", ".medline", ".pubmed"):
        return "NBIB"
    if ext == ".txt":
        return "Plain Text"
    return "Unknown"


def scan_directory_for_inputs(
    directory: Path,
    known_output_dirs: Sequence[Path] | None = None,
) -> list[Path]:
    """Recursively scan a directory for supported citation files."""
    found: list[Path] = []
    root_dir = directory.expanduser()

    if not root_dir.exists() or not root_dir.is_dir():
        return found

    exclusions = {p.expanduser().resolve() for p in (known_output_dirs or [])}

    for root, dirs, files in os.walk(root_dir):
        current_root = Path(root).resolve()

        if any(
            current_root == exc or exc in current_root.parents for exc in exclusions
        ):
            continue

        dirs[:] = [
            d
            for d in dirs
            if d.lower() not in IGNORED_DIR_NAMES and not d.startswith(".")
        ]

        for file_name in files:
            path = Path(root) / file_name
            if path.suffix.lower() in SUPPORTED_EXTENSIONS:
                found.append(path)

    return sorted(found)


def resolve_output_stems(input_paths: Sequence[Path]) -> dict[Path, str]:
    """Generate unique, deterministic base stems for each input path."""
    stem_counts: dict[str, int] = defaultdict(int)
    for p in input_paths:
        stem_counts[p.stem] += 1

    stems: dict[Path, str] = {}
    used_stems: set[str] = set()

    for p in input_paths:
        if stem_counts[p.stem] == 1:
            base = p.stem
        else:
            parent_name = p.parent.name
            base = f"{p.stem}_{parent_name}" if parent_name else p.stem

        unique = base
        counter = 1
        while unique in used_stems:
            unique = f"{base}_{counter}"
            counter += 1

        used_stems.add(unique)
        stems[p] = unique

    return stems


def make_safe_output_path(target: Path, resolved_inputs: set[Path]) -> Path:
    """Ensure an output path never overwrites any selected input file."""
    path = target.expanduser()
    if path.resolve() not in resolved_inputs:
        return path

    parent, stem, suffix = path.parent, path.stem, path.suffix
    candidate = parent / f"{stem}_out{suffix}"
    counter = 1
    while candidate.resolve() in resolved_inputs:
        candidate = parent / f"{stem}_out_{counter}{suffix}"
        counter += 1

    return candidate


@dataclass
class WorkflowConfig:
    """Configuration for a single-screen unified RisForge workflow run."""

    input_paths: list[Path]
    output_dir: Path
    merge: bool = False
    clean: bool = False
    enrich: bool = False
    email: str = ""
    request_delay: float = 0.1
    cache_name: str | Path | None = None


@dataclass
class WorkflowResult:
    """Consolidated summary of a finished workflow run."""

    output_files: list[Path]
    report_files: list[Path]
    input_file_count: int
    records_parsed: int
    records_converted: int
    records_merged: int
    records_cleaned: int
    records_enriched: int
    records_failed: int
    records_skipped: int
    warnings_count: int
    malformed_blocks: int
    file_failures: list[tuple[str, str]]
    run_report_path: Path
    conversion_report_path: Path | None = None
    failed_records_report_path: Path | None = None

    @property
    def primary_output_file(self) -> Path | None:
        """Return the most derived RIS output file generated by the run."""
        for ending in (".enriched.ris", ".clean.ris", ".ris"):
            for out in reversed(self.output_files):
                if out.name.endswith(ending):
                    return out
        return self.output_files[0] if self.output_files else None


@dataclass
class PipelineResult:
    """Backward-compatible result object for legacy pipeline callers."""

    cleaned_record_count: int = 0
    cleaning_errors: list[tuple[int, str]] = field(default_factory=list)
    enrichment_stats: dict[str, Any] = field(default_factory=dict)
    input_file_count: int = 1
    merged_record_count: int = 0
    merge_path: Path | None = None
    dedup_path: Path | None = None
    enriched_path: Path | None = None


def plan_workflow_outputs(config: WorkflowConfig) -> list[Path]:
    """Deterministically precompute all expected output paths."""
    if not config.input_paths:
        return []

    out_dir = config.output_dir.expanduser()
    resolved_inputs = {p.expanduser().resolve() for p in config.input_paths}

    planned: list[Path] = [
        make_safe_output_path(out_dir / "run_report.json", resolved_inputs)
    ]

    has_non_ris = any(detect_format(p) != "RIS" for p in config.input_paths)
    if has_non_ris:
        planned.append(
            make_safe_output_path(out_dir / "conversion_report.json", resolved_inputs)
        )

    if config.enrich:
        if config.merge:
            planned.append(
                make_safe_output_path(out_dir / "failed_records.json", resolved_inputs)
            )
        else:
            stems = resolve_output_stems(config.input_paths)
            for p in config.input_paths:
                planned.append(
                    make_safe_output_path(
                        out_dir / f"{stems[p]}_failed_records.json", resolved_inputs
                    )
                )

    if config.merge:
        merged_base = make_safe_output_path(out_dir / "merged.ris", resolved_inputs)
        planned.append(merged_base)

        if config.clean:
            planned.append(
                make_safe_output_path(out_dir / "merged.clean.ris", resolved_inputs)
            )
        if config.enrich:
            planned.append(
                make_safe_output_path(out_dir / "merged.enriched.ris", resolved_inputs)
            )
    else:
        stems = resolve_output_stems(config.input_paths)
        for p in config.input_paths:
            stem = stems[p]
            fmt = detect_format(p)

            if fmt != "RIS":
                planned.append(
                    make_safe_output_path(out_dir / f"{stem}.ris", resolved_inputs)
                )
            if config.clean:
                planned.append(
                    make_safe_output_path(
                        out_dir / f"{stem}.clean.ris", resolved_inputs
                    )
                )
            if config.enrich:
                planned.append(
                    make_safe_output_path(
                        out_dir / f"{stem}.enriched.ris", resolved_inputs
                    )
                )

    seen: set[Path] = set()
    unique_planned: list[Path] = []
    for p in planned:
        if p not in seen:
            seen.add(p)
            unique_planned.append(p)

    return unique_planned


def run_workflow(
    config: WorkflowConfig,
    on_stage: Callable[[str, str], None] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    on_log: Callable[[str, str], None] | None = None,
    cancel_event: Any | None = None,
) -> WorkflowResult:
    """Execute the complete RisForge workflow across selected files."""
    if not config.input_paths:
        raise ValueError("run_workflow() requires at least one input file.")

    def _log(level: str, msg: str) -> None:
        if on_log:
            on_log(level, msg)
        if level == "ERROR":
            logger.error(msg)
        elif level == "WARNING":
            logger.warning(msg)
        else:
            logger.info(msg)

    out_dir = config.output_dir.expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    input_paths = [Path(p).expanduser() for p in config.input_paths]
    resolved_inputs = {p.resolve() for p in input_paths}

    output_files: list[Path] = []
    report_files: list[Path] = []
    conversion_reports: list[FileConversionReport] = []
    file_failures: list[tuple[str, str]] = []

    records_parsed = 0
    records_converted = 0
    records_merged = 0
    records_cleaned = 0
    records_enriched = 0
    records_failed = 0
    records_skipped = 0
    conversion_warnings = 0
    malformed_blocks = 0

    shared_session = build_cached_session(config.cache_name) if config.enrich else None

    if config.merge:
        all_records: list[RisRecord] = []

        for index, path in enumerate(input_paths, start=1):
            if _is_cancelled(cancel_event):
                _log("INFO", "Workflow cancelled cooperatively.")
                break

            fmt = detect_format(path)

            try:
                if fmt in ("NBIB", "Plain Text"):
                    _log("INFO", f"Converting {path.name} ({fmt}) to RIS...")
                    if on_stage:
                        on_stage("convert", f"Converting {path.name}")

                    recs, rep = _convert_input_file(path)
                    conversion_reports.append(rep)
                    records_converted += rep.converted_records
                    records_skipped += rep.skipped_records
                    conversion_warnings += rep.warnings_count
                    all_records.extend(recs)
                else:
                    _log("INFO", f"Parsing RIS file {path.name}...")
                    recs, errors = parse_ris_records(path)
                    records_parsed += len(recs)
                    malformed_blocks += len(errors)
                    all_records.extend(recs)
            except Exception as err:  # noqa: BLE001
                _log("ERROR", f"Failed to process input file {path.name}: {err}")
                file_failures.append((str(path), str(err)))

            if on_progress:
                on_progress(index, len(input_paths))

        merged_target = make_safe_output_path(out_dir / "merged.ris", resolved_inputs)
        write_ris_records(all_records, merged_target)
        output_files.append(merged_target)
        records_merged = len(all_records)
        _log("INFO", f"Merged {records_merged} records into {merged_target.name}")

        current_working_file = merged_target

        if config.clean and not _is_cancelled(cancel_event):
            if on_stage:
                on_stage("clean", "Cleaning and deduplicating merged records...")

            clean_target = make_safe_output_path(
                out_dir / "merged.clean.ris", resolved_inputs
            )
            cleaned_recs, clean_errs = clean_ris_file(
                current_working_file, clean_target
            )
            records_cleaned = len(cleaned_recs)
            malformed_blocks += len(clean_errs)
            output_files.append(clean_target)
            _log(
                "INFO",
                f"Cleaned {records_cleaned} unique records into {clean_target.name}",
            )
            current_working_file = clean_target

        if config.enrich and not _is_cancelled(cancel_event):
            if on_stage:
                on_stage("enrich", "Enriching citations from scholarly APIs...")

            enrich_target = make_safe_output_path(
                out_dir / "merged.enriched.ris", resolved_inputs
            )
            fail_report_target = make_safe_output_path(
                out_dir / "failed_records.json", resolved_inputs
            )

            enricher = RisEnricher(email=config.email, session=shared_session)
            stats = enricher.enrich_file(
                input_path=current_working_file,
                output_path=enrich_target,
                fail_report_path=fail_report_target,
                request_delay_seconds=config.request_delay,
                progress_callback=on_progress,
                cancel_event=cancel_event,
            )

            records_enriched = stats.get("enriched", 0)
            records_failed = stats.get("failed", 0)
            output_files.append(enrich_target)

            if enricher.failed_records and fail_report_target.exists():
                report_files.append(fail_report_target)

            _log(
                "INFO",
                f"Enrichment complete: {records_enriched} enriched, {records_failed} failed",
            )

    else:
        if (
            not config.clean
            and not config.enrich
            and all(detect_format(p) == "RIS" for p in input_paths)
        ):
            _log(
                "WARNING",
                "No operations selected for RIS-only inputs; no output files will be produced.",
            )

        stems = resolve_output_stems(input_paths)
        total_files = len(input_paths)

        for file_idx, path in enumerate(input_paths, start=1):
            if _is_cancelled(cancel_event):
                _log("INFO", "Workflow cancelled cooperatively.")
                break

            stem = stems[path]
            fmt = detect_format(path)
            current_file: Path | None = None

            try:
                if fmt in ("NBIB", "Plain Text"):
                    _log("INFO", f"Converting {path.name} ({fmt}) to RIS...")
                    if on_stage:
                        on_stage(
                            "convert",
                            f"Converting {path.name} ({file_idx}/{total_files})",
                        )

                    recs, rep = _convert_input_file(path)
                    conversion_reports.append(rep)
                    records_converted += rep.converted_records
                    records_skipped += rep.skipped_records
                    conversion_warnings += rep.warnings_count

                    conv_target = make_safe_output_path(
                        out_dir / f"{stem}.ris", resolved_inputs
                    )
                    write_ris_records(recs, conv_target)
                    output_files.append(conv_target)
                    current_file = conv_target
                else:
                    _log("INFO", f"Processing {path.name}...")
                    recs, errors = parse_ris_records(path)
                    records_parsed += len(recs)
                    malformed_blocks += len(errors)
                    current_file = path

                if config.clean and current_file:
                    if on_stage:
                        on_stage(
                            "clean", f"Cleaning {path.name} ({file_idx}/{total_files})"
                        )

                    clean_target = make_safe_output_path(
                        out_dir / f"{stem}.clean.ris", resolved_inputs
                    )
                    cleaned_recs, clean_errs = clean_ris_file(
                        current_file, clean_target
                    )
                    records_cleaned += len(cleaned_recs)
                    malformed_blocks += len(clean_errs)
                    output_files.append(clean_target)
                    current_file = clean_target

                if config.enrich and current_file:
                    if on_stage:
                        on_stage(
                            "enrich",
                            f"Enriching {path.name} ({file_idx}/{total_files})",
                        )

                    enrich_target = make_safe_output_path(
                        out_dir / f"{stem}.enriched.ris", resolved_inputs
                    )
                    fail_report_target = make_safe_output_path(
                        out_dir / f"{stem}_failed_records.json", resolved_inputs
                    )

                    enricher = RisEnricher(email=config.email, session=shared_session)
                    stats = enricher.enrich_file(
                        input_path=current_file,
                        output_path=enrich_target,
                        fail_report_path=fail_report_target,
                        request_delay_seconds=config.request_delay,
                        progress_callback=on_progress,
                        cancel_event=cancel_event,
                    )

                    records_enriched += stats.get("enriched", 0)
                    records_failed += stats.get("failed", 0)
                    output_files.append(enrich_target)

                    if enricher.failed_records and fail_report_target.exists():
                        report_files.append(fail_report_target)

            except Exception as err:  # noqa: BLE001
                _log("ERROR", f"Failed to process file {path.name}: {err}")
                file_failures.append((str(path), str(err)))

            if on_progress:
                on_progress(file_idx, total_files)

    conversion_report_path: Path | None = None
    if conversion_reports:
        conversion_report_path = make_safe_output_path(
            out_dir / "conversion_report.json", resolved_inputs
        )
        report = ConversionReport.from_file_reports(conversion_reports)
        report.write_json(conversion_report_path)
        report_files.insert(0, conversion_report_path)

    run_report_path = make_safe_output_path(
        out_dir / "run_report.json", resolved_inputs
    )

    run_summary: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "selected_input_files": [str(p) for p in input_paths],
        "detected_formats": {str(p): detect_format(p) for p in input_paths},
        "selected_operations": {
            "merge": config.merge,
            "clean": config.clean,
            "enrich": config.enrich,
        },
        "output_directory": str(out_dir),
        "generated_output_files": [str(p) for p in output_files],
        "report_files": [str(p) for p in report_files] + [str(run_report_path)],
        "number_of_records_parsed": records_parsed,
        "number_of_records_converted": records_converted,
        "number_of_records_merged": records_merged,
        "number_of_records_cleaned": records_cleaned,
        "number_of_records_enriched": records_enriched,
        "number_of_warnings": conversion_warnings,
        "number_of_skipped_records": records_skipped,
        "number_of_failed_records": records_failed,
        "malformed_ris_blocks": malformed_blocks,
        "file_failures": file_failures,
    }

    run_text = json.dumps(run_summary, indent=2, ensure_ascii=False)
    atomic_write_text(run_report_path, run_text)
    report_files.append(run_report_path)

    failed_records_report_path = next(
        (p for p in report_files if "failed" in p.name), None
    )

    return WorkflowResult(
        output_files=output_files,
        report_files=report_files,
        input_file_count=len(input_paths),
        records_parsed=records_parsed,
        records_converted=records_converted,
        records_merged=records_merged,
        records_cleaned=records_cleaned,
        records_enriched=records_enriched,
        records_failed=records_failed,
        records_skipped=records_skipped,
        warnings_count=conversion_warnings,
        malformed_blocks=malformed_blocks,
        file_failures=file_failures,
        run_report_path=run_report_path,
        conversion_report_path=conversion_report_path,
        failed_records_report_path=failed_records_report_path,
    )
