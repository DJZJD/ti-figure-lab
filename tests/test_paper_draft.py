import json
from pathlib import Path

import pytest
from test_api import client

from backend.paper_draft import build_draft_master


def job_state():
    return {
        "id": "a" * 32,
        "paper": "P_TEST",
        "filename": "P_TEST.pdf",
        "revision": 4,
        "status": "awaiting_review",
        "pdf_sha256": "b" * 64,
        "request_hash": "c" * 64,
        "pipeline": "paper-intake-reported-values/0.1",
        "records": [
            {
                "id": "record-0001",
                "kind": "property",
                "quantity": "tensile_strength",
                "definition": "Reported tensile strength",
                "sample_label": "WQ",
                "conditions": "900 C for 1 h, water quenched",
                "value": 987,
                "raw_value": "987 ± 3",
                "unit": "MPa",
                "page": 3,
                "locator": "Table 1",
                "evidence_quote": "WQ 987 ± 3 MPa",
                "checks": [],
                "notes": "Pending sample check.",
                "review_status": "needs_review",
                "review": None,
            },
            {
                "id": "record-0002",
                "kind": "property",
                "quantity": "fracture_toughness",
                "definition": "Plane-strain fracture toughness",
                "sample_label": "WQ",
                "conditions": "900 C for 1 h, water quenched",
                "value": 57.7,
                "raw_value": "57.7",
                "unit": "MPa*m^0.5",
                "page": 5,
                "locator": "Table 3",
                "evidence_quote": "KIC 57.7 MPa*m^0.5",
                "checks": ["ASTM E399 validity needs review."],
                "notes": "CT specimen.",
                "review_status": "accepted",
                "review": {
                    "corrected_value": 58.0,
                    "corrected_unit": "MPa*m^0.5",
                    "corrected_sample_label": "WQ-reviewed",
                    "reviewer": "tester",
                    "note": "Checked table.",
                },
            },
            {
                "id": "record-0003",
                "kind": "microstructure",
                "quantity": "primary_alpha_fraction",
                "definition": "Primary alpha area fraction",
                "sample_label": "AC",
                "conditions": "900 C for 1 h, air cooled",
                "value": 42.1,
                "raw_value": "42.1",
                "unit": "%",
                "page": 4,
                "locator": "Table 2",
                "evidence_quote": "Primary alpha fraction 42.1%",
                "checks": [],
                "notes": "Reported value.",
                "review_status": "needs_review",
                "review": None,
            },
        ],
        "deferred_items": [
            {
                "page": 6,
                "locator": "Fig. 9",
                "reason": "EDS is outside current scope.",
            }
        ],
    }


def test_draft_master_retains_pending_records_and_is_not_final():
    draft, diagnostics = build_draft_master(job_state())
    assert diagnostics["conflicts"] == []
    assert draft["master_role"]["role"] == "paper_level_fact_archive_draft"
    assert draft["master_role"]["is_final_master"] is False
    assert draft["master_role"]["is_training_jsonl"] is False
    assert draft["training_data_readiness"]["eligible"] is False
    assert len(draft["samples"]) == 3
    assert len(draft["sample_property_value_records"]) == 2
    assert len(draft["microstructure_quantification_records"]) == 1
    assert draft["samples"][0]["sample_id"].startswith("DRAFT_SAMPLE_")
    assert draft["deferred_or_out_of_scope_items"][0]["reason"].startswith("EDS")


def test_reviewed_values_override_drafts_but_remain_labeled_as_review():
    draft, _ = build_draft_master(job_state())
    reviewed = next(
        record for record in draft["sample_property_value_records"]
        if record["property_name"] == "fracture_toughness"
    )
    assert reviewed["sample_label"] == "WQ-reviewed"
    assert reviewed["value"] == 58.0
    assert reviewed["value_status"] == "human_reviewed"
    assert reviewed["property_category"] == "fracture_toughness"
    samples = {
        record["sample_id"]: record for record in draft["samples"]
    }
    assert reviewed["sample_id"] in samples
    assert samples[reviewed["sample_id"]]["sample_label"] == "WQ-reviewed"


def test_paper_draft_rejects_missing_records():
    with pytest.raises(ValueError):
        build_draft_master({"id": "a" * 32, "paper": "P_TEST", "records": []})


def test_paper_draft_api_exports_real_package(client, monkeypatch):
    pytest.importorskip("openpyxl")
    import backend.app as app

    state = job_state()
    monkeypatch.setattr(app.paper_jobs, "snapshot", lambda root, ident: state)
    monkeypatch.setattr(app.paper_jobs, "busy", lambda value: False)
    response = client.post(f"/api/paper-jobs/{state['id']}/draft-package")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["paper_short_id"] == "P_TEST"
    assert result["sheet_rows"]["property_manual_extraction"] == 2
    assert result["sheet_rows"]["microstructure_quantification"] == 1
    assert result["draft_diagnostics"]["conflicts"] == 0
    assert Path(result["archive"]).is_file()
