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
from risforge.excel_export import export_ris_to_xlsx
from risforge.exceptions import RisForgeError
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
    export_excel: bool = False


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
    excel_files: list[Path] = field(default_factory=list)
    records_exported: int = 0
    cancelled: bool = False

    @property
    def primary_output_file(self) -> Path | None:
        """Return the most derived RIS output file generated by the run."""
        for ending in (".enriched.ris", ".clean.ris", ".ris"):
            for out in reversed(self.output_files):
                if out.name.endswith(ending):
                    return out
        return self.output_files[0] if self.output_files else None


def _stage_suffix(config: WorkflowConfig) -> str:
    """Suffix of the last RIS stage that runs, used to name the Excel file."""
    if config.enrich:
        return ".enriched"
    if config.clean:
        return ".clean"
    return ""


def plan_workflow_outputs(config: WorkflowConfig) -> list[Path]:
    """Deterministically precompute all expected output paths."""
    if not config.input_paths:
        return []

    out_dir = config.output_dir.expanduser()
    resolved_inputs = {p.expanduser().resolve() for p in config.input_paths}

    def safe(name: str) -> Path:
        return make_safe_output_path(out_dir / name, resolved_inputs)

    planned: list[Path] = [safe("run_report.json")]
    suffix = _stage_suffix(config)

    if any(detect_format(p) != "RIS" for p in config.input_paths):
        planned.append(safe("conversion_report.json"))

    stems = resolve_output_stems(config.input_paths)

    if config.enrich:
        if config.merge:
            planned.append(safe("failed_records.json"))
        else:
            planned.extend(
                safe(f"{stems[p]}_failed_records.json") for p in config.input_paths
            )

    if config.merge:
        planned.append(safe("merged.ris"))
        if config.clean:
            planned.append(safe("merged.clean.ris"))
        if config.enrich:
            planned.append(safe("merged.enriched.ris"))
        if config.export_excel:
            planned.append(safe(f"merged{suffix}.xlsx"))
    else:
        for p in config.input_paths:
            stem = stems[p]
            if detect_format(p) != "RIS":
                planned.append(safe(f"{stem}.ris"))
            if config.clean:
                planned.append(safe(f"{stem}.clean.ris"))
            if config.enrich:
                planned.append(safe(f"{stem}.enriched.ris"))
            if config.export_excel:
                planned.append(safe(f"{stem}{suffix}.xlsx"))

    return list(dict.fromkeys(planned))


