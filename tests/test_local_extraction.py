from backend.local_extraction import build_local_property_draft


def packet():
    return {
        "schema": "tifigure-local-property-candidates/1",
        "candidate_id": "C11",
        "doi": "10.0000/example",
        "source_pdf": "C11_paper.pdf",
        "source_pages": {"mechanical_properties_table": 9},
        "process_context": {
            "method": "hot-rolled",
            "melt_source": "not_reported",
        },
        "samples": [{
            "sample_id": "C11-S1",
            "beta_annealing": "1005 C",
            "aging": "722 C",
        }],
        "kic_method": {
            "standard": "ASTM E399-06",
            "specimen": "CT",
            "thickness_B_mm": 12,
            "width_W_mm": 48,
            "notch_length_a_mm": 21,
            "review_status": "needs_review",
        },
        "properties": [
            {
                "sample_id": "C11-S1",
                "property_name": "tensile_strength",
                "value": 999,
                "upper_error": 15,
                "lower_error": 35,
                "unit": "MPa",
                "raw_value": "999+15/-35",
            },
            {
                "sample_id": "C11-S1",
                "property_name": "elongation",
                "value": 10.4,
                "unit": "%",
                "raw_value": "10.4",
                "source_figure_or_table": "Fig. 9c",
                "data_origin": "figure_digitized",
                "value_status": "digitized_from_figure",
                "extraction_method": "local_pixel_digitization",
                "property_usage_note": "Approximate plot reading.",
            },
            {
                "sample_id": "C11-S1",
                "property_name": "fracture_toughness",
                "value": 94.4,
                "upper_error": 7.4,
                "lower_error": 2.0,
                "unit": "MPa*m^0.5",
                "raw_value": "94.4+7.4/-2.0",
            },
        ],
        "coverage": {
            "impact_toughness": "not_reported",
            "xrd": "not_reported",
        },
        "review_status": "needs_review",
    }


def test_local_property_packet_builds_nonfinal_draft():
    draft, diagnostics = build_local_property_draft(packet(), "a" * 32)
    assert diagnostics["conflicts"] == []
    assert draft["master_role"]["is_final_master"] is False
    assert draft["training_data_readiness"]["eligible"] is False
    assert draft["material_system"]["alloy_system_raw"] == "hot-rolled"
    assert draft["extensions"]["local_extraction"]["coverage"]["xrd"] == "not_reported"
    assert len(draft["samples"]) == 1
    assert len(draft["sample_property_value_records"]) == 3
    elongation = next(
        record for record in draft["sample_property_value_records"]
        if record["property_name"] == "elongation"
    )
    assert elongation["source_figure_or_table"] == "Fig. 9c"
    assert elongation["data_origin"] == "figure_digitized"
    assert elongation["value_status"] == "digitized_from_figure"
    assert elongation["extraction_method"] == "local_pixel_digitization"
    kic = next(
        record for record in draft["sample_property_value_records"]
        if record["property_name"] == "fracture_toughness"
    )
    assert kic["test_specimen_context"]["test_standard"] == "ASTM E399-06"
    assert kic["test_specimen_context"]["thickness_B_mm"] == 12
    assert draft["samples"][0]["sample_origin_context"]["raw_text"] == (
        "Beta annealing: 1005 C; Aging: 722 C"
    )
