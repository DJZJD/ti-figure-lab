import json

from backend.tifm_schema import (
    DEFAULT_VOCABULARY,
    audit_master,
    audit_paths,
    canonical_template,
    descriptor_index,
    load_contract,
    load_json,
    normalize_master,
)


def synthetic_master():
    return {
        "schema_version": "TiFM_master_self_contained_v0.1",
        "paper_id": "QA_MASTER",
        "paper_short_id": "QA",
        "paper_info": {
            "title": "Canonical title",
            "authors": "First Author; Second Author",
        },
        "bibliographic_metadata": {
            "doi": "10.0000/example",
            "journal": "Example Journal",
        },
        "alloy_system": "Ti-6Al-4V",
        "composition": [
            {
                "composition_id": "COMP_QA",
                "raw_text": "Alias composition text",
            }
        ],
        "composition_records": [
            {
                "composition_id": "COMP_QA",
                "alloy_name": "Ti-6Al-4V",
            }
        ],
        "samples": [{"sample_id": "SAMPLE_QA"}],
        "round": "round2_final",
        "modality_status": {"xrd": "no_xrd_in_paper"},
        "deferred_or_out_of_scope_items": {
            "EBSD": [
                {
                    "item_id": "DEFER_QA_EBSD",
                    "status": "present_but_deferred_current_scope",
                }
            ]
        },
        "microstructure_observation_records": [
            {
                "normalized_terms": ["equiaxed_alpha", "not_a_term"],
                "review_candidate_terms": {
                    "text_supported_terms_draft": ["beta_phase"],
                    "visual_terms_draft": [],
                },
                "review_status": "pending_global_descriptor_review",
                "eligible_for_process_to_initial_microstructure_jsonl": False,
            }
        ],
        "custom_top_level": {"preserve_in_diagnostics_only": True},
        "notes": "NONE",
    }


def minimal_vocabulary():
    return {
        "schema": "tifigure-descriptor-vocabulary/1",
        "terms": [
            {
                "term_id": "equiaxed_alpha",
                "canonical_term": "equiaxed_alpha",
                "aliases": ["equiaxed alpha", "globular alpha"],
                "status": "approved",
                "category": "morphology",
            },
            {
                "term_id": "beta_phase",
                "canonical_term": "beta_phase",
                "aliases": ["beta phase"],
                "status": "approved",
                "category": "phase_or_constituent",
            },
        ],
    }


def test_contract_is_valid_and_aliases_target_canonical_fields():
    contract = load_contract()
    assert len(contract["fields"]) == 39
    canonical = {field["name"] for field in contract["fields"]}
    assert contract["aliases"]["paper_info"] == "paper_metadata"
    assert contract["aliases"]["composition"] == "composition_records"
    assert set(contract["aliases"].values()).issubset(canonical)
    template = canonical_template("QA", "Q")
    assert set(template) == canonical
    assert template["paper_metadata"]["authors"] == []
    assert template["sample_property_value_records"] == []
    assert template["material_system"]["alloy_name"] is None


def test_normalization_merges_aliases_and_fills_every_field():
    normalized, diagnostics = normalize_master(synthetic_master())
    assert "paper_info" not in normalized
    assert "bibliographic_metadata" not in normalized
    assert "composition" not in normalized
    assert normalized["paper_metadata"]["title"] == "Canonical title"
    assert normalized["paper_metadata"]["doi"] == "10.0000/example"
    assert normalized["paper_metadata"]["authors"] == [
        "First Author",
        "Second Author",
    ]
    assert normalized["material_system"]["alloy_system_raw"] == "Ti-6Al-4V"
    assert normalized["composition_records"][0]["alloy_name"] == "Ti-6Al-4V"
    assert normalized["composition_records"][0]["raw_text"] == "Alias composition text"
    assert normalized["processing_stage"]["round"] == "round2_final"
    assert normalized["characterization_modality_status"]["xrd"] == "no_xrd_in_paper"
    assert normalized["deferred_or_out_of_scope_items"][0]["legacy_group"] == "EBSD"
    assert normalized["training_data_readiness"] == {}
    assert normalized["extensions"] == {}
    assert diagnostics["unknown_top_level_fields"] == ["custom_top_level", "notes"]
    assert diagnostics["conflicts"] == []
    assert diagnostics["type_mismatches"] == []
    assert {item["alias"] for item in diagnostics["aliases_used"]} == {
        "paper_info",
        "bibliographic_metadata",
        "alloy_system",
        "composition",
        "round",
        "modality_status",
    }


def test_literal_none_and_unknown_fields_are_reported_not_promoted():
    report = audit_master(synthetic_master(), vocabulary=minimal_vocabulary())
    assert report["literal_none_paths"] == ["/notes/"]
    assert report["unknown_top_level_fields"] == ["custom_top_level", "notes"]
    assert "custom_top_level" not in report["source_fields_present"]
    assert report["descriptor_audit"]["pending_global_descriptor_review"] == 1
    assert report["descriptor_audit"]["unmatched_terms"] == {"not_a_term": 1}


def test_alias_conflict_keeps_canonical_value_and_is_visible():
    master = synthetic_master()
    master["paper_metadata"] = {
        "title": "Canonical wins",
        "authors": ["Canonical Author"],
        "author_list_status": "reported",
    }
    master["paper_info"]["title"] = "Alias loses"
    normalized, diagnostics = normalize_master(master)
    assert normalized["paper_metadata"]["title"] == "Canonical wins"
    assert normalized["paper_metadata"]["doi"] == "10.0000/example"
    assert any(
        item["path"] == "paper_metadata.title"
        for item in diagnostics["conflicts"]
    )


def test_generated_descriptor_vocabulary_is_merge_of_two_sheets():
    vocabulary = load_json(DEFAULT_VOCABULARY)
    assert vocabulary["schema"] == "tifigure-descriptor-vocabulary/1"
    assert vocabulary["source_sheets"] == ["精选", "备份"]
    assert vocabulary["counts"]["terms"] == 155
    assert vocabulary["counts"]["statuses"]["approved"] >= 20
    index = descriptor_index(vocabulary)
    assert "equiaxed alpha" in index
    term = index["equiaxed alpha"]
    assert term["status"] == "approved"
    assert term["category"] == "morphology"
    assert all(
        entry["status"] in {"approved", "candidate"}
        for entry in vocabulary["terms"]
    )


def test_vocabulary_json_roundtrip_has_no_duplicate_term_ids():
    vocabulary = load_json(DEFAULT_VOCABULARY)
    ids = [entry["term_id"] for entry in vocabulary["terms"]]
    assert len(ids) == len(set(ids))
    json.dumps(vocabulary, ensure_ascii=False, allow_nan=False)


def test_corpus_audit_aggregates_descriptor_gaps(tmp_path):
    path = tmp_path / "TiFM_QA_master_self_contained_v0.1.json"
    path.write_text(json.dumps(synthetic_master()), encoding="utf-8")
    report = audit_paths(
        [path],
        load_contract(),
        minimal_vocabulary(),
    )
    assert report["paper_count"] == 1
    assert report["descriptor_gap"]["unique_unmatched_terms"] == 1
    assert report["descriptor_gap"]["terms"]["not_a_term"]["mentions"] == 1
    assert report["descriptor_gap"]["terms"]["not_a_term"]["papers"] == ["QA"]
