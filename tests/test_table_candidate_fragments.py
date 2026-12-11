import json

import pytest

from backend import table_candidate_fragments
from test_api import client


def candidate(table_candidate_id, page, rows, *, columns=None, relationship=None):
    return {
        "candidate_id": table_candidate_id.split("-", 1)[0],
        "table_candidate_id": table_candidate_id,
        "page": page,
        "caption": f"Table 4 on page {page}",
        "row_count": len(rows),
        "column_count": columns if columns is not None else len(rows[0]),
        "docling": {
            "rows": rows,
            "page_bbox": {"l": 10, "t": 100, "r": 200, "b": 20},
            "caption_bbox": {"l": 10, "t": 120, "r": 180, "b": 105},
            "fragment_relationships": [relationship] if relationship else [],
        },
    }


def dataset_with(source, target):
    return {"candidates": [source, target]}


def test_exact_row_subset_uses_occurrence_counts_and_recommends_target_only():
    source = candidate(
        "C01-D-P001-T01",
        1,
        [["Sample", "UTS"], ["A", "900"], ["B", "850"], ["B", "850"]],
        relationship={
            "type": "row_subset_of",
            "target_candidate_id": "C01-D-P002-T01",
            "row_overlap": 1.0,
        },
    )
    target = candidate(
        "C01-D-P002-T01",
        2,
        [["Sample", "UTS"], ["A", "900"], ["B", "850"], ["B", "850"], ["C", "800"]],
    )

    result = table_candidate_fragments.build(dataset_with(source, target))
    group = result["groups"][0]
    comparison = group["comparison"]

    assert comparison["source_is_exact_row_subset"] is True
    assert comparison["source_body_occurrences_found_in_target"] == 3
    assert comparison["source_body_occurrences_total"] == 3
    assert comparison["missing_source_body_rows"] == []
    assert comparison["target_only_body_rows"] == [5]
    assert comparison["repeated_source_body_rows"] == ["b | 850"]
    assert comparison["recommended_primary_candidate_id"] == "C01-D-P002-T01"
    assert comparison["suggested_next_action_not_scientific_approval"] == (
        "use_target_keep_fragment_evidence"
    )
    assert "No merge is applied" in group["notice"]


def test_repeated_source_row_missing_from_target_prevents_subset_recommendation():
    source = candidate(
        "C01-D-P001-T01",
        1,
        [["Sample", "UTS"], ["A", "900"], ["A", "900"], ["B", "850"]],
        relationship={
            "type": "row_subset_of",
            "target_candidate_id": "C01-D-P002-T01",
            "row_overlap": 1.0,
        },
    )
    target = candidate(
        "C01-D-P002-T01",
        2,
        [["Sample", "UTS"], ["A", "900"], ["B", "850"]],
    )

    comparison = table_candidate_fragments.build(
        dataset_with(source, target)
    )["groups"][0]["comparison"]

    assert comparison["source_is_exact_row_subset"] is False
    assert comparison["source_body_occurrences_found_in_target"] == 2
    assert comparison["source_body_occurrences_total"] == 3
    assert comparison["missing_source_body_rows"] == [3]
    assert comparison["recommended_primary_candidate_id"] is None


def test_blank_assigned_source_page_rejects_false_fragment_relationship(monkeypatch):
    source = candidate(
        "C01-D-P001-T01",
        1,
        [["Sample", "UTS"], ["A", "900"]],
        relationship={
            "type": "row_subset_of",
            "target_candidate_id": "C01-D-P002-T01",
        },
    )
    target = candidate(
        "C01-D-P002-T01",
        2,
        [["Sample", "UTS"], ["A", "900"], ["B", "850"]],
    )

    def region_evidence(item):
        if item["page"] == 1:
            return {"available": True, "ink_fraction": 0.0, "has_content": False}
        return {"available": True, "ink_fraction": 0.12, "has_content": True}

    monkeypatch.setattr(
        table_candidate_fragments, "_source_region_evidence", region_evidence
    )
    comparison = table_candidate_fragments.build(
        dataset_with(source, target)
    )["groups"][0]["comparison"]

    assert comparison["source_page_region_has_content"] is False
    assert comparison["source_is_exact_row_subset"] is False
    assert comparison["recommended_primary_candidate_id"] is None
    assert comparison["suggested_next_action_not_scientific_approval"] == (
        "reject_false_fragment_relationship"
    )


def test_mismatched_headers_or_columns_require_manual_merge_review():
    source = candidate(
        "C01-D-P001-T01",
        1,
        [["Sample", "UTS"], ["A", "900"]],
        relationship={
            "type": "row_subset_of",
            "target_candidate_id": "C01-D-P002-T01",
        },
    )
    target = candidate(
        "C01-D-P002-T01",
        2,
        [["Specimen", "Strength", "El"], ["A", "900", "10"]],
        columns=3,
    )

    comparison = table_candidate_fragments.build(
        dataset_with(source, target)
    )["groups"][0]["comparison"]

    assert comparison["headers_match"] is False
    assert comparison["column_counts_match"] is False
    assert comparison["source_is_exact_row_subset"] is False
    assert comparison["suggested_next_action_not_scientific_approval"] == (
        "manual_merge_required"
    )


def test_missing_target_is_reported_without_partial_group():
    source = candidate(
        "C01-D-P001-T01",
        1,
        [["Sample", "UTS"], ["A", "900"]],
        relationship={"type": "row_subset_of", "target_candidate_id": "C01-D-P009-T01"},
    )

    result = table_candidate_fragments.build({"candidates": [source]})

    assert result["groups"] == []
    assert result["summary"]["unresolved_relationships"] == 1
    assert result["unresolved_relationships"][0]["target_candidate_id"] == (
        "C01-D-P009-T01"
    )


