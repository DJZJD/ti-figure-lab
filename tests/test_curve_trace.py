from PIL import Image, ImageDraw
import pytest

from backend import curve_trace
from backend.core.contracts import FigureTrace


def settings(**changes):
    values = {
        "expected_job_revision": 1,
        "channel": "dark",
        "dark_threshold": 80,
        "inset_px": 1,
        "min_component_width_percent": 4,
        "max_traces": 6,
    }
    values.update(changes)
    return curve_trace.TraceSettings(**values)


def image_with_curves():
    image = Image.new("RGB", (300, 220), "white")
    draw = ImageDraw.Draw(image)
    draw.line([(40, 70), (80, 80), (115, 65), (120, 66)], fill="black", width=2)
    draw.line([(130, 66), (175, 95), (215, 70), (255, 75)], fill="black", width=2)
    return image


def test_trace_splits_disconnected_ink_and_never_bridges_gap():
    payload = curve_trace.analyze_image(
        image_with_curves(),
        {"left": 100, "top": 100, "right": 900, "bottom": 900},
        settings(),
        source_sha256="a" * 64,
    )

    assert len(payload["traces"]) == 2
    assert all(len(trace["segments"]) == 1 for trace in payload["traces"])
    ordered = sorted(payload["traces"], key=lambda trace: trace["bbox_px"][0])
    first = ordered[0]["segments"][0]["points"]
    second = ordered[1]["segments"][0]["points"]
    assert max(point["pixel_x"] for point in first) < min(point["pixel_x"] for point in second)
    assert all(point["value_status"] == "pixel_only" for point in first)
    assert all(point["y"] is None for point in first)
    assert payload["source_sha256"] == "a" * 64

    for trace in payload["traces"]:
        curve_trace.to_core_trace(trace)


def test_trace_calibrates_x_only_when_y_axis_is_missing():
    plot = {
        "plot_bounds": {"left": 100, "top": 100, "right": 900, "bottom": 900},
        "x_axis": {
            "ticks": [
                {"x": 100, "y": 900, "value": 20},
                {"x": 500, "y": 900, "value": 50},
                {"x": 900, "y": 900, "value": 80},
            ]
        },
    }
    payload = curve_trace.analyze_image(image_with_curves(), plot, settings())
    point = payload["traces"][0]["segments"][0]["points"][0]
    assert point["x"] is not None
    assert point["y"] is None
    assert point["value_status"] == "x_only"


def test_trace_calibrates_both_axes_from_full_plot_object():
    plot = {
        "plot_bounds": {"left": 100, "top": 100, "right": 900, "bottom": 900},
        "x_axis": {
            "ticks": [
                {"x": 100, "y": 900, "value": 20},
                {"x": 500, "y": 900, "value": 50},
                {"x": 900, "y": 900, "value": 80},
            ]
        },
        "y_axis": {
            "ticks": [
                {"x": 100, "y": 900, "value": 0},
                {"x": 100, "y": 500, "value": 50},
                {"x": 100, "y": 100, "value": 100},
            ]
        },
    }
    payload = curve_trace.analyze_image(image_with_curves(), plot, settings())
    point = payload["traces"][0]["segments"][0]["points"][0]
    assert point["x"] is not None
    assert point["y"] is not None
    assert point["value_status"] == "calibrated"


def test_colored_channel_does_not_mix_red_and_blue_traces():
    image = Image.new("RGB", (300, 220), "white")
    draw = ImageDraw.Draw(image)
    draw.line([(40, 60), (90, 40), (140, 65), (210, 45), (260, 60)], fill=(220, 30, 30), width=3)
    draw.line([(40, 150), (90, 130), (140, 155), (210, 135), (260, 150)], fill=(30, 60, 220), width=3)
    bounds = {"left": 100, "top": 100, "right": 900, "bottom": 900}

    red = curve_trace.analyze_image(image, bounds, settings(channel="red"))
    blue = curve_trace.analyze_image(image, bounds, settings(channel="blue"))

    assert len(red["traces"]) == 1
    assert len(blue["traces"]) == 1
    assert red["traces"][0]["bbox_px"][1] < blue["traces"][0]["bbox_px"][1]


def test_long_dark_rule_is_not_exported_as_a_curve():
    image = Image.new("RGB", (300, 220), "white")
    draw = ImageDraw.Draw(image)
    draw.line((30, 100, 270, 100), fill="black", width=1)
    draw.line([(40, 50), (100, 80), (160, 55), (230, 90)], fill="black", width=2)
    payload = curve_trace.analyze_image(
        image,
        {"left": 100, "top": 100, "right": 900, "bottom": 900},
        settings(),
    )
    assert len(payload["traces"]) == 1
    assert any("horizontal rule" in warning for warning in payload["warnings"])


def test_execute_can_trace_an_unreviewed_xrd_proposal_as_explicit_draft(tmp_path):
    panel_dir = tmp_path / "panel-001"
    panel_dir.mkdir()
    image_with_curves().save(panel_dir / "crop.png")
    result = {
        "proposal": {
            "plot_bounds": {"left": 100, "top": 100, "right": 900, "bottom": 900},
            "x_axis": {
                "ticks": [
                    {"x": 100, "y": 900, "value": 20},
                    {"x": 900, "y": 900, "value": 80},
                ]
            },
        }
    }
    item = {"crop": "vision/run/panel-001/crop.png"}
    payload, summary = curve_trace.execute(
        panel_dir, tmp_path, item, result, settings(min_component_width_percent=2)
    )

    assert payload["plot_bounds_source"] == "model_proposal_unreviewed"
    assert payload["traces"][0]["review"]["status"] == "draft"
    assert any("model proposal" in warning for warning in payload["warnings"])
    assert summary["traces"][0]["review"]["status"] == "draft"
    assert (panel_dir / f"trace-{payload['trace_run_id']}" / "trace-overlay.png").is_file()


def test_trace_review_requires_three_checks_and_keeps_history():
    payload = curve_trace.analyze_image(
        image_with_curves(),
        {"left": 100, "top": 100, "right": 900, "bottom": 900},
        settings(),
    )
    trace_id = payload["traces"][0]["trace_id"]
    partial = curve_trace.TraceReviewUpdate(
        expected_job_revision=1,
        geometry_checked=True,
        reviewer="reviewer-a",
        note="Geometry checked only.",
    )
    review = curve_trace.review_trace(payload, trace_id, partial)
    assert review["status"] == "partial"

    complete = curve_trace.TraceReviewUpdate(
        expected_job_revision=2,
        geometry_checked=True,
        calibration_checked=True,
        gaps_checked=True,
        reviewer="reviewer-a",
        note="All checks confirmed.",
    )
    review = curve_trace.review_trace(payload, trace_id, complete)
    assert review["status"] == "reviewed"
    assert len(payload["review_history"]) == 1


def test_trace_contract_rejects_non_increasing_samples():
    point = {
        "sample_index": 0,
        "pixel_x": 1,
        "pixel_y": 1,
        "value_status": "pixel_only",
    }
    with pytest.raises(ValueError):
        FigureTrace.model_validate({
            "trace_id": "T01",
            "method": "fixture",
            "segments": [{
                "segment_id": "S1",
                "segment_index": 0,
                "start_sample_index": 0,
                "end_sample_index": 0,
                "points": [point, {**point, "pixel_x": 2}],
            }],
        })