def run_workflow(
    config: WorkflowConfig,
    on_stage: Callable[[str, str], None] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    on_log: Callable[[str, str], None] | None = None,
    cancel_event: Any | None = None,
) -> WorkflowResult:
    """Execute the complete RisForge workflow across selected files.

    ``on_progress`` always receives (done, 1000): one overall progress scale,
    shared by every stage, so the bar never jumps backwards.
    """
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

    def _stage(name: str, msg: str) -> None:
        if on_stage:
            on_stage(name, msg)

    def _progress(fraction: float) -> None:
        if on_progress:
            on_progress(int(max(0.0, min(1.0, fraction)) * 1000), 1000)

    def _cancelled() -> bool:
        return _is_cancelled(cancel_event)

    out_dir = config.output_dir.expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    input_paths = [Path(p).expanduser() for p in config.input_paths]
    resolved_inputs = {p.resolve() for p in input_paths}
    stems = resolve_output_stems(input_paths)
    suffix = _stage_suffix(config)

    def safe(name: str) -> Path:
        return make_safe_output_path(out_dir / name, resolved_inputs)

    output_files: list[Path] = []
    excel_files: list[Path] = []
    report_files: list[Path] = []
    conversion_reports: list[FileConversionReport] = []
    file_failures: list[tuple[str, str]] = []

    counts = {
        "parsed": 0,
        "converted": 0,
        "merged": 0,
        "cleaned": 0,
        "enriched": 0,
        "failed": 0,
        "skipped": 0,
        "warnings": 0,
        "malformed": 0,
        "exported": 0,
    }

    shared_session = build_cached_session(config.cache_name) if config.enrich else None

    def _load(path: Path) -> list[RisRecord]:
        """Read one input file as RIS records, converting other formats."""
        fmt = detect_format(path)
        if fmt in ("NBIB", "Plain Text"):
            _log("INFO", f"Converting {path.name} ({fmt}) to RIS...")
            records, report = _convert_input_file(path)
            conversion_reports.append(report)
            counts["converted"] += report.converted_records
            counts["skipped"] += report.skipped_records
            counts["warnings"] += report.warnings_count
            return records

        _log("INFO", f"Reading {path.name}...")
        records, errors = parse_ris_records(path)
        counts["parsed"] += len(records)
        counts["malformed"] += len(errors)
        return records

    def _enrich(
        source: Path,
        target: Path,
        fail_report: Path,
        progress: Callable[[int, int], None],
    ) -> bool:
        """Enrich one RIS file. Returns False if the user cancelled."""
        enricher = RisEnricher(email=config.email, session=shared_session)
        stats = enricher.enrich_file(
            input_path=source,
            output_path=target,
            fail_report_path=fail_report,
            request_delay_seconds=config.request_delay,
            progress_callback=progress,
            cancel_event=cancel_event,
        )
        if stats.get("cancelled"):
            return False

        counts["enriched"] += stats.get("enriched", 0)
        counts["failed"] += stats.get("failed", 0)
        output_files.append(target)
        if enricher.failed_records and fail_report.exists():
            report_files.append(fail_report)
        return True

    def _export(source: Path, target: Path) -> None:
        _stage("export", f"Creating Excel table {target.name}...")
        counts["exported"] += export_ris_to_xlsx(source, target)
        excel_files.append(target)
        _log("INFO", f"Created Excel table {target.name}")

    if config.merge:
        all_records: list[RisRecord] = []
        read_share = 0.4 if config.enrich else 1.0

        for index, path in enumerate(input_paths, start=1):
            if _cancelled():
                break
            _stage("convert", f"Reading {path.name} ({index}/{len(input_paths)})")
            try:
                all_records.extend(_load(path))
            except Exception as err:  # noqa: BLE001
                _log("ERROR", f"Could not read {path.name}: {err}")
                file_failures.append((str(path), str(err)))
            _progress(read_share * index / len(input_paths))

        if file_failures and len(file_failures) == len(input_paths):
            raise RisForgeError(
                "None of the selected files could be read:\n"
                + "\n".join(f"- {Path(p).name}: {e}" for p, e in file_failures)
            )

        if not _cancelled():
            merged = safe("merged.ris")
            write_ris_records(all_records, merged)
            output_files.append(merged)
            counts["merged"] = len(all_records)
            _log("INFO", f"Merged {len(all_records)} records into {merged.name}")
            current = merged

            if config.clean and not _cancelled():
                _stage("clean", "Removing duplicates and tidying records...")
                clean_target = safe("merged.clean.ris")
                cleaned, errs = clean_ris_file(current, clean_target)
                counts["cleaned"] = len(cleaned)
                counts["malformed"] += len(errs)
                output_files.append(clean_target)
                _log(
                    "INFO", f"Kept {len(cleaned)} unique records in {clean_target.name}"
                )
                current = clean_target

            if config.enrich and not _cancelled():
                _stage("enrich", "Filling in missing details from online sources...")
                enrich_target = safe("merged.enriched.ris")
                if _enrich(
                    current,
                    enrich_target,
                    safe("failed_records.json"),
                    lambda cur, tot: _progress(
                        read_share + (1 - read_share) * cur / tot
                    ),
                ):
                    current = enrich_target
                    _log(
                        "INFO",
                        f"Enrichment done: {counts['enriched']} updated, "
                        f"{counts['failed']} not found online",
                    )

            if config.export_excel and not _cancelled():
                _export(current, safe(f"merged{suffix}.xlsx"))
    else:
        if (
            not config.clean
            and not config.enrich
            and not config.export_excel
            and all(detect_format(p) == "RIS" for p in input_paths)
        ):
            _log("WARNING", "Nothing to do: only RIS files and no actions chosen.")

        total = len(input_paths)

        for file_idx, path in enumerate(input_paths, start=1):
            if _cancelled():
                break

            stem = stems[path]
            label = f"{path.name} ({file_idx}/{total})"

            try:
                current: Path = path
                if detect_format(path) != "RIS":
                    _stage("convert", f"Converting {label}")
                    conv_target = safe(f"{stem}.ris")
                    write_ris_records(_load(path), conv_target)
                    output_files.append(conv_target)
                    current = conv_target
                else:
                    _stage("convert", f"Reading {label}")
                    _load(path)  # counts records and damaged entries

                if config.clean:
                    _stage("clean", f"Tidying {label}")
                    clean_target = safe(f"{stem}.clean.ris")
                    cleaned, errs = clean_ris_file(current, clean_target)
                    counts["cleaned"] += len(cleaned)
                    counts["malformed"] += len(errs)
                    output_files.append(clean_target)
                    current = clean_target

                if config.enrich:
                    _stage("enrich", f"Filling in details for {label}")
                    enrich_target = safe(f"{stem}.enriched.ris")
                    done = _enrich(
                        current,
                        enrich_target,
                        safe(f"{stem}_failed_records.json"),
                        lambda cur, tot, i=file_idx: _progress(
                            (i - 1 + 0.2 + 0.8 * cur / tot) / total
                        ),
                    )
                    if not done:
                        break
                    current = enrich_target

                if config.export_excel:
                    _export(current, safe(f"{stem}{suffix}.xlsx"))

            except Exception as err:  # noqa: BLE001
                _log("ERROR", f"Could not process {path.name}: {err}")
                file_failures.append((str(path), str(err)))

            _progress(file_idx / total)

    conversion_report_path: Path | None = None
    if conversion_reports:
        conversion_report_path = safe("conversion_report.json")
        ConversionReport.from_file_reports(conversion_reports).write_json(
            conversion_report_path
        )
        report_files.insert(0, conversion_report_path)

    run_report_path = safe("run_report.json")
    was_cancelled = _cancelled()

    run_summary: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "cancelled": was_cancelled,
        "selected_input_files": [str(p) for p in input_paths],
        "detected_formats": {str(p): detect_format(p) for p in input_paths},
        "selected_operations": {
            "merge": config.merge,
            "clean": config.clean,
            "enrich": config.enrich,
            "export_excel": config.export_excel,
        },
        "output_directory": str(out_dir),
        "generated_output_files": [str(p) for p in output_files],
        "generated_excel_files": [str(p) for p in excel_files],
        "report_files": [str(p) for p in report_files] + [str(run_report_path)],
        "number_of_records_parsed": counts["parsed"],
        "number_of_records_converted": counts["converted"],
        "number_of_records_merged": counts["merged"],
        "number_of_records_cleaned": counts["cleaned"],
        "number_of_records_enriched": counts["enriched"],
        "number_of_records_exported": counts["exported"],
        "number_of_warnings": counts["warnings"],
        "number_of_skipped_records": counts["skipped"],
        "number_of_failed_records": counts["failed"],
        "malformed_ris_blocks": counts["malformed"],
        "file_failures": file_failures,
    }

    atomic_write_text(
        run_report_path, json.dumps(run_summary, indent=2, ensure_ascii=False)
    )
    report_files.append(run_report_path)

    return WorkflowResult(
        output_files=output_files,
        report_files=report_files,
        input_file_count=len(input_paths),
        records_parsed=counts["parsed"],
        records_converted=counts["converted"],
        records_merged=counts["merged"],
        records_cleaned=counts["cleaned"],
        records_enriched=counts["enriched"],
        records_failed=counts["failed"],
        records_skipped=counts["skipped"],
        warnings_count=counts["warnings"],
        malformed_blocks=counts["malformed"],
        file_failures=file_failures,
        run_report_path=run_report_path,
        conversion_report_path=conversion_report_path,
        failed_records_report_path=next(
            (p for p in report_files if "failed" in p.name), None
        ),
        excel_files=excel_files,
        records_exported=counts["exported"],
        cancelled=was_cancelled,
    )