def test_fragment_review_is_append_only_and_binds_comparison_hash(tmp_path):
    source = candidate(
        "C01-D-P001-T01",
        1,
        [["Sample", "UTS"], ["A", "900"]],
        relationship={
            "type": "row_subset_of",
            "target_candidate_id": "C01-D-P002-T01",
        },
    )
    target = candidate(
        "C01-D-P002-T01",
        2,
        [["Sample", "UTS"], ["A", "900"], ["B", "850"]],
    )
    group = table_candidate_fragments.build(dataset_with(source, target))["groups"][0]
    request = table_candidate_fragments.FragmentReviewRequest(
        expected_comparison_hash=group["comparison_hash"],
        decision="use_target_keep_fragment_evidence",
        note="Both source pages checked; the target contains the complete table body.",
    )

    first = table_candidate_fragments.record(tmp_path, group, request)
    second = table_candidate_fragments.record(tmp_path, group, request)
    payload = json.loads(
        (tmp_path / f"{group['group_id']}.json").read_text(encoding="utf-8")
    )

    assert first["review_id"] != second["review_id"]
    assert len(payload["history"]) == 2
    assert payload["current"]["scope"] == (
        "fragment_parser_review_not_scientific_value_approval"
    )
    with pytest.raises(ValueError, match="changed"):
        table_candidate_fragments.record(
            tmp_path,
            group,
            request.model_copy(update={"expected_comparison_hash": "0" * 64}),
        )


def write_fragment_candidates(root, baseline):
    root.mkdir(parents=True)
    baseline.mkdir(parents=True)
    pdf = root / "source.pdf"
    pdf.write_bytes(b"not-read-by-api-tests")
    payload = {
        "schema": "tifigure-local-table-candidates/2",
        "candidate_id": "C01",
        "pdf": str(pdf),
        "tables": [
            {
                "table_candidate_id": "C01-D-P001-T01",
                "page": 1,
                "table_number": 4,
                "row_count": 2,
                "column_count": 2,
                "rows": [["Sample", "UTS"], ["A", "900"]],
                "caption": "Table 4. Tensile properties",
                "integrity_flags": ["same_table_number_multiple_pages"],
                "extraction_method": "docling_tableformer_fast",
                "cells": [],
                "fragment_relationships": [{
                    "type": "row_subset_of",
                    "target_candidate_id": "C01-D-P002-T01",
                    "row_overlap": 1.0,
                }],
            },
            {
                "table_candidate_id": "C01-D-P002-T01",
                "page": 2,
                "table_number": 4,
                "row_count": 3,
                "column_count": 2,
                "rows": [["Sample", "UTS"], ["A", "900"], ["B", "850"]],
                "caption": "Table 4. Tensile properties (continued)",
                "integrity_flags": ["same_table_number_multiple_pages"],
                "extraction_method": "docling_tableformer_fast",
                "cells": [],
            },
        ],
    }
    (root / "C01_tables.json").write_text(json.dumps(payload), encoding="utf-8")


def test_fragment_and_manual_entry_api_attach_to_candidate_detail(
    tmp_path, monkeypatch, client
):
    import backend.app as server

    root, baseline = tmp_path / "normalized", tmp_path / "baseline"
    write_fragment_candidates(root, baseline)
    monkeypatch.setattr(server, "TABLE_CANDIDATE_ROOT", root)
    monkeypatch.setattr(server, "TABLE_CANDIDATE_BASELINE_ROOT", baseline)
    monkeypatch.setattr(server, "TABLE_CANDIDATE_REVIEW_ROOT", tmp_path / "candidate-reviews")
    monkeypatch.setattr(server, "TABLE_FRAGMENT_REVIEW_ROOT", tmp_path / "fragment-reviews")
    monkeypatch.setattr(server, "TABLE_MANUAL_ENTRY_ROOT", tmp_path / "manual-entries")

    listing = client.get("/api/table-fragments")
    assert listing.status_code == 200, listing.text
    fragment_listing = listing.json()
    assert fragment_listing["summary"]["groups"] == 1
    assert fragment_listing["summary"]["reviewed_groups"] == 0
    group_id = fragment_listing["groups"][0]["group_id"]

    detail = client.get("/api/table-candidates/C01-D-P001-T01")
    assert detail.status_code == 200, detail.text
    candidate_body = detail.json()
    fragment = candidate_body["fragment_group"]
    assert fragment["group_id"] == group_id
    assert candidate_body["manual_entry"] is None

    fragment_review = client.post(f"/api/table-fragments/{group_id}/review", json={
        "expected_comparison_hash": fragment["comparison_hash"],
        "decision": "use_target_keep_fragment_evidence",
        "note": "Both pages checked; keep the smaller page as supporting evidence.",
    })
    assert fragment_review.status_code == 200, fragment_review.text
    assert client.get(f"/api/table-fragments/{group_id}").json()["review"][
        "decision"
    ] == "use_target_keep_fragment_evidence"

    manual = client.post("/api/table-candidates/C01-D-P002-T01/manual-entry", json={
        "expected_comparison_hash": client.get(
            "/api/table-candidates/C01-D-P002-T01"
        ).json()["comparison_hash"],
        "expected_draft_hash": None,
        "status": "draft",
        "columns": [
            {"label": "Sample", "unit": ""},
            {"label": "UTS", "unit": "MPa"},
        ],
        "rows": [["A", "900"], ["B", "850"]],
        "note": "Typed from the source page as a draft structure.",
    })
    assert manual.status_code == 200, manual.text
    assert manual.json()["manual_entry"]["revision"] == 1
    assert client.get("/api/table-candidates/C01-D-P002-T01").json()[
        "manual_entry"
    ]["status"] == "draft"
