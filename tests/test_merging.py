from __future__ import annotations

import pytest
import rispy

from risforge.merging import MergeResult, merge_ris_files


class TestMergeRisFiles:
    def test_merge_two_files_sums_records(self, sample_ris_path, tmp_path) -> None:
        output_path = tmp_path / "merged.ris"
        result = merge_ris_files([sample_ris_path, sample_ris_path], output_path)

        assert isinstance(result, MergeResult)
        assert result.input_file_count == 2
        assert result.record_count == 10
        assert output_path.exists()

    def test_does_not_deduplicate(self, sample_ris_path, tmp_path) -> None:
        output_path = tmp_path / "merged.ris"
        merge_ris_files([sample_ris_path, sample_ris_path], output_path)

        with open(output_path, encoding="utf-8") as file:
            records = list(rispy.load(file))
        assert len(records) == 10

    def test_merges_multi_source_and_skips_malformed_block(
        self, multi_source_paths, tmp_path
    ) -> None:
        output_path = tmp_path / "merged.ris"
        result = merge_ris_files(multi_source_paths, output_path)

        assert result.input_file_count == 3
        assert result.record_count == 6
        assert len(result.errors) == 1

    def test_missing_input_raises_file_not_found(self, tmp_path) -> None:
        with pytest.raises(FileNotFoundError):
            merge_ris_files([tmp_path / "does_not_exist.ris"], tmp_path / "out.ris")

    def test_empty_list_raises_value_error(self, tmp_path) -> None:
        with pytest.raises(ValueError):
            merge_ris_files([], tmp_path / "out.ris")
