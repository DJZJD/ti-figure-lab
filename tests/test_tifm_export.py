import io
import json
import zipfile
from pathlib import Path

import pytest
from test_api import client

from backend.tifm_export import (
    build_workbook_bytes,
    load_workbook_contract,
    workbook_rows,
    write_package,
)
from backend.tifm_schema import load_contract, normalize_master


def export_master():
    return {
        "schema_version": "TiFM_master_self_contained_v0.1",
        "paper_id": "QA_PAPER",
        "paper_short_id": "QA",
        "paper_info": {
            "title": "Synthetic export",
            "authors": ["Author A"],
        },
        "alloy_system": "Ti-6Al-4V",
        "composition": [
            {
                "composition_id": "COMP_QA",
                "alloy_name": "Ti-6Al-4V",
            }
        ],
        "samples": [
            {
                "sample_id": "SAMPLE_QA",
                "sample_label": "QA",
            }
        ],
        "characterization_modality_status": {
            "EBSD": {
                "state": "present_but_deferred_current_scope",
                "note": "Deferred test fixture.",
            }
        },
        "image_records": [
            {
                "image_id": "IMG_QA_FIG1",
                "canonical_image_file": "QA_FIG1.jpg",
                "canonical_image_path": "images_canonical/QA_FIG1.jpg",
                "parent_figure_id": "FIG1",
                "panel_id": "FIG1",
                "modality": "SEM",
                "image_type": "microstructure_image",
                "has_scale_bar": True,
                "linked_sample_ids": ["SAMPLE_QA"],
                "linked_sample_label": "QA",
                "image_width_px": 1000,
                "image_height_px": 800,
            }
        ],
        "scale_calibration_records": [
            {
                "image_id": "IMG_QA_FIG1",
                "scale_record_id": "SCALE_QA_FIG1",
                "scale_bar_value": 10,
                "scale_bar_unit": "um",
                "scale_bar_length_px": 100,
                "pixels_per_um": 10,
                "calibration_status": "calibrated",
            }
        ],
        "sample_property_value_records": [
            {
                "property_record_id": "PROP_QA_TS_001",
                "sample_id": "SAMPLE_QA",
                "sample_label": "QA",
                "property_name": "tensile_strength",
                "property_category": "tensile",
                "value": 900,
                "unit": "MPa",
                "linked_image_ids": ["IMG_QA_FIG1"],
                "test_temperature_raw": "Room",
                "test_specimen_context": {"specimen_type_raw": "Round"},
            }
        ],
        "xrd_records": [
            {
                "xrd_record_id": "XRD_QA_001",
                "sample_id": "SAMPLE_QA",
                "source_microstructure": "QA_FIG2.jpg",
                "radiation_type": "Cu-Ka",
                "scan_range_2theta_deg": "20-90",
                "peaks": [
                    {
                        "peak_id": 1,
                        "two_theta_deg": 35.5,
                        "normalized_intensity": 1.0,
                    }
                ],
            }
        ],
        "microstructure_quantification_records": [
            {
                "quantification_record_id": "MQ_QA_001",
                "sample_id": "SAMPLE_QA",
                "sample_label": "QA",
                "linked_image_ids": ["IMG_QA_FIG1"],
                "quantification_target": "primary_alpha_fraction",
                "value": 50,
                "unit": "%",
            }
        ],
    }


def test_workbook_contract_is_fixed_and_complete():
    contract = load_workbook_contract()
    assert contract["missing_cell_text"] == "not_reported"
    assert [sheet["name"] for sheet in contract["sheets"]] == [
        "EBSD_state",
        "image_scale_calibration",
        "image_file_manifest",
        "property_manual_extraction",
        "XRD",
        "microstructure_quantification",
    ]
    assert len(contract["sheets"][1]["columns"]) == 27
    assert len(contract["sheets"][3]["columns"]) == 28
    assert all(
        len(sheet["columns"]) == len(set(sheet["columns"]))
        for sheet in contract["sheets"]
    )


def test_rows_map_master_records_and_flatten_xrd_peaks():
    normalized, _ = normalize_master(export_master(), load_contract())
    rows = workbook_rows(normalized)
    assert rows["EBSD_state"][0]["state"] == "present_but_deferred_current_scope"
    assert rows["image_scale_calibration"][0]["canonical_image_file"] == "QA_FIG1.jpg"
    assert rows["image_file_manifest"][0]["linked_sample_ids"] == "SAMPLE_QA"
    assert rows["property_manual_extraction"][0]["source_original_microstructure"] is None
    assert rows["property_manual_extraction"][0]["linked_image_ids"] == "IMG_QA_FIG1"
    assert rows["XRD"][0]["peak_position_2theta"] == 35.5
    assert rows["XRD"][0]["normalized_intensity"] == 1.0
    assert (
        rows["microstructure_quantification"][0]["canonical_image_file"]
        == "QA_FIG1.jpg"
    )


