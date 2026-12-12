from __future__ import annotations

from risforge.enrichment import RisEnricher
from tests.conftest import MockSession

CROSSREF_PAYLOAD = {
    "message": {
        "title": ["Deep Learning For Diffusion MRI"],
        "author": [{"family": "Smith", "given": "John"}],
        "container-title": ["NeuroImage"],
        "publisher": "Elsevier",
        "issued": {"date-parts": [[2021]]},
        "volume": "230",
        "issue": "4",
        "page": "117-129",
        "ISSN": ["1053-8119"],
    }
}
OPENALEX_PAYLOAD = {
    "id": "https://openalex.org/W123",
    "concepts": [{"level": 0, "display_name": "Neuroscience"}],
    "open_access": {"oa_url": "https://example.org/paper.pdf"},
}
SEMANTIC_SCHOLAR_PAYLOAD = {"abstract": "Abstract from Semantic Scholar."}
UNPAYWALL_PAYLOAD = {"best_oa_location": {"url_for_pdf": "https://example.org/oa.pdf"}}


def _make_mock_enricher() -> RisEnricher:
    session = MockSession(
        {
            "api.crossref.org/works/10": CROSSREF_PAYLOAD,
            "api.openalex.org": OPENALEX_PAYLOAD,
            "api.semanticscholar.org": SEMANTIC_SCHOLAR_PAYLOAD,
            "api.unpaywall.org": UNPAYWALL_PAYLOAD,
        }
    )
    return RisEnricher(email="researcher@test.org", session=session)


class TestRisEnricher:
    def test_extract_doi(self) -> None:
        enricher = _make_mock_enricher()
        assert (
            enricher.extract_doi({"doi": "10.1016/j.test.2021"})
            == "10.1016/j.test.2021"
        )
        assert (
            enricher.extract_doi({"urls": ["https://doi.org/10.1016/j.url.2021"]})
            == "10.1016/j.url.2021"
        )
        assert enricher.extract_doi({}) is None

    def test_enrich_record_does_not_overwrite_existing_fields(self) -> None:
        enricher = _make_mock_enricher()
        record = {
            "doi": "10.1016/j.test.2021",
            "title": "Existing Title",
        }
        enriched = enricher.enrich_record(record)

        assert enriched["title"] == "Existing Title"
        assert enriched["secondary_title"] == "NeuroImage"
        assert enriched["abstract"] == "Abstract from Semantic Scholar."

    def test_enrich_file_produces_output(self, tmp_path) -> None:
        in_path = tmp_path / "in.ris"
        out_path = tmp_path / "out.ris"
        in_path.write_text(
            "TY  - JOUR\nDO  - 10.1016/j.test.2021\nER  -\n", encoding="utf-8"
        )

        enricher = _make_mock_enricher()
        stats = enricher.enrich_file(in_path, out_path)

        assert out_path.exists()
        assert stats["processed"] == 1
        assert stats["enriched"] == 1


def test_user_agent_uses_package_version() -> None:
    from risforge import __version__

    enricher = _make_mock_enricher()
    assert f"risforge/{__version__} " in enricher.session.headers["User-Agent"]


def test_enrich_file_propagates_read_errors(tmp_path) -> None:
    import pytest

    bad = tmp_path / "bad.ris"
    bad.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(ValueError):
        _make_mock_enricher().enrich_file(bad, tmp_path / "o.ris")


def test_title_similarity_ignores_punctuation_and_case() -> None:
    assert (
        _make_mock_enricher().string_similarity(
            "Deep-Learning: MRI!", "deep learning mri"
        )
        == 1.0
    )
