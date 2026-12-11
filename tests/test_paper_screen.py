from backend.paper_screen import screen_paper


def image_manifest(count=8, width=2200):
    return {
        "images": [
            {
                "width_px": width,
                "caption_found": True,
                "caption_in_pdf": "Figure. SEM image with a 10 um scale bar.",
            }
            for _ in range(count)
        ]
    }


def test_complete_conventional_paper_ranks_as_strong_candidate():
    text = """
    The Ti6321 ingot was vacuum arc remelted and then hot rolled.
    Solution treatment and aging were followed by air cooling.
    OM, SEM, TEM and EBSD images were acquired. XRD patterns were measured.
    Tensile strength, yield strength and elongation were reported.
    Impact toughness and fracture toughness KIC were measured.
    ASTM E399 plane strain validity used thickness B, crack length and W-a.
    Specimens were cut along RD, TD and ND.
    """
    result = screen_paper(text, image_manifest())
    assert result["material_source"]["status"] == "explicit_conventional"
    assert result["score"] >= 65
    assert result["recommendation"] == "included_source_confirmed"
    assert result["included"] is True
    assert result["orientations"] == ["ND", "RD", "TD"]
    assert result["xrd_mode"] == "peaks"
    assert result["kic_standard"] == "explicit_astm_e399"
    assert result["score_breakdown"]["fracture_toughness"] == 10


def test_additive_paper_is_excluded_before_score_can_promote_it():
    text = """
    Selective laser melting produced Ti-6Al-4V specimens.
    XRD, SEM, tensile strength and fracture toughness were measured.
    """
    result = screen_paper(text, image_manifest())
    assert result["material_source"]["status"] == "explicit_additive_or_powder"
    assert result["recommendation"] == "exclude_process_mismatch"
    assert result["included"] is False


def test_wrought_only_source_requires_manual_review():
    text = "The hot rolled Ti alloy was annealed and tested for tensile strength."
    result = screen_paper(text, image_manifest(count=5))
    assert result["material_source"]["status"] == "likely_conventional_wrought"
    assert result["recommendation"] == "included_with_source_caveat"
    assert result["included"] is True
    assert "melt_source_not_reported" in result["review_flags"]


def test_missing_images_are_reported_even_with_complete_text():
    text = "Vacuum arc remelted ingot, hot rolled, tensile and impact tests."
    result = screen_paper(text, {"images": []})
    assert result["images"]["image_count"] == 0
    assert result["recommendation"] == "included_source_confirmed"
    assert result["measurement_readiness"] == "image_source_pending"


def test_alternative_fracture_standard_and_texture_xrd_are_distinguished():
    text = """
    Vacuum arc remelted ingot was hot rolled.
    Fracture toughness KIC was measured using ASTM E1820.
    XRD pole figures and ODF maps were used for texture analysis.
    """
    result = screen_paper(text, image_manifest())
    assert result["kic_standard"] == "alternative_astm_e1820"
    assert result["xrd_mode"] == "texture_only"
    assert result["score_breakdown"]["kic_validity"] == 2
    assert result["score_breakdown"]["xrd"] == 2


def test_missing_properties_do_not_block_conventional_dataset_inclusion():
    text = """
    Vacuum arc remelted ingot, forged and annealed.
    The paper reports tensile strength but no impact or fracture toughness.
    """
    result = screen_paper(text, image_manifest(count=4))
    assert result["inclusion_status"] == "included_source_confirmed"
    assert "impact" in result["data_coverage"]["missing_properties"]
    assert "fracture_toughness" in result["data_coverage"]["missing_properties"]
    assert result["data_coverage"]["missing_properties_are_not_exclusion_criteria"] is True


def test_methods_section_ignores_additive_manufacturing_background():
    text = """
    1. Introduction
    Additive manufacturing is widely studied for titanium alloys.
    2. Experimental Procedures
    The hot-rolled TC4 bar was solution treated and aged.
    3. Results and Discussion
    Tensile strength was measured.
    """
    result = screen_paper(text, image_manifest(count=4))
    assert result["material_source"]["evidence_scope"] == "methods_section"
    assert result["material_source"]["status"] == "likely_conventional_wrought"
    assert result["inclusion_status"] == "included_with_source_caveat"
