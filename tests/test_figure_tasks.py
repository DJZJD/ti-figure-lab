import pytest

from backend.figure_tasks import classify_figure


@pytest.mark.parametrize(
    "caption,expected",
    [
        ("Fig. 1. SEM micrograph with a 10 um scale bar", ("sem_image", "micrograph_region_candidate")),
        ("Fig. 2. TEM image and SAED pattern", ("tem_image", "micrograph_region_candidate")),
        ("Fig. 3. X-ray diffraction patterns after annealing", ("xrd_pattern", "xrd_peak_candidate")),
        ("Fig. 4. XRD pole figures and ODF maps", ("texture_map", "texture_analysis_not_2theta")),
        ("Fig. 5. Tensile engineering stress–strain curves", ("graph", "graph_digitization_candidate")),
        ("Fig. 6. Fracture surface morphology", ("fractography", "fracture_surface_review")),
        ("Fig. 7. Schematic of the heat treatment route", ("process_schematic", "process_route_evidence")),
        ("Figure 6 illustrates a comparison of impact toughness among heat treatment systems", ("graph", "graph_digitization_candidate")),
        ("Figure6illustratesacomparisonofimpacttoughness", ("graph", "graph_digitization_candidate")),
    ],
)
def test_figure_classification(caption, expected):
    assert classify_figure(caption) == expected
