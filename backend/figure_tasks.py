"""Classify downloaded figures into local extraction task candidates."""
import re


def classify_figure(caption):
    text = re.sub(r"\s+", " ", caption or "").casefold()
    if any(term in text for term in (
        "schematic", "process route", "heat treatment route",
        "experimental route", "processing schedule",
    )):
        return "process_schematic", "process_route_evidence"
    if any(term in text for term in (
        "pole figure", "pole figures", "odf", "orientation distribution",
        "texture",
    )):
        return "texture_map", "texture_analysis_not_2theta"
    if any(term in text for term in (
        "x-ray diffraction", "xrd", "diffraction pattern",
        "diffraction patterns", "2theta", "2θ",
    )):
        return "xrd_pattern", "xrd_peak_candidate"
    if "ebsd" in text or "electron backscatter diffraction" in text:
        return "ebsd_map", "ebsd_review"
    if any(term in text for term in (
        "fracture surface", "fractography", "fracture morphology",
    )):
        return "fractography", "fracture_surface_review"
    graph_terms = (
        "stress-strain", "stress strain", "stress–strain", "curve",
        "plot", "relationship between",
    )
    if any(term in text for term in graph_terms) or (
        any(term in text for term in (
            "comparison of", "comparisonof", "as a function of",
            "asafunctionof", "versus", " vs. ",
        ))
        and any(term in text for term in (
            "strength", "toughness", "elongation", "hardness",
            "tensileproperties",
        ))
    ):
        return "graph", "graph_digitization_candidate"
    if re.search(
        r"\btem\b|tem\s+(?:image|micrograph)|transmission electron",
        text,
    ):
        return "tem_image", "micrograph_region_candidate"
    if re.search(
        r"\bsem\b|sem\s+(?:image|micrograph)|scanning electron",
        text,
    ):
        return "sem_image", "micrograph_region_candidate"
    if any(term in text for term in (
        "optical microscope", "optical microscopy", "optical micrograph",
        "om image", "om micrograph",
    )):
        return "om_image", "micrograph_region_candidate"
    if "microstructure" in text:
        return "microstructure_image", "micrograph_region_candidate"
    return "unknown", "manual_figure_review"
