import csv
import json

from backend import table_candidate_audit


REPLACEMENT = "\ufffd"


def candidate(rows, **overrides):
    value = {
        "table_candidate_id": "C01-D-P001-T01",
        "page": 1,
        "table_number": 1,
        "row_count": len(rows),
        "column_count": max((len(row) for row in rows), default=0),
        "rows": rows,
        "cells": [
            {
                "start_row_offset_idx": row_index,
                "start_col_offset_idx": column_index,
                "bbox": {
                    "l": column_index * 10,
                    "t": row_index * 10,
                    "r": column_index * 10 + 5,
                    "b": row_index * 10 + 5,
                },
            }
            for row_index, row in enumerate(rows)
            for column_index, _ in enumerate(row)
        ],
        "integrity_flags": [],
        "merge_role": None,
        "fragment_relationships": [],
    }
    value.update(overrides)
    return value


def test_glyph_suggestions_cover_common_materials_symbols_without_auto_apply():
    audit = table_candidate_audit.candidate_audit(candidate([
        ["Condition", "Property"],
        [f"1005 {REPLACEMENT} C for 2 h", f"0.81 {REPLACEMENT} 0.02"],
        [f"Fracture Toughness /MPa{REPLACEMENT}m 1/2", f"di{REPLACEMENT}erent"],
    ]))
    by_code = {issue["code"]: issue for issue in audit["issues"]}

    assert by_code["degree_symbol"]["suggested_character"] == "\u00b0"
    assert by_code["degree_symbol"]["suggested_text"] == "1005 \u00b0 C for 2 h"
    assert by_code["plus_minus_symbol"]["suggested_character"] == "\u00b1"
    assert by_code["middle_dot"]["suggested_character"] == "\u00b7"
    assert by_code["ff_ligature"]["suggested_character"] == "ff"
    assert by_code["ff_ligature"]["suggested_text"] == "different"
    assert all(issue["auto_applied"] is False for issue in audit["issues"])
    assert all(issue["requires_source_review"] is True for issue in audit["issues"])
    assert by_code["degree_symbol"]["row"] == 1
    assert by_code["degree_symbol"]["column"] == 0
    assert by_code["plus_minus_symbol"]["source_bbox"]["l"] == 10
    assert audit["glyph_repairs_applied"] == 0


def test_unknown_glyph_prevents_full_cell_suggestion_and_keeps_offsets():
    raw = f"{REPLACEMENT}35 993+7 {REPLACEMENT}5"
    audit = table_candidate_audit.candidate_audit(candidate([[raw]]))

    assert audit["risk_level"] == "high"
    assert len(audit["issues"]) == 2
    assert audit["issues"][0]["code"] == "unknown_character"
    assert audit["issues"][0]["character_offset"] == 0
    assert audit["issues"][1]["code"] == "plus_minus_symbol"
    assert audit["issues"][1]["character_offset"] == raw.index(REPLACEMENT, 1)
    assert all(issue["suggested_text"] is None for issue in audit["issues"])


def test_fallback_prose_rows_require_manual_extraction():
    rows = [
        ["Sample", "UTS"],
        ["A", "900"],
        ["Figure 4a shows the room temperature engineering stress strain curves of the alloy"],
        ["B", "850"],
    ]
    audit = table_candidate_audit.candidate_audit(candidate(
        rows,
        table_candidate_id="C14-P005-T01",
        merge_role="pdfplumber_fallback_docling_miss",
        integrity_flags=["docling_missed_table", "pdfplumber_fallback_unverified"],
    ))

    issue = next(item for item in audit["issues"] if item["code"] == "fallback_contains_prose_rows")
    assert audit["risk_level"] == "high"
    assert issue["affected_rows"] == [2]
    assert audit["suggested_next_action_not_scientific_approval"] == "manual_extraction_required"


def test_cross_page_fragments_are_structural_findings_not_glyph_issues():
    audit = table_candidate_audit.candidate_audit(candidate(
        [["Sample", "UTS"], ["A", "900"]],
        integrity_flags=["same_table_number_multiple_pages"],
        fragment_relationships=[{
            "type": "row_subset_of",
            "target_candidate_id": "C13-D-P010-T01",
            "row_overlap": 1.0,
        }],
    ))

    assert audit["risk_level"] == "medium"
    assert [issue["code"] for issue in audit["issues"]] == ["cross_page_fragment"]
    assert audit["suggested_next_action_not_scientific_approval"] == "review_fragments_before_preference"


def test_column_unit_candidates_are_reported_without_becoming_issues():
    audit = table_candidate_audit.candidate_audit(candidate([
        ["Sample", "UTS (MPa)", "Elongation (%)", "KIC (MPa" + chr(0xB7) + "m^1/2)", "Time (min)"],
        ["A", "900", "12", "62", "30"],
    ]))

    assert audit["risk_level"] == "low"
    assert audit["issues"] == []
    assert "MPa" in audit["column_units"]["1"]["unit_candidates"]
    assert "percent" in audit["column_units"]["2"]["unit_candidates"]
    assert "MPa_m_half" in audit["column_units"]["3"]["unit_candidates"]
    assert "minute" in audit["column_units"]["4"]["unit_candidates"]


def test_build_and_write_keep_candidate_and_issue_counts(tmp_path):
    root = tmp_path / "normalized"
    output = tmp_path / "audit"
    root.mkdir()
    payload = {
        "candidate_id": "C01",
        "tables": [
            candidate([[f"1005 {REPLACEMENT} C", "900"]]),
            candidate([["A", "900"]], table_candidate_id="C01-D-P002-T01", page=2),
        ],
    }
    (root / "C01_tables.json").write_text(json.dumps(payload), encoding="utf-8")

    dataset = table_candidate_audit.build(root)
    table_candidate_audit.write(dataset, output)
    stored = json.loads((output / "summary.json").read_text(encoding="utf-8"))

    assert dataset["summary"] == {
        "candidates": 2,
        "candidates_with_findings": 1,
        "high_risk": 0,
        "medium_risk": 1,
        "low_risk": 1,
        "issues": 1,
        "glyph_issues": 1,
        "structural_issues": 0,
    }
    assert stored["summary"] == dataset["summary"]
    with (output / "summary.csv").open(encoding="utf-8-sig", newline="") as stream:
        assert len(list(csv.DictReader(stream))) == 2
    with (output / "issues.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1
    assert rows[0]["issue_code"] == "degree_symbol"
    assert rows[0]["auto_applied"].casefold() == "false"
