import pytest

from scripts.organize_paper_downloads import figure_captions, figure_from_name


@pytest.mark.parametrize(
    "name,expected",
    [
        ("1-s2.0-S0264127519303363-gr12_lrg.jpg", ("figure", 12)),
        ("1-s2.0-S0264127519303363-ga1_lrg.jpg", ("graphical_abstract", None)),
        ("1-s2.0-S0264127519303363-fx1_lrg.jpg", ("graphical_abstract", None)),
        ("materials-16-07393-g007.png", ("figure", 7)),
        ("fmats-07-00110-g0008.webp", ("figure", 8)),
        ("random-download.png", ("unknown", None)),
    ],
)
def test_publisher_asset_names(name, expected):
    assert figure_from_name(name) == expected


def test_figure_captions_keep_first_candidate_per_number():
    text = (
        "Fig. 1. Microstructure after quenching. "
        "Figure 2. Tensile curves and Table 1. "
        "As shown in Fig. 1, the same state appears again."
    )
    captions = figure_captions(text)
    assert set(captions) == {1, 2}
    assert captions[1].startswith("Fig. 1.")
    assert captions[2].startswith("Figure 2.")
