from __future__ import annotations

import pytest

from risforge.cleaning import (
    clean_ris_file,
    count_fields,
    extract_first_author,
    merge_cluster,
    normalize_doi,
    normalize_title,
    parse_ris_records,
)
from risforge.exceptions import RisParsingError


class TestNormalizeTitle:
    def test_lowercases_and_strips_punctuation(self) -> None:
        assert normalize_title("Deep Learning: For dMRI!") == "deep learning for dmri"

    def test_collapses_whitespace(self) -> None:
        assert normalize_title("A   Study   Of   Things") == "a study of things"

    def test_non_string_input_returns_empty(self) -> None:
        assert normalize_title(None) == ""
        assert normalize_title(123) == ""  # type: ignore[arg-type]


class TestNormalizeDoi:
    def test_strips_url_prefix(self) -> None:
        assert (
            normalize_doi("https://doi.org/10.1016/j.foo.2021") == "10.1016/j.foo.2021"
        )

    def test_strips_doi_colon_prefix(self) -> None:
        assert normalize_doi("doi:10.1016/j.foo.2021") == "10.1016/j.foo.2021"

    def test_strips_trailing_punctuation(self) -> None:
        assert normalize_doi("10.1016/j.foo.2021.") == "10.1016/j.foo.2021"

    def test_empty_input(self) -> None:
        assert normalize_doi("") == ""
        assert normalize_doi(None) == ""


class TestExtractFirstAuthor:
    def test_extracts_last_name_and_initials(self) -> None:
        assert extract_first_author(["Smith, John A."]) == "smith ja"

    def test_handles_missing_given_name(self) -> None:
        assert extract_first_author(["Smith"]) == "smith"

    def test_empty_list_returns_empty(self) -> None:
        assert extract_first_author([]) == ""
        assert extract_first_author(None) == ""


class TestCountFields:
    def test_counts_scalars_and_list_items(self) -> None:
        record = {"title": "X", "authors": ["A", "B"], "abstract": ""}
        assert count_fields(record) == 3

    def test_counts_unknown_tags(self) -> None:
        record = {"unknown_tag": {"N1": ["note one"], "N2": []}}
        assert count_fields(record) == 1


class TestMergeCluster:
    def test_single_record_returned_unchanged(self) -> None:
        record = {"title": "Solo"}
        assert merge_cluster([record]) is record

    def test_merges_missing_fields_from_weaker_record(self) -> None:
        best = {"title": "Paper", "authors": ["Smith, J."], "unknown_tag": {}}
        weaker = {"title": "Paper", "abstract": "An abstract.", "unknown_tag": {}}
        merged = merge_cluster([best, weaker])
        assert merged["abstract"] == "An abstract."
        assert merged["authors"] == ["Smith, J."]

    def test_does_not_overwrite_existing_nonempty_field(self) -> None:
        best = {"title": "Paper", "abstract": "Original", "unknown_tag": {}}
        weaker = {"title": "Paper", "abstract": "Different", "unknown_tag": {}}
        merged = merge_cluster([best, weaker])
        assert merged["abstract"] == "Original"


class TestCleanRisFile:
    def test_deduplicates_and_writes_output(self, sample_ris_path, tmp_path) -> None:
        output_path = tmp_path / "clean.ris"
        records, errors = clean_ris_file(sample_ris_path, output_path)

        assert len(records) == 3
        assert errors == []
        assert output_path.exists()
        assert output_path.read_text(encoding="utf-8").strip() != ""

    def test_missing_input_raises(self, tmp_path) -> None:
        with pytest.raises(FileNotFoundError):
            clean_ris_file(tmp_path / "missing.ris", tmp_path / "out.ris")

    def test_utf8_bom_is_stripped_transparently(self, tmp_path) -> None:
        ris_text = "TY  - JOUR\nAU  - Smith, John\nTI  - BOM paper\nER  - \n"
        path = tmp_path / "bom.ris"
        path.write_bytes(b"\xef\xbb\xbf" + ris_text.encode("utf-8"))

        records, errors = parse_ris_records(path)
        assert len(records) == 1
        assert records[0]["title"] == "BOM paper"
        assert errors == []

    def test_non_utf8_bytes_raise_parsing_error(self, tmp_path) -> None:
        path = tmp_path / "bad.ris"
        path.write_bytes(b"\xff\xfe\x00\x01")
        with pytest.raises(RisParsingError):
            parse_ris_records(path)


class TestRegressions:
    def test_author_variants_are_not_listed_twice(self, sample_ris_path, tmp_path):
        records, _ = clean_ris_file(sample_ris_path, tmp_path / "c.ris")
        smith = next(r for r in records if "Tractography" in r["title"])
        assert smith["authors"] == ["Smith, John A."]  # fuller form kept

    def test_keywords_merge_case_insensitively(self) -> None:
        a = {"title": "P", "keywords": ["MRI", "Brain"], "unknown_tag": {}}
        b = {"title": "P", "keywords": ["mri"], "unknown_tag": {}}
        assert merge_cluster([a, b])["keywords"] == ["MRI", "Brain"]

    def test_longer_abstract_replaces_truncated_one(self) -> None:
        a = {"title": "P", "abstract": "Short.", "unknown_tag": {}, "doi": "x"}
        b = {"title": "P", "abstract": "A much longer abstract.", "unknown_tag": {}}
        assert merge_cluster([a, b])["abstract"] == "A much longer abstract."

    def test_same_title_and_author_but_distant_years_are_kept(self, tmp_path) -> None:
        src = tmp_path / "in.ris"
        src.write_text(
            "TY  - JOUR\nAU  - Doe, J.\nTI  - Editorial\nPY  - 2010\nER  -\n\n"
            "TY  - JOUR\nAU  - Doe, J.\nTI  - Editorial\nPY  - 2020\nER  -\n\n"
            "TY  - JOUR\nAU  - Doe, J.\nTI  - Editorial\nPY  - 2021\nER  -\n",
            encoding="utf-8",
        )
        records, _ = clean_ris_file(src, tmp_path / "out.ris")
        assert len(records) == 2  # 2020 and 2021 are treated as the same paper

    def test_first_author_without_comma(self) -> None:
        assert extract_first_author(["John A. Smith"]) == "smith ja"
        assert extract_first_author(["Smith AB"]) == "smith ab"

    def test_doi_trailing_bracket_only_stripped_when_unbalanced(self) -> None:
        assert normalize_doi("(10.1016/j.foo.2021)") == "(10.1016/j.foo.2021)"
        assert normalize_doi("10.1016/j.foo.2021)") == "10.1016/j.foo.2021"
        assert normalize_doi("10.1002/(sici)1234") == "10.1002/(sici)1234"

    def test_hyphenated_titles_match_spaced_titles(self) -> None:
        assert normalize_title("Deep-Learning for MRI") == normalize_title(
            "Deep learning for MRI"
        )

    def test_written_ris_has_no_blank_fields(self, tmp_path) -> None:
        from risforge.cleaning import write_ris_records

        out = tmp_path / "o.ris"
        write_ris_records(
            [{"type_of_reference": "JOUR", "title": "T", "volume": ""}], out
        )
        assert "VL" not in out.read_text(encoding="utf-8")


def test_split_author_trailing_initials_with_dots() -> None:
    from risforge.cleaning import split_author

    assert split_author("Smith J.A.") == ("Smith", "JA")
    assert split_author("Smith, John A.") == ("Smith", "JA")
