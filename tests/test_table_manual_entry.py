import json

import pytest
from pydantic import ValidationError

from backend import table_manual_entry


def candidate():
    return {
        "candidate_id": "C14",
        "table_candidate_id": "C14-P005-T01",
        "comparison_hash": "a" * 64,
        "page": 5,
        "caption": "Table 1. Lamellar width and mechanical properties.",
    }


def request(**updates):
    payload = {
        "expected_comparison_hash": "a" * 64,
        "expected_draft_hash": None,
        "status": "draft",
        "columns": [
            {"label": "Aging temperature", "unit": "°C"},
            {"label": "Ultimate tensile strength", "unit": "MPa"},
        ],
        "rows": [["510", "1365 ± 3"], ["520", "1339 ± 1.7"]],
        "note": "Typed from the source page.",
    }
    payload.update(updates)
    return table_manual_entry.ManualTableRequest(**payload)


def test_manual_table_requires_rectangular_rows():
    with pytest.raises(ValidationError, match="expected 2"):
        request(rows=[["510", "1365", "extra"]])
    with pytest.raises(ValidationError, match="requires a label"):
        request(columns=[{"label": " ", "unit": "MPa"}, {"label": "YS", "unit": "MPa"}])


def test_manual_entry_trims_labels_units_and_cells_before_hashing(tmp_path):
    entry = table_manual_entry.record(
        tmp_path,
        candidate(),
        request(
            columns=[
                {"label": " Aging temperature ", "unit": " °C "},
                {"label": " UTS ", "unit": " MPa "},
            ],
            rows=[[" 510 ", " 1365 ± 3 "]],
        ),
    )

    assert entry["columns"] == [
        {"label": "Aging temperature", "unit": "°C"},
        {"label": "UTS", "unit": "MPa"},
    ]
    assert entry["rows"] == [["510", "1365 ± 3"]]


def test_source_checked_structure_rejects_blank_cells_but_accepts_not_reported():
    with pytest.raises(ValidationError, match="not_reported"):
        request(status="source_checked_structure", rows=[["510", " "]])

    checked = request(
        status="source_checked_structure",
        rows=[["510", "not_reported"]],
    )
    assert checked.rows == [["510", "not_reported"]]


def test_manual_entry_is_append_only_and_requires_current_draft_hash(tmp_path):
    first_request = request()
    first = table_manual_entry.record(tmp_path, candidate(), first_request)

    assert first["revision"] == 1
    assert first["parent_draft_hash"] is None
    assert first["scope"] == (
        "manual_table_structure_not_scientific_value_approval"
    )
    with pytest.raises(ValueError, match="hash is required"):
        table_manual_entry.record(
            tmp_path,
            candidate(),
            request(status="source_checked_structure"),
        )
    with pytest.raises(ValueError, match="Manual table changed"):
        table_manual_entry.record(
            tmp_path,
            candidate(),
            request(expected_draft_hash="0" * 64),
        )

    second_request = request(
        expected_draft_hash=first["draft_hash"],
        status="source_checked_structure",
        note="Every structure cell checked against the original page.",
    )
    second = table_manual_entry.record(tmp_path, candidate(), second_request)
    stored = json.loads(
        (tmp_path / "C14-P005-T01.json").read_text(encoding="utf-8")
    )

    assert second["revision"] == 2
    assert second["parent_draft_hash"] == first["draft_hash"]
    assert len(stored["history"]) == 2
    assert stored["current"]["status"] == "source_checked_structure"
    assert table_manual_entry.load(tmp_path, "C14-P005-T01") == second


def test_manual_entry_binds_candidate_comparison_hash(tmp_path):
    with pytest.raises(ValueError, match="comparison changed"):
        table_manual_entry.record(
            tmp_path,
            candidate(),
            request(expected_comparison_hash="b" * 64),
        )

    first = table_manual_entry.record(tmp_path, candidate(), request())
    changed_candidate = {**candidate(), "comparison_hash": "b" * 64}
    with pytest.raises(ValueError, match="comparison changed"):
        table_manual_entry.record(
            tmp_path,
            changed_candidate,
            request(
                expected_comparison_hash="b" * 64,
                expected_draft_hash=first["draft_hash"],
            ),
        )
