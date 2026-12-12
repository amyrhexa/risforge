from __future__ import annotations

import json

from risforge.converters import (
    convert_nbib_file,
    convert_nbib_text,
    convert_plain_text,
    convert_to_ris,
)


def test_convert_nbib_text() -> None:
    nbib_content = """PMID- 12345678
TI  - An Example Study of Neural Dynamics
FAU - Doe, Jane A
AU  - Doe JA
JT  - Journal of Testing
DP  - 2023 Mar
VI  - 10
IP  - 2
PG  - 100-115
LID - 10.1000/182 [doi]
AB  - A sample abstract.
PT  - Journal Article
"""
    records, reports = convert_nbib_text(nbib_content)

    assert len(records) == 1
    rec = records[0]
    assert rec["title"] == "An Example Study of Neural Dynamics"
    assert rec["authors"] == ["Doe, Jane A"]
    assert rec["doi"] == "10.1000/182"
    assert rec["year"] == "2023"
    assert rec["volume"] == "10"
    assert rec["number"] == "2"
    assert rec["start_page"] == "100"
    assert rec["end_page"] == "115"
    assert reports[0].status == "converted"


def test_convert_nbib_file_with_pmid_own_sequence(sample_nbib_path) -> None:
    records, report = convert_nbib_file(sample_nbib_path)
    assert report.total_records == 2
    assert report.converted_records == 2
    assert len(records) == 2

    first_rec = records[0]
    assert first_rec["title"] == "Machine learning in modern biomedical research."
    assert first_rec["doi"] == "10.1001/jmai.2021.1234"
    assert "https://pubmed.ncbi.nlm.nih.gov/34567890/" in first_rec["urls"]

    second_rec = records[1]
    assert second_rec["title"] == "Functional connectivity in neurological disorders."
    assert second_rec["doi"] == "10.1016/j.braindyn.2022.0042"


def test_convert_nbib_preserves_unknown_tags(tmp_path) -> None:
    nbib_file = tmp_path / "custom.nbib"
    nbib_file.write_text(
        """PMID- 99999
TI  - Testing Tags
FAU - Smith, Alex
CUSTOM_TAG - Important metadata
""",
        encoding="utf-8",
    )

    records, _report = convert_nbib_file(nbib_file)
    assert len(records) == 1
    assert "CUSTOM_TAG: Important metadata" in records[0]["notes"]


def test_convert_plain_text_apa_and_vancouver() -> None:
    text = """Doe, Jane A. (2021). Neural oscillations in cognition. Brain Research, 45, pp. 20-30. https://doi.org/10.1016/j.brain.2021.01

Smith, John. Deep learning in medical imaging. Med Image Anal 2022; 12(4): 101-112. doi:10.1016/j.media.2022.02

Ambiguous unparseable string.
"""
    records, reports = convert_plain_text(text)

    assert len(records) == 2
    assert records[0]["title"] == "Neural oscillations in cognition"
    assert records[0]["doi"] == "10.1016/j.brain.2021.01"
    assert records[1]["title"] == "Deep learning in medical imaging"
    assert records[1]["year"] == "2022"

    assert reports[2].status == "skipped"


def test_convert_to_ris_writes_output_and_report(
    sample_nbib_path, sample_txt_path, tmp_path
) -> None:
    out_ris = tmp_path / "combined.ris"
    rep_file = tmp_path / "conversion_report.json"

    report = convert_to_ris(
        input_paths=[sample_nbib_path, sample_txt_path],
        output_path=out_ris,
        report_path=rep_file,
    )

    assert out_ris.exists()
    assert rep_file.exists()
    assert report.summary["total_input_files"] == 2
    assert report.summary["successful_records"] == 4

    data = json.loads(rep_file.read_text(encoding="utf-8"))
    assert "summary" in data
    assert "files" in data


def test_text_authors_keep_surname_comma_given_form() -> None:
    from risforge.converters import _parse_authors_string

    assert _parse_authors_string("Smith, John A., and Doe, Jane") == [
        "Smith, John A.",
        "Doe, Jane",
    ]
    assert _parse_authors_string("Lee, Sam") == ["Lee, Sam"]
    assert _parse_authors_string("Smith, J., Jones, K.") == ["Smith, J.", "Jones, K."]
