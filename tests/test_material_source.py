from backend.material_source import classify_material_source


def test_explicit_conventional_source():
    result = classify_material_source(
        "A Ti6321 ingot was vacuum arc remelted and then hot rolled into plate."
    )
    assert result["status"] == "explicit_conventional"
    assert result["review_required"] is False
    assert result["conventional_melt_evidence"]


def test_explicit_additive_source():
    result = classify_material_source(
        "Samples were produced by selective laser melting from Ti-6Al-4V powder."
    )
    assert result["status"] == "explicit_additive_or_powder"
    assert result["review_required"] is False


def test_wrought_only_and_unclear_require_review():
    wrought = classify_material_source(
        "The as-received hot rolled sheet was annealed at 900 C."
    )
    assert wrought["status"] == "likely_conventional_wrought"
    assert wrought["review_required"] is True

    unclear = classify_material_source(
        "The tensile specimens were tested at room temperature."
    )
    assert unclear["status"] == "unclear"
    assert unclear["review_required"] is True


def test_mixed_evidence_is_not_silently_resolved():
    result = classify_material_source(
        "A vacuum arc remelted ingot was compared with selective laser melting."
    )
    assert result["status"] == "mixed_or_conflicting_evidence"
    assert result["review_required"] is True
