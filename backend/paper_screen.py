"""Evidence-based screening for downloaded Ti alloy papers."""
import re
from statistics import median

from .material_source import classify_material_source


MODALITY_TERMS = {
    "OM": ("optical microscope", "optical microscopy", "om image"),
    "SEM": ("scanning electron microscope", "scanning electron microscopy", "sem image"),
    "TEM": ("transmission electron microscope", "transmission electron microscopy", "tem image"),
    "XRD": ("x-ray diffraction", "xrd", "2theta", "2θ"),
    "EBSD": ("electron backscatter diffraction", "ebsd"),
    "EDS": ("energy dispersive", "energy-dispersive", "eds"),
}

PROPERTY_TERMS = {
    "tensile_strength": ("tensile strength", "ultimate tensile strength", "uts"),
    "yield_strength": ("yield strength", "proof stress"),
    "elongation": ("elongation", "fracture strain", "ductility"),
    "impact": ("impact toughness", "impact energy", "charpy", "absorbed energy"),
    "fracture_toughness": ("fracture toughness", "kic", "k_ic", "k ic"),
}

METHOD_TERMS = {
    "solution_treatment": ("solution treatment", "solution-treated", "solution treated"),
    "aging": ("aging", "aged", "ageing"),
    "annealing": ("annealing", "annealed"),
    "cooling": ("water quenching", "air cooling", "furnace cooling", "oil quenching", "wq", "ac", "fc", "oq"),
    "forging_rolling": ("forging", "forged", "rolling", "rolled"),
}

KIC_VALIDITY_TERMS = (
    "astm e399",
    "astm e 399",
    "plane strain",
    "plane-strain",
    "thickness b",
    "crack length",
    "w-a",
    "ligament",
)

ORIENTATION = re.compile(r"\b(?:RD|TD|ND)\b", re.IGNORECASE)


def _normalize(text):
    return re.sub(r"\s+", " ", text or "").casefold()


def _evidence(text, terms, limit=3):
    hits = []
    for term in terms:
        for match in re.finditer(re.escape(term), text):
            index = match.start()
            snippet = text[max(0, index - 80):min(len(text), index + 220)]
            prefix = text[max(0, index - 80):index]
            if re.search(
                r"\b(?:no|not|without|did not|does not|not measured|not reported)\b[^.]{0,60}$",
                prefix,
            ):
                continue
            hits.append({"term": term, "evidence": snippet})
            break
        if len(hits) >= limit:
            break
    return hits


def _image_summary(manifest):
    images = manifest.get("images", []) if manifest else []
    widths = [
        image.get("width_px") for image in images
        if isinstance(image.get("width_px"), (int, float))
    ]
    scale_hints = 0
    for image in images:
        caption = str(image.get("caption_in_pdf") or "")
        if re.search(r"(?:\b(?:nm|mm)\b|µm|μm)", caption, re.IGNORECASE):
            scale_hints += 1
    return {
        "image_count": len(images),
        "captioned_figures": sum(bool(image.get("caption_found")) for image in images),
        "scale_hint_images": scale_hints,
        "median_width_px": median(widths) if widths else None,
        "max_width_px": max(widths) if widths else None,
        "high_resolution_images": sum(width >= 1500 for width in widths),
    }


def _xrd_mode(normalized):
    texture = any(term in normalized for term in (
        "pole figure", "pole figures", "odf", "orientation distribution function",
        "texture analysis", "texture characteristics",
    ))
    peaks = any(term in normalized for term in (
        "diffraction pattern", "diffraction patterns", "diffractionpattern",
        "diffraction peak", "diffraction peaks", "diffractionpeak",
        "xrd pattern", "xrd patterns", "2theta", "2θ",
    ))
    if peaks and texture:
        return "peaks_and_texture"
    if peaks:
        return "peaks"
    if texture:
        return "texture_only"
    return "none"


def _kic_standard(normalized):
    if re.search(r"(?:astm[-\s]*)?e[-\s]*399", normalized):
        return "explicit_astm_e399"
    if re.search(r"(?:astm[-\s]*)?e[-\s]*1820", normalized):
        return "alternative_astm_e1820"
    if "fracture toughness" in normalized or "kic" in normalized or "k_ic" in normalized:
        return "standard_not_reported"
    return "insufficient_evidence"


def _methods_section(normalized):
    starts = [
        match.start()
        for pattern in (
            r"\b\d+(?:\.\d+)?\.\s*experimental\s*(?:procedures?|program)\b",
            r"\bmaterials?\s*and\s*(?:experimental\s*)?(?:procedures?|methods?)\b",
            r"\bmaterials?\s*and\s*heat\s*treatment\b",
        )
        for match in [re.search(pattern, normalized)]
        if match
    ]
    if not starts:
        return normalized, "full_text"
    start = min(starts)
    tail = normalized[start:]
    search_start = min(20, len(tail))
    ends = [
        match.start()
        for pattern in (
            r"\b\d+(?:\.\d+)?\.\s*results(?:\s*and\s*discussion)?\b",
            r"\bresults\s*and\s*discussion\b",
        )
        for match in [re.search(pattern, tail[search_start:])]
        if match
    ]
    if ends:
        return tail[:search_start + min(ends)], "methods_section"
    return tail, "methods_to_end"


