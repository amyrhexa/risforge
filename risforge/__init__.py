"""risforge: Desktop application to merge, clean, convert, and enrich citation files."""

from __future__ import annotations

from risforge._version import __version__
from risforge.cleaning import (
    CleanRisWriter,
    clean_ris_file,
    parse_ris_records,
    write_ris_records,
)
from risforge.converters import (
    ConversionRecordResult,
    ConversionReport,
    FileConversionReport,
    convert_nbib_file,
    convert_text_file,
    convert_to_ris,
)
from risforge.enrichment import RisEnricher
from risforge.excel_export import export_records_to_xlsx, export_ris_to_xlsx
from risforge.exceptions import ConversionError, RisForgeError, RisParsingError
from risforge.merging import MergeResult, merge_ris_files
from risforge.pipeline import (
    WorkflowConfig,
    WorkflowResult,
    detect_format,
    make_safe_output_path,
    plan_workflow_outputs,
    resolve_output_stems,
    run_workflow,
    scan_directory_for_inputs,
)

__all__ = [
    "CleanRisWriter",
    "ConversionError",
    "ConversionRecordResult",
    "ConversionReport",
    "FileConversionReport",
    "MergeResult",
    "RisEnricher",
    "RisForgeError",
    "RisParsingError",
    "WorkflowConfig",
    "WorkflowResult",
    "__version__",
    "clean_ris_file",
    "convert_nbib_file",
    "convert_text_file",
    "convert_to_ris",
    "detect_format",
    "export_records_to_xlsx",
    "export_ris_to_xlsx",
    "make_safe_output_path",
    "merge_ris_files",
    "parse_ris_records",
    "plan_workflow_outputs",
    "resolve_output_stems",
    "run_workflow",
    "scan_directory_for_inputs",
    "write_ris_records",
]