def test_standard_workbook_readback_has_all_sheets_and_headers():
    pytest.importorskip("openpyxl")
    from openpyxl import load_workbook

    normalized, _ = normalize_master(export_master(), load_contract())
    raw, counts = build_workbook_bytes(normalized)
    workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=False)
    assert workbook.sheetnames == [
        "EBSD_state",
        "image_scale_calibration",
        "image_file_manifest",
        "property_manual_extraction",
        "XRD",
        "microstructure_quantification",
    ]
    contract = load_workbook_contract()
    for sheet in contract["sheets"]:
        header = next(workbook[sheet["name"]].iter_rows(min_row=1, max_row=1, values_only=True))
        assert list(header) == sheet["columns"]
    assert counts["property_manual_extraction"] == 1
    assert counts["XRD"] == 1
    property_sheet = workbook["property_manual_extraction"]
    source_column = list(contract["sheets"][3]["columns"]).index(
        "source_original_microstructure"
    ) + 1
    assert property_sheet.cell(row=2, column=source_column).value == "not_reported"
    assert "none" not in [
        str(cell).casefold()
        for sheet in workbook.worksheets
        for row in sheet.iter_rows(values_only=True)
        for cell in row
        if cell is not None
    ]
    workbook.close()


def test_package_contains_canonical_json_workbook_manifest_and_zip(tmp_path):
    pytest.importorskip("openpyxl")
    master_path = tmp_path / "TiFM_QA_master.json"
    master_path.write_text(json.dumps(export_master()), encoding="utf-8")
    output_root = tmp_path / "packages"
    result = write_package(master_path, output_root)
    folder = output_root / "QA"
    assert (folder / "QA.canonical.json").is_file()
    assert (folder / "QA.standard.xlsx").is_file()
    assert (folder / "manifest.json").is_file()
    assert (output_root / "QA.zip").is_file()
    canonical = json.loads((folder / "QA.canonical.json").read_text(encoding="utf-8"))
    assert canonical["paper_metadata"]["title"] == "Synthetic export"
    assert canonical["material_system"]["alloy_system_raw"] == "Ti-6Al-4V"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["source_sha256"]) == 64
    assert manifest["canonical_sha256"] == result["canonical_sha256"]
    assert manifest["workbook_sha256"] == result["workbook_sha256"]
    with zipfile.ZipFile(output_root / "QA.zip") as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == {
            "QA/QA.canonical.json",
            "QA/QA.standard.xlsx",
            "QA/manifest.json",
        }


def test_api_exports_standard_package_for_imported_reference(client, monkeypatch):
    import backend.app as app

    raw = json.dumps(export_master()).encode()
    imported = client.post(
        "/api/references",
        files={"file": ("TiFM_QA_master.json", raw, "application/json")},
    )
    assert imported.status_code == 200, imported.text
    ident = imported.json()["id"]
    calls = []

    def fake_write(source, output_root):
        calls.append((source, output_root))
        return {
            "paper_short_id": "QA",
            "archive": str(output_root) + "/QA.zip",
            "sheet_rows": {},
            "audit_summary": {},
        }

    monkeypatch.setattr(app.tifm_export, "write_package", fake_write)
    response = client.post(f"/api/references/{ident}/tifm-package")
    assert response.status_code == 200, response.text
    assert response.json()["paper_short_id"] == "QA"
    assert len(calls) == 1
    assert calls[0][0].name == ident + ".json"
    assert calls[0][1].parent.name == "exports"

    no_client = client.post(
        f"/api/references/{ident}/tifm-package",
        headers={"X-TiFigure-Client": ""},
    )
    assert no_client.status_code == 403


def test_api_actual_package_export_creates_real_files(client):
    pytest.importorskip("openpyxl")
    raw = json.dumps(export_master()).encode()
    imported = client.post(
        "/api/references",
        files={"file": ("TiFM_QA_master.json", raw, "application/json")},
    )
    assert imported.status_code == 200, imported.text
    response = client.post(
        f"/api/references/{imported.json()['id']}/tifm-package"
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["paper_short_id"] == "QA"
    assert result["sheet_rows"]["property_manual_extraction"] == 1
    assert Path(result["archive"]).is_file()


def test_paper_job_package_requires_current_linked_reference(client, monkeypatch):
    import backend.app as app

    raw = json.dumps(export_master()).encode()
    imported = client.post(
        "/api/references",
        files={"file": ("TiFM_QA_master.json", raw, "application/json")},
    )
    assert imported.status_code == 200, imported.text
    reference_id = imported.json()["id"]
    job_id = "a" * 32
    state = {"revision": 3, "reported_mapping": None}
    monkeypatch.setattr(app.paper_jobs, "snapshot", lambda root, ident: state)
    assert client.post(f"/api/paper-jobs/{job_id}/tifm-package").status_code == 422

    state["reported_mapping"] = {
        "saved_revision": 2,
        "reference_id": reference_id,
    }
    assert client.post(f"/api/paper-jobs/{job_id}/tifm-package").status_code == 409

    state["reported_mapping"]["saved_revision"] = 3
    captured = {}

    def fake_write(source, output_root, context=None, **kwargs):
        captured["source"] = source
        captured["output_root"] = output_root
        captured["context"] = context
        return {
            "paper_short_id": "QA",
            "archive": str(output_root) + "/QA.zip",
            "sheet_rows": {},
            "audit_summary": {},
        }

    monkeypatch.setattr(app.tifm_export, "write_package", fake_write)
    response = client.post(f"/api/paper-jobs/{job_id}/tifm-package")
    assert response.status_code == 200, response.text
    assert captured["source"].name == reference_id + ".json"
    assert captured["context"]["paper_job_id"] == job_id
    assert captured["context"]["pending_candidates_applied"] is False