def screen_paper(text, image_manifest=None):
    normalized = _normalize(text)
    source_text, source_scope = _methods_section(normalized)
    source = classify_material_source(source_text)
    source["evidence_scope"] = source_scope
    modalities = {
        name: _evidence(normalized, terms)
        for name, terms in MODALITY_TERMS.items()
    }
    properties = {
        name: _evidence(normalized, terms)
        for name, terms in PROPERTY_TERMS.items()
    }
    methods = {
        name: _evidence(normalized, terms)
        for name, terms in METHOD_TERMS.items()
    }
    orientations = sorted({
        match.group(0).upper()
        for match in ORIENTATION.finditer(normalized)
    })
    kic_validity = _evidence(normalized, KIC_VALIDITY_TERMS)
    xrd_mode = _xrd_mode(normalized)
    kic_standard = _kic_standard(normalized)
    images = _image_summary(image_manifest or {})

    score = 0
    source_score = {
        "explicit_conventional": 25,
        "likely_conventional_wrought": 18,
        "mixed_or_conflicting_evidence": 8,
        "explicit_additive_or_powder": 0,
        "unclear": 8,
    }[source["status"]]
    score += source_score

    image_score = 0
    image_score += 8 if images["image_count"] >= 8 else (
        6 if images["image_count"] >= 4 else (3 if images["image_count"] else 0)
    )
    max_width = images["max_width_px"] or 0
    image_score += 4 if max_width >= 2500 else (3 if max_width >= 1800 else (1 if max_width >= 1200 else 0))
    image_score += min(8, images["scale_hint_images"] * 2)
    score += image_score

    method_score = min(15, sum(3 for evidence in methods.values() if evidence))
    score += method_score
    score += 10 if properties["tensile_strength"] else 0
    score += 10 if properties["impact"] else 0
    score += 10 if properties["fracture_toughness"] else 0
    xrd_score = 5 if xrd_mode in ("peaks", "peaks_and_texture") else (
        2 if xrd_mode == "texture_only" else 0
    )
    score += xrd_score
    kic_score = (
        5 if kic_standard == "explicit_astm_e399" else
        2 if kic_standard == "alternative_astm_e1820" else
        1 if kic_standard == "standard_not_reported" else 0
    )
    score += kic_score

    property_names = (
        "tensile_strength",
        "yield_strength",
        "elongation",
        "impact",
        "fracture_toughness",
    )
    available_properties = [
        name for name in property_names if properties[name]
    ]
    missing_properties = [
        name for name in property_names if not properties[name]
    ]
    if source["status"] == "explicit_additive_or_powder":
        inclusion_status = "exclude_process_mismatch"
        included = False
        review_flags = ["explicit_additive_or_powder_evidence"]
        recommendation = inclusion_status
    elif source["status"] == "explicit_conventional":
        inclusion_status = "included_source_confirmed"
        included = True
        review_flags = []
        recommendation = inclusion_status
    elif source["status"] == "likely_conventional_wrought":
        inclusion_status = "included_with_source_caveat"
        included = True
        review_flags = [
            "melt_source_not_reported",
            "conventional_wrought_evidence_only",
        ]
        recommendation = inclusion_status
    else:
        inclusion_status = "manual_source_review"
        included = False
        review_flags = ["source_evidence_mixed_or_unclear"]
        recommendation = inclusion_status
    measurement_readiness = (
        "image_source_pending" if images["image_count"] == 0
        else "visual_tasks_available"
    )

    return {
        "score": min(100, score),
        "score_breakdown": {
            "material_source": source_score,
            "images": image_score,
            "methods": method_score,
            "tensile": 10 if properties["tensile_strength"] else 0,
            "impact": 10 if properties["impact"] else 0,
            "fracture_toughness": 10 if properties["fracture_toughness"] else 0,
            "xrd": xrd_score,
            "kic_validity": kic_score,
        },
        "recommendation": recommendation,
        "inclusion_status": inclusion_status,
        "included": included,
        "review_flags": review_flags,
        "data_coverage": {
            "available_properties": available_properties,
            "missing_properties": missing_properties,
            "missing_value_policy": "not_reported",
            "missing_properties_are_not_exclusion_criteria": True,
        },
        "measurement_readiness": measurement_readiness,
        "material_source": source,
        "images": images,
        "modalities": modalities,
        "properties": properties,
        "methods": methods,
        "orientations": orientations,
        "xrd_mode": xrd_mode,
        "kic_standard": kic_standard,
        "kic_validity_evidence": kic_validity,
        "notice": (
            "Screening score is a prioritization aid only. It is not extraction "
            "accuracy, scientific validation or training-readiness certification."
        ),
    }
