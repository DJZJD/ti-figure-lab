"""Build an explicit draft master from locally reviewed extraction packets."""
import re

from .tifm_schema import load_contract, normalize_master


def _record_id(sample_id, property_name):
    text = re.sub(r"[^A-Za-z0-9]+", "_", f"{sample_id}_{property_name}").upper()
    return "PROP_" + text.strip("_")


def _category(property_name):
    if property_name == "fracture_toughness":
        return "fracture_toughness"
    if property_name == "impact_toughness":
        return "impact"
    return "tensile"


def _sample_context(sample):
    if sample.get("heat_treatment"):
        return sample["heat_treatment"]
    beta = sample.get("beta_annealing", "not_reported")
    aging = sample.get("aging", "not_reported")
    return f"Beta annealing: {beta}; Aging: {aging}"


def _default_source_locator(packet, row):
    if row.get("source_figure_or_table"):
        return row["source_figure_or_table"]
    source_pages = packet.get("source_pages") or {}
    page = source_pages.get("mechanical_properties_table")
    return f"Table 4, p.{page}" if page is not None else "not_reported"


def build_local_property_draft(packet, job_id, contract=None):
    contract = contract or load_contract()
    if packet.get("schema") != "tifigure-local-property-candidates/1":
        raise ValueError("Unsupported local property packet.")
    sample_rows = packet.get("samples") or []
    property_rows = packet.get("properties") or []
    if not sample_rows or not property_rows:
        raise ValueError("Packet must contain samples and properties.")
    sample_ids = [sample["sample_id"] for sample in sample_rows]
    if len(sample_ids) != len(set(sample_ids)):
        raise ValueError("Duplicate sample IDs in local packet.")
    sample_by_id = {sample["sample_id"]: sample for sample in sample_rows}
    records = []
    for row in property_rows:
        sample_id = row.get("sample_id")
        if sample_id not in sample_by_id:
            raise ValueError(f"Unknown sample ID: {sample_id}")
        name = row.get("property_name")
        test_context = None
        if name == "fracture_toughness":
            method = packet.get("kic_method") or {}
            test_context = {
                "specimen_type_raw": method.get("specimen"),
                "test_standard": method.get("standard"),
                "thickness_B_mm": method.get("thickness_B_mm"),
                "width_W_mm": method.get("width_W_mm"),
                "notch_length_a_mm": method.get("notch_length_a_mm"),
                "raw_note": method.get("raw_precrack_note"),
                "review_status": method.get("review_status", "needs_review"),
            }
        records.append({
            "paper_short_id": packet["candidate_id"],
            "property_record_id": _record_id(sample_id, name),
            "sample_id": sample_id,
            "sample_label": sample_id,
            "property_name": name,
            "property_name_standardized": name,
            "property_category": _category(name),
            "value": row.get("value"),
            "unit": row.get("unit"),
            "value_status": row.get("value_status", "reported_numeric"),
            "data_origin": row.get("data_origin", "author_reported"),
            "source_figure_or_table": _default_source_locator(packet, row),
            "source_file": packet.get("source_pdf"),
            "extraction_method": row.get(
                "extraction_method", "local_layout_text_transcription"
            ),
            "replicate_or_average": row.get("replicate_or_average"),
            "confidence": "pending_review",
            "test_temperature_raw": "Room",
            "test_temperature_C": None,
            "test_specimen_context": test_context,
            "validity_status": row.get("validity_status"),
            "property_usage_note": row.get("property_usage_note"),
            "strict_standard_property_flag": row.get(
                "strict_standard_property_flag"
            ),
            "upper_error": row.get("upper_error", row.get("error")),
            "lower_error": row.get("lower_error", row.get("error")),
            "uncertainty_text": row.get("raw_value"),
            "note": row.get("note", row.get("raw_value")),
            "raw_note": row.get("raw_value"),
            "review_status": packet.get("review_status", "needs_review"),
        })
    source = {
        "schema_version": "TiFM_master_self_contained_v0.1",
        "paper_id": f"LOCAL_{packet['candidate_id']}_{job_id}",
        "paper_short_id": packet["candidate_id"],
        "paper_metadata": {
            "doi": packet.get("doi"),
            "source_files": [packet.get("source_pdf")],
            "authors": [],
            "author_list_status": "not_reported",
        },
        "material_system": {
            "alloy_system_raw": packet.get("process_context", {}).get("method"),
        },
        "samples": [
            {
                "sample_id": sample["sample_id"],
                "sample_label": sample["sample_id"],
                "sample_origin_context": {
                    "source_type": "local_pdf_layout_extraction",
                    "raw_text": _sample_context(sample),
                    "confidence": "pending_review",
                },
                "processing_route": [],
            }
            for sample in sample_rows
        ],
        "sample_property_value_records": records,
        "master_role": {
            "role": "paper_level_fact_archive_draft",
            "is_final_master": False,
            "is_training_jsonl": False,
        },
        "source_modules": {
            "paper_job_id": job_id,
            "extraction_mode": "local_layout_text",
        },
        "xrd_status": {
            "has_xrd": False,
            "xrd_records_count": 0,
            "xrd_extraction_status": "not_reported",
            "retained_for_future_schema_consistency": True,
        },
        "training_data_readiness": {
            "status": "draft_not_ready",
            "eligible": False,
            "reason": "Local transcription requires human review.",
        },
        "extensions": {
            "local_extraction": {
                "packet_schema": packet["schema"],
                "review_status": packet.get("review_status"),
                "coverage": packet.get("coverage"),
                "process_context": packet.get("process_context"),
                "evidence": packet.get("evidence", []),
                "digitization_report": packet.get("digitization_report"),
                "notice": packet.get("notice"),
            }
        },
    }
    normalized, diagnostics = normalize_master(source, contract)
    return normalized, diagnostics
