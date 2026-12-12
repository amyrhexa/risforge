from __future__ import annotations

from pathlib import Path

import pytest

from risforge import pipeline as pipeline_module
from risforge.enrichment import RisEnricher
from risforge.pipeline import (
    WorkflowConfig,
    detect_format,
    make_safe_output_path,
    resolve_output_stems,
    run_workflow,
    scan_directory_for_inputs,
)
from tests.conftest import MockSession
from tests.test_enrichment import (
    CROSSREF_PAYLOAD,
    OPENALEX_PAYLOAD,
    SEMANTIC_SCHOLAR_PAYLOAD,
    UNPAYWALL_PAYLOAD,
)


@pytest.fixture(autouse=True)
def _isolate_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def _setup_mock_pipeline(monkeypatch) -> None:
    session = MockSession(
        {
            "api.crossref.org/works/10": CROSSREF_PAYLOAD,
            "api.openalex.org": OPENALEX_PAYLOAD,
            "api.semanticscholar.org": SEMANTIC_SCHOLAR_PAYLOAD,
            "api.unpaywall.org": UNPAYWALL_PAYLOAD,
        }
    )

    def _mock_factory(email: str, **_kwargs) -> RisEnricher:
        return RisEnricher(email=email, session=session)

    monkeypatch.setattr(pipeline_module, "RisEnricher", _mock_factory)


def test_detect_format() -> None:
    assert detect_format(Path("paper.ris")) == "RIS"
    assert detect_format(Path("data.nbib")) == "NBIB"
    assert detect_format(Path("sample.pubmed")) == "NBIB"
    assert detect_format(Path("citations.txt")) == "Plain Text"
    assert detect_format(Path("other.csv")) == "Unknown"


def test_scan_directory_for_inputs(tmp_path) -> None:
    (tmp_path / "normal.ris").write_text("TY  - JOUR\nER  -\n", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "inner.nbib").write_text("PMID- 1\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "ignored.ris").write_text(
        "TY  - JOUR\nER  -\n", encoding="utf-8"
    )

    out_dir = tmp_path / "risforge-output"
    out_dir.mkdir()
    (out_dir / "output_file.ris").write_text("TY  - JOUR\nER  -\n", encoding="utf-8")

    found = scan_directory_for_inputs(tmp_path, known_output_dirs=[out_dir])
    names = [p.name for p in found]
    assert "normal.ris" in names
    assert "inner.nbib" in names
    assert "ignored.ris" not in names
    assert "output_file.ris" not in names


def test_resolve_output_stems_uniqueness() -> None:
    path_a = Path("/folder1/subA/citations.ris")
    path_b = Path("/folder2/subB/citations.ris")
    stems = resolve_output_stems([path_a, path_b])

    assert stems[path_a] != stems[path_b]
    assert "citations" in stems[path_a]


def test_make_safe_output_path_prevents_input_overwrite(tmp_path) -> None:
    in_file = tmp_path / "paper.ris"
    in_file.write_text("content", encoding="utf-8")
    resolved_inputs = {in_file.resolve()}

    safe = make_safe_output_path(in_file, resolved_inputs)
    assert safe.resolve() != in_file.resolve()
    assert safe.name.startswith("paper_out")


def test_run_workflow_malformed_batch_continuation(tmp_path, monkeypatch) -> None:
    good_file = tmp_path / "good.ris"
    bad_file = tmp_path / "bad.ris"
    good_file.write_text("TY  - JOUR\nTI  - Good Paper\nER  -\n", encoding="utf-8")
    bad_file.write_bytes(b"\xff\xfe\x00\x01")  # unreadable / malformed

    out_dir = tmp_path / "out"
    config = WorkflowConfig(
        input_paths=[good_file, bad_file],
        output_dir=out_dir,
        merge=True,
        clean=True,
        enrich=False,
    )
    result = run_workflow(config)
    assert result.input_file_count == 2
    assert len(result.file_failures) == 1
    assert (out_dir / "merged.ris").exists()


def test_workflow_exports_excel_after_clean(tmp_path) -> None:
    from risforge import plan_workflow_outputs

    src = Path(__file__).parent / "sample.ris"
    config = WorkflowConfig(
        input_paths=[src],
        output_dir=tmp_path / "out",
        merge=True,
        clean=True,
        export_excel=True,
    )
    planned = plan_workflow_outputs(config)
    result = run_workflow(config)

    assert tmp_path / "out" / "merged.clean.xlsx" in planned
    assert result.records_exported == 3
    assert [p.name for p in result.excel_files] == ["merged.clean.xlsx"]
    assert (tmp_path / "out" / "merged.clean.xlsx").exists()


def test_export_only_on_ris_without_other_steps(tmp_path) -> None:
    src = Path(__file__).parent / "sample.ris"
    result = run_workflow(
        WorkflowConfig(input_paths=[src], output_dir=tmp_path, export_excel=True)
    )
    assert (tmp_path / "sample.xlsx").exists()
    assert result.records_exported == 5


def test_all_inputs_unreadable_raises(tmp_path) -> None:
    from risforge import RisForgeError

    bad = tmp_path / "bad.ris"
    bad.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(RisForgeError):
        run_workflow(
            WorkflowConfig(input_paths=[bad], output_dir=tmp_path / "o", merge=True)
        )
    assert not (tmp_path / "o" / "merged.ris").exists()


def test_cancelled_enrichment_writes_no_partial_file(tmp_path, monkeypatch) -> None:
    import threading

    _setup_mock_pipeline(monkeypatch)
    event = threading.Event()
    event.set()
    src = Path(__file__).parent / "sample.ris"
    result = run_workflow(
        WorkflowConfig(
            input_paths=[src], output_dir=tmp_path, enrich=True, email="a@b.org"
        ),
        cancel_event=event,
    )
    assert result.cancelled
    assert not list(tmp_path.glob("*.enriched.ris"))


def test_progress_never_goes_backwards(tmp_path, monkeypatch) -> None:
    _setup_mock_pipeline(monkeypatch)
    seen: list[int] = []
    src = Path(__file__).parent / "sample.ris"
    run_workflow(
        WorkflowConfig(
            input_paths=[src, src],
            output_dir=tmp_path,
            merge=True,
            clean=True,
            enrich=True,
            email="a@b.org",
            request_delay=0,
        ),
        on_progress=lambda cur, tot: seen.append(cur),
    )
    assert seen == sorted(seen) and seen[-1] == 1000


def test_scan_skips_known_output_dir(tmp_path) -> None:
    out = tmp_path / "risforge-output"
    out.mkdir()
    (out / "old.ris").write_text("TY  - JOUR\nER  -\n", encoding="utf-8")
    (tmp_path / "keep.ris").write_text("TY  - JOUR\nER  -\n", encoding="utf-8")
    names = [p.name for p in scan_directory_for_inputs(tmp_path, [out])]
    assert names == ["keep.ris"]
