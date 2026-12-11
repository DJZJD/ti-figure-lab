"""Assemble reviewed or pending paper-job candidates into an explicit TiFM draft."""
import copy
import re
from collections import Counter
from uuid import NAMESPACE_URL, uuid5

from .tifm_schema import load_contract, normalize_master


def _slug(text):
    value = re.sub(r"[^A-Za-z0-9]+", "_", str(text or "")).strip("_").upper()
    return value[:80] or "UNBOUND"


def _sample_id(job_id, label):
    return "DRAFT_SAMPLE_" + uuid5(
        NAMESPACE_URL,
        f"tifigure-paper-job:{job_id}:{label or 'UNBOUND'}",
    ).hex[:16].upper()


def _record_id(prefix, paper, candidate_id):
    return f"{prefix}_{_slug(paper)}_{_slug(candidate_id)}"


def _effective_value(record):
    review = record.get("review") or {}
    value = review.get("corrected_value")
    if value is not None:
        return value, review.get("corrected_unit") or record.get("unit"), review.get(
            "corrected_sample_label"
        ) or record.get("sample_label")
    return record.get("value"), record.get("unit"), record.get("sample_label")


def _property_category(quantity):
    value = str(quantity or "").casefold()
    if "fracture" in value or "kic" in value or value.startswith("ki"):
        return "fracture_toughness"
    if "impact" in value or "charpy" in value:
        return "impact"
    if "yield" in value or "tensile" in value or "elongation" in value:
        return "tensile"
    return "unclassified"


def _candidate_notes(record):
    return {
        "candidate_id": record.get("id"),
        "review_status": record.get("review_status"),
        "raw_value": record.get("raw_value"),
        "definition": record.get("definition"),
        "conditions": record.get("conditions"),
        "evidence_quote": record.get("evidence_quote"),
        "checks": record.get("checks", []),
        "notes": record.get("notes"),
        "review": record.get("review"),
    }


def build_draft_master(job, contract=None, vocabulary=None):
    contract = contract or load_contract()
    if not isinstance(job, dict) or not isinstance(job.get("records"), list):
        raise ValueError("A paper job with a records array is required.")
    job_id = job.get("id")
    paper = job.get("paper")
    if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise ValueError("Paper job ID is invalid.")
    if not isinstance(paper, str) or not paper.strip():
        raise ValueError("Paper label is required.")

    candidates = [copy.deepcopy(record) for record in job["records"]]
    if not candidates:
        raise ValueError("No candidate records are available for a draft master.")
    labels = []
    for record in candidates:
        original = str(record.get("sample_label") or "").strip() or "UNBOUND"
        _, _, reviewed = _effective_value(record)
        for label in (original, str(reviewed or "").strip() or original):
            if label not in labels:
                labels.append(label)
    samples = []
    sample_for_label = {}
    for label in labels:
        sample_id = _sample_id(job_id, label)
        sample_for_label[label] = sample_id
        samples.append({
            "sample_id": sample_id,
            "sample_label": label,
            "sample_origin_context": {
                "source_type": "paper_job_candidate",
                "identity_status": "draft_label_only",
                "raw_text": next(
                    (
                        record.get("conditions")
                        for record in candidates
                        if (record.get("sample_label") or "UNBOUND") == label
                    ),
                    "",
                ),
                "confidence": "pending_review",
            },
            "processing_route": [],
            "linked_primary_image_ids": [],
            "linked_initial_microstructure_image_ids": [],
            "draft_provenance": {
                "paper_job_id": job_id,
                "label_source": "paper_job_candidate",
            },
        })

    properties = []
    quantifications = []
    for record in candidates:
        original_label = str(record.get("sample_label") or "").strip() or "UNBOUND"
        value, unit, reviewed_label = _effective_value(record)
        label = str(reviewed_label or original_label)
        sample_id = sample_for_label[label]
        status = record.get("review_status") or "needs_review"
        numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
        common = {
            "paper_short_id": paper,
            "sample_id": sample_id,
            "sample_label": label,
            "value": value if numeric else None,
            "unit": unit,
            "value_status": "human_reviewed" if status == "accepted" else (
                "reported_numeric" if numeric else "deferred"
            ),
            "source_figure_or_table": (
                f"p.{record.get('page')} {record.get('locator')}"
                if record.get("page") is not None
                else None
            ),
            "source_file": job.get("filename"),
            "extraction_method": "paper_job_candidate",
            "confidence": status,
            "review_status": status,
            "notes": _candidate_notes(record),
        }
        if record.get("kind") == "property":
            properties.append({
                **common,
                "property_record_id": _record_id(
                    "DRAFT_PROP", paper, record.get("id", "record")
                ),
                "property_name": record.get("quantity"),
                "property_name_standardized": record.get("quantity"),
                "property_category": _property_category(record.get("quantity")),
                "data_origin": "author_reported",
                "note": record.get("notes"),
                "raw_note": record.get("raw_value"),
            })
        elif record.get("kind") == "microstructure":
            quantifications.append({
                **common,
                "quantification_record_id": _record_id(
                    "DRAFT_MQ", paper, record.get("id", "record")
                ),
                "quantification_target": record.get("quantity"),
                "method": "paper_job_candidate",
                "software": "TiFigure Lab",
            })

    status_counts = Counter(
        record.get("review_status") or "needs_review" for record in candidates
    )
    source = {
        "schema_version": "TiFM_master_self_contained_v0.1",
        "paper_id": f"PAPERJOB_{job_id}",
        "paper_short_id": paper,
        "paper_metadata": {
            "source_files": [job.get("filename")],
            "title": None,
            "authors": [],
            "author_list_status": "not_reported",
        },
        "master_role": {
            "role": "paper_level_fact_archive_draft",
            "is_final_master": False,
            "is_training_jsonl": False,
            "generated_from": {
                "artifact": "paper_job_candidate_draft",
                "paper_job_id": job_id,
            },
        },
        "source_modules": {
            "paper_job_id": job_id,
            "paper_job_revision": job.get("revision"),
            "source_pdf_sha256": job.get("pdf_sha256"),
            "request_hash": job.get("request_hash"),
            "pipeline": job.get("pipeline"),
        },
        "samples": samples,
        "sample_property_value_records": properties,
        "microstructure_quantification_records": quantifications,
        "deferred_or_out_of_scope_items": copy.deepcopy(
            job.get("deferred_items") or []
        ),
        "global_descriptor_review_pending_mode": True,
        "processing_stage": {"round": "paper_job_draft"},
        "human_review_application_summary": {
            "candidate_counts": dict(sorted(status_counts.items())),
            "all_candidates_retained": True,
        },
        "training_data_readiness": {
            "status": "draft_not_ready",
            "eligible": False,
            "reason": "Pending review, sample binding and scientific validation.",
        },
        "validation": {
            "artifact_type": "tifm_candidate_draft_not_final_master",
            "paper_job_revision": job.get("revision"),
            "candidate_count": len(candidates),
            "property_record_count": len(properties),
            "microstructure_quantification_record_count": len(quantifications),
            "sample_count": len(samples),
        },
        "extensions": {
            "paper_job_draft": {
                "job_id": job_id,
                "revision": job.get("revision"),
                "pending_candidates_applied": True,
                "notice": "Candidate values remain pending unless their review status is accepted.",
            }
        },
    }
    normalized, diagnostics = normalize_master(source, contract)
    return normalized, diagnostics
