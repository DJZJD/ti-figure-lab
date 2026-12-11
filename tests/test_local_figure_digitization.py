from PIL import Image, ImageDraw

from backend.local_figure_digitization import (
    bar_top_row,
    linear_value,
    marker_row_from_density,
    marker_row_from_profile,
)


def test_linear_value_interpolates_reviewed_ticks():
    ticks = [(100, 0), (50, 10), (0, 20)]
    assert linear_value(50, ticks) == 10
    assert linear_value(75, ticks) == 5
    assert linear_value(-10, ticks, extrapolate=True) == 22


def test_bar_top_row_detects_full_width_edge():
    image = Image.new("RGB", (80, 80), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 25, 60, 70), fill=(90, 90, 90))
    assert bar_top_row(image, 20, 60, 10, 70) == 25


def test_marker_helpers_detect_synthetic_marker_center():
    image = Image.new("RGB", (60, 60), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((25, 27, 35, 37), fill=(255, 0, 0))

    red = lambda pixel: pixel[0] > 200 and pixel[1] < 80 and pixel[2] < 80

    assert marker_row_from_density(image, 25, 35, 10, 50, red, radius=4) == 32
    assert marker_row_from_profile(image, 25, 35, 10, 50, red) == 32
