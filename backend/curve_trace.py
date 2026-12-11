"""Deterministic local tracing for continuous plot curves and spectra.

The tracer does not infer curve identity, axis labels, or physical meaning. It
works only inside a reviewed crop rectangle and a selected ink channel. Each
connected ink component is sampled once per image column. Missing columns split
the geometry into separate traces; no bridge or interpolation is created over a
gap. Automatic traces remain drafts until a human checks geometry, calibration,
and gap handling.
"""

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from math import ceil, floor
from pathlib import Path
from statistics import median
from typing import Literal
from uuid import uuid4

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .core.contracts import FigureTrace, ReviewState
from .local_figure_digitization import linear_value


TRACE_SCHEMA = "figure-local-trace/1"
TRACE_REVIEW_SCHEMA = "figure-trace-review/1"
TRACE_METHOD = (
    "8-connected ink components within an inset plot rectangle; one median-y "
    "sample per image column; every missing column ends the geometric segment"
)
_COLORS = [(22, 126, 184), (214, 69, 65), (48, 145, 88), (143, 85, 178),
           (224, 143, 45), (72, 160, 165)]


class TraceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    expected_job_revision: int = Field(ge=1)
    channel: Literal[
        "dark", "red", "green", "blue", "magenta", "cyan", "custom"
    ] = "dark"
    target_rgb: tuple[int, int, int] | None = None
    dark_threshold: int = Field(default=110, ge=1, le=254)
    color_tolerance: int = Field(default=150, ge=0, le=765)
    inset_px: int = Field(default=2, ge=0, le=100)
    min_component_width_percent: float = Field(default=5, gt=0, le=100)
    max_traces: int = Field(default=6, ge=1, le=12)
    label: str = Field(default="", max_length=500)

    @field_validator("label")
    @classmethod
    def strip_label(cls, value):
        return value.strip()

    @model_validator(mode="after")
    def validate_custom_color(self):
        if self.channel == "custom" and self.target_rgb is None:
            raise ValueError("A custom trace channel requires target_rgb.")
        if self.target_rgb is not None and any(not 0 <= value <= 255 for value in self.target_rgb):
            raise ValueError("target_rgb values must be in 0..255.")
        return self


class TraceReviewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    expected_job_revision: int = Field(ge=1)
    geometry_checked: bool = False
    calibration_checked: bool = False
    gaps_checked: bool = False
    decision: Literal["save", "reject", "defer"] = "save"
    reviewer: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=4000)

    @field_validator("reviewer", "note")
    @classmethod
    def strip_text(cls, value):
        return value.strip()

    @model_validator(mode="after")
    def require_reviewer(self):
        if not self.reviewer:
            raise ValueError("A reviewer is required for every trace decision.")
        return self


def _now():
    return datetime.now(timezone.utc).isoformat()


def _digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _channel_predicate(settings):
    channel = settings.channel
    target = settings.target_rgb
    tolerance = settings.color_tolerance

    def matches(rgb):
        if channel == "dark":
            return max(rgb) <= settings.dark_threshold
        if channel == "red":
            return rgb[0] >= 90 and rgb[0] - max(rgb[1], rgb[2]) >= 35
        if channel == "green":
            return rgb[1] >= 80 and rgb[1] - max(rgb[0], rgb[2]) >= 30
        if channel == "blue":
            return rgb[2] >= 80 and rgb[2] - max(rgb[0], rgb[1]) >= 30
        if channel == "magenta":
            return min(rgb[0], rgb[2]) >= 80 and min(rgb[0], rgb[2]) - rgb[1] >= 30
        if channel == "cyan":
            return min(rgb[1], rgb[2]) >= 70 and min(rgb[1], rgb[2]) - rgb[0] >= 25
        return target is not None and sum(abs(rgb[i] - target[i]) for i in range(3)) <= tolerance

    return matches


def _pixel_region(plot_bounds, width, height, inset_px):
    """Convert 0..1000 plot bounds into an inset crop-pixel rectangle."""
    left = max(0, ceil(float(plot_bounds["left"]) * width / 1000 + inset_px))
    top = max(0, ceil(float(plot_bounds["top"]) * height / 1000 + inset_px))
    right = min(width - 1, floor(float(plot_bounds["right"]) * width / 1000 - inset_px))
    bottom = min(height - 1, floor(float(plot_bounds["bottom"]) * height / 1000 - inset_px))
    if right - left < 8 or bottom - top < 8:
        raise ValueError("Plot rectangle is too small to trace after axis inset.")
    return left, top, right, bottom


def _components(mask, width, height):
    """Yield 8-connected components from a mutable local mask."""
    for start in range(width * height):
        if mask[start] != 1:
            continue
        mask[start] = 2
        queue = [start]
        points = []
        head = 0
        while head < len(queue):
            index = queue[head]
            head += 1
            x, y = index % width, index // width
            points.append((x, y))
            for nx, ny in (
                (x - 1, y - 1), (x, y - 1), (x + 1, y - 1),
                (x - 1, y), (x + 1, y),
                (x - 1, y + 1), (x, y + 1), (x + 1, y + 1),
            ):
                if 0 <= nx < width and 0 <= ny < height:
                    neighbor = ny * width + nx
                    if mask[neighbor] == 1:
                        mask[neighbor] = 2
                        queue.append(neighbor)
        yield points


def _runs(values, maximum_gap=1):
    ordered = sorted(values)
    if not ordered:
        return []
    result = [[ordered[0]]]
    for value in ordered[1:]:
        if value - result[-1][-1] <= maximum_gap:
            result[-1].append(value)
        else:
            result.append([value])
    return result


def _component_trace(points, region_width, region_height, minimum_width, settings, trace_index):
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    bbox_width = max(xs) - min(xs) + 1
    bbox_height = max(ys) - min(ys) + 1
    area = len(points)
    if bbox_width < minimum_width or area < 4:
        return None, None

    # Long one-pixel rules are frequently axes or grid lines. Refuse them rather
    # than treating an entire plotting frame as a measured curve.
    if bbox_width >= region_width * 0.78 and bbox_height <= 4:
        return None, "Skipped a near-horizontal rule that spans most of the plot."
    if bbox_height >= region_height * 0.78 and bbox_width <= 4:
        return None, "Skipped a near-vertical rule that spans most of the plot."
    if bbox_width * bbox_height > 0 and area / (bbox_width * bbox_height) > 0.72:
        if bbox_height > region_height * 0.08 and bbox_width > region_width * 0.16:
            return None, "Skipped a filled ink region; shaded areas are not treated as a line trace."

    columns = {}
    for x, y in points:
        columns.setdefault(x, []).append(y)
    ordered_columns = sorted(columns)
    multiple_runs = 0
    ambiguous_columns = []
    thicknesses = []
    centers = {}
    for x in ordered_columns:
        values = columns[x]
        thicknesses.append(max(values) - min(values) + 1)
        local_runs = _runs(values, maximum_gap=2)
        if len(local_runs) > 1 and max(run[0] for run in local_runs) - min(run[-1] for run in local_runs) > 5:
            multiple_runs += 1
            ambiguous_columns.append(x)
        centers[x] = median(values)
    ambiguous_fraction = multiple_runs / max(1, len(ordered_columns))
    if ambiguous_fraction > 0.25:
        return None, "Skipped a component with multiple separated strokes in many columns; traces overlap or cross."

    # Find consecutive column ranges. Connected components normally have one,
    # but this keeps the output contract valid if a future mask produces holes.
    column_runs = _runs(ordered_columns, maximum_gap=1)
    segments = []
    sample_index = 0
    for segment_index, column_run in enumerate(column_runs[:500]):
        if len(column_run) < 3:
            continue
        segment_points = []
        for x in column_run:
            segment_points.append({
                "sample_index": sample_index,
                "pixel_x": float(x),
                "pixel_y": float(centers[x]),
                "x": None,
                "y": None,
                "uncertainty_px": None,
                "value_status": "pixel_only",
                "flags": [],
            })
            sample_index += 1
        if len(segment_points) < 2:
            continue
        segments.append({
            "segment_id": f"T{trace_index:02d}-S{len(segments) + 1:03d}",
            "segment_index": len(segments),
            "start_sample_index": segment_points[0]["sample_index"],
            "end_sample_index": segment_points[-1]["sample_index"],
            "points": segment_points,
        })
    if not segments:
        return None, "Skipped a component whose contiguous stroke was too short."

    gaps = []
    for gap_index, run in enumerate(_runs(ambiguous_columns, maximum_gap=1), 1):
        gaps.append({
            "gap_id": f"T{trace_index:02d}-G{gap_index:03d}",
            "kind": "overlap",
            "start_pixel_x": float(run[0]),
            "end_pixel_x": float(run[-1]),
            "note": "Multiple separated ink runs share these columns; the centerline is not uniquely resolved.",
        })
    uncertainty = max(0.5, median(thicknesses) / 2)
    for segment in segments:
        for point in segment["points"]:
            point["uncertainty_px"] = uncertainty

    span_ratio = min(1.0, bbox_width / max(1, region_width))
    coverage = min(1.0, len(ordered_columns) / max(1, bbox_width))
    quality = min(1.0, span_ratio * (0.55 + 0.45 * coverage))
    warnings = []
    if multiple_runs:
        warnings.append(
            f"{multiple_runs} column(s) contain multiple separated strokes; overlap regions remain marked."
        )
    return {
        "trace_id": f"T{trace_index:02d}",
        "label": settings.label or f"{settings.channel} trace {trace_index}",
        "channel": settings.channel,
        "method": TRACE_METHOD,
        "segments": segments,
        "gaps": gaps,
        "geometry_quality": round(quality, 4),
        "uncertainty_px": round(uncertainty, 3),
        "warnings": warnings,
        "bbox_px": [min(xs), min(ys), max(xs), max(ys)],
    }, None


def _axis_ticks(axis, dimension, width, height):
    ticks = []
    for tick in (axis or {}).get("ticks") or []:
        pixel = tick.get(dimension)
        value = tick.get("value")
        if isinstance(pixel, (int, float)) and isinstance(value, (int, float)):
            scale = width if dimension == "x" else height
            ticks.append((float(pixel) * scale / 1000, float(value)))
    return ticks


def _calibrate_payload(payload, plot, width, height):
    x_ticks = _axis_ticks((plot or {}).get("x_axis"), "x", width, height)
    y_ticks = _axis_ticks((plot or {}).get("y_axis"), "y", width, height)
    for trace in payload["traces"]:
        for segment in trace["segments"]:
            for point in segment["points"]:
                x_ok = len(x_ticks) >= 2
                y_ok = len(y_ticks) >= 2
                if x_ok:
                    try:
                        point["x"] = float(linear_value(point["pixel_x"], x_ticks, extrapolate=True))
                        if not min(tick[0] for tick in x_ticks) <= point["pixel_x"] <= max(tick[0] for tick in x_ticks):
                            point["flags"].append("x_extrapolated_within_plot_bounds")
                    except ValueError:
                        point["flags"].append("x_calibration_failed")
                        x_ok = False
                if y_ok:
                    try:
                        point["y"] = float(linear_value(point["pixel_y"], y_ticks, extrapolate=True))
                        if not min(tick[0] for tick in y_ticks) <= point["pixel_y"] <= max(tick[0] for tick in y_ticks):
                            point["flags"].append("y_extrapolated_within_plot_bounds")
                    except ValueError:
                        point["flags"].append("y_calibration_failed")
                        y_ok = False
                point["value_status"] = (
                    "calibrated" if x_ok and y_ok
                    else "x_only" if x_ok
                    else "pixel_only"
                )
        if not y_ticks:
            trace["warnings"].append(
                "No usable y-axis calibration was supplied; y values remain null and only pixel positions are retained."
            )
    return payload


def analyze_image(image, plot, settings, *, source_sha256=None):
    """Trace continuous ink components in a PIL image.

    ``plot`` may be a full paper-figure plot object or only its ``plot_bounds``
    mapping. Bounds use the paper-figure normalized 0..1000 coordinate system.
    The returned dictionary is the portable trace payload, not an approval.
    """
    if isinstance(image, (str, Path)):
        with Image.open(image) as source:
            img = source.convert("RGB")
    else:
        img = image.convert("RGB")
    if img.width * img.height > 5_000_000:
        raise ValueError("Trace image exceeds five million pixels.")
    width, height = img.size
    plot_data = plot if isinstance(plot, dict) and "plot_bounds" in plot else {"plot_bounds": plot}
    plot_bounds = plot_data["plot_bounds"]
    left, top, right, bottom = _pixel_region(plot_bounds, width, height, settings.inset_px)
    region_width, region_height = right - left + 1, bottom - top + 1
    minimum_width = max(3, ceil(region_width * settings.min_component_width_percent / 100))
    matches = _channel_predicate(settings)
    pixels = img.load()
    mask = bytearray(region_width * region_height)
    for y in range(top, bottom + 1):
        row = (y - top) * region_width
        for x in range(left, right + 1):
            if matches(pixels[x, y][:3]):
                mask[row + x - left] = 1

    candidates = []
    warnings = []
    for component in _components(mask, region_width, region_height):
        global_points = [(x + left, y + top) for x, y in component]
        candidate, warning = _component_trace(
            global_points,
            region_width,
            region_height,
            minimum_width,
            settings,
            len(candidates) + 1,
        )
        if candidate:
            candidates.append(candidate)
        elif warning:
            warnings.append(warning)
    candidates.sort(
        key=lambda row: (
            sum(len(segment["points"]) for segment in row["segments"]),
            (row["bbox_px"][2] - row["bbox_px"][0]),
        ),
        reverse=True,
    )
    if len(candidates) > settings.max_traces:
        warnings.append(
            f"Only the {settings.max_traces} widest candidates were retained; shorter components remain unexported."
        )
        candidates = candidates[: settings.max_traces]
    if not candidates:
        raise ValueError(
            "No traceable continuous ink component matched the selected channel. "
            "Try another channel or inspect the crop; no interpolation was attempted."
        )
    for index, candidate in enumerate(candidates, 1):
        old_id = candidate["trace_id"]
        candidate["trace_id"] = f"T{index:02d}"
        for segment in candidate["segments"]:
            segment["segment_id"] = f"T{index:02d}-S{segment['segment_index'] + 1:03d}"
        for gap in candidate["gaps"]:
            gap["gap_id"] = gap["gap_id"].replace(old_id, f"T{index:02d}", 1)
        if not candidate["label"] or candidate["label"].startswith(f"{settings.channel} trace "):
            candidate["label"] = settings.label or f"{settings.channel} trace {index}"
        candidate["source_sha256"] = source_sha256
        candidate["review"] = {
            "schema_version": TRACE_REVIEW_SCHEMA,
            "status": "draft",
            "geometry_checked": False,
            "calibration_checked": False,
            "gaps_checked": False,
            "reviewer": "",
            "note": "Automatic local trace; human checks have not been recorded.",
            "updated_at": None,
            "geometry_sha256": _digest({key: value for key, value in candidate.items() if key != "review"}),
        }

    payload = {
        "schema_version": TRACE_SCHEMA,
        "trace_run_id": uuid4().hex,
        "created_at": _now(),
        "kind": "local_curve_trace",
        "source_sha256": source_sha256,
        "image_width": width,
        "image_height": height,
        "plot_bounds_1000": deepcopy(plot_bounds),
        "plot_region_px": {"left": left, "top": top, "right": right, "bottom": bottom},
        "channel": settings.channel,
        "target_rgb": list(settings.target_rgb) if settings.target_rgb else None,
        "method": TRACE_METHOD,
        "settings": settings.model_dump(exclude={"expected_job_revision"}),
        "traces": candidates,
        "warnings": warnings + [
            "Trace samples are digitized positions, not independent experimental observations.",
            "Every missing column ends a segment; no line is drawn across gaps or occlusions.",
        ],
    }
    return _calibrate_payload(payload, plot_data, width, height)


def render_overlay(image_path, payload, destination):
    with Image.open(image_path) as source:
        img = source.convert("RGB")
    draw = ImageDraw.Draw(img)
    for index, trace in enumerate(payload["traces"]):
        color = _COLORS[index % len(_COLORS)]
        for segment in trace["segments"]:
            points = [(point["pixel_x"], point["pixel_y"]) for point in segment["points"]]
            draw.line(points, fill=color, width=2)
            draw.ellipse((points[0][0] - 3, points[0][1] - 3, points[0][0] + 3, points[0][1] + 3), outline=color, width=2)
            draw.ellipse((points[-1][0] - 3, points[-1][1] - 3, points[-1][0] + 3, points[-1][1] + 3), outline=color, width=2)
        first = trace["segments"][0]["points"][0]
        draw.rectangle((first["pixel_x"] + 4, first["pixel_y"] - 13, first["pixel_x"] + 38, first["pixel_y"] + 2), fill="white")
        draw.text((first["pixel_x"] + 6, first["pixel_y"] - 12), trace["trace_id"], fill=color)
        for gap in trace["gaps"]:
            y = trace["segments"][0]["points"][0]["pixel_y"]
            draw.line((gap["start_pixel_x"], y, gap["end_pixel_x"], y), fill="#a64b2a", width=3)
    img.save(destination)


def summary(payload, *, overlay=None, crop=None):
    return {
        "schema_version": TRACE_SCHEMA,
        "trace_run_id": payload["trace_run_id"],
        "source_sha256": payload["source_sha256"],
        "channel": payload["channel"],
        "method": payload["method"],
        "overlay": overlay,
        "crop": crop,
        "warnings": payload["warnings"],
        "traces": [
            {
                "trace_id": trace["trace_id"],
                "label": trace["label"],
                "segment_count": len(trace["segments"]),
                "sample_count": sum(len(segment["points"]) for segment in trace["segments"]),
                "gap_count": len(trace["gaps"]),
                "geometry_quality": trace["geometry_quality"],
                "uncertainty_px": trace["uncertainty_px"],
                "warnings": trace["warnings"],
                "review": deepcopy(trace["review"]),
            }
            for trace in payload["traces"]
        ],
    }


def load(directory, item):
    metadata = item.get("curve_trace")
    if not isinstance(metadata, dict) or not metadata.get("trace_run_id"):
        return None
    path = Path(directory) / f"trace-{metadata['trace_run_id']}" / "trace.json"
    if not path.is_file():
        raise ValueError("Archived local trace is missing.")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("source_sha256") != metadata.get("source_sha256"):
        raise ValueError("Archived local trace source hash does not match the job summary.")
    return path, payload


def review_trace(payload, trace_id, request):
    trace = next((row for row in payload.get("traces") or [] if row.get("trace_id") == trace_id), None)
    if trace is None:
        raise ValueError("Unknown trace ID.")
    previous = deepcopy(trace.get("review") or {})
    if request.decision == "reject":
        status = "rejected"
    elif request.decision == "defer":
        status = "deferred"
    elif request.geometry_checked and request.calibration_checked and request.gaps_checked:
        status = "reviewed"
    elif request.geometry_checked or request.calibration_checked or request.gaps_checked:
        status = "partial"
    else:
        status = "unreviewed"
    history = list(payload.get("review_history") or [])
    if previous and (
        previous.get("updated_at")
        or previous.get("reviewer")
        or previous.get("status") not in (None, "draft", "unreviewed")
    ):
        history.append(previous)
    review = {
        "schema_version": TRACE_REVIEW_SCHEMA,
        "status": status,
        "geometry_checked": request.geometry_checked,
        "calibration_checked": request.calibration_checked,
        "gaps_checked": request.gaps_checked,
        "reviewer": request.reviewer,
        "note": request.note,
        "updated_at": _now(),
        "geometry_sha256": previous.get("geometry_sha256") or _digest({key: value for key, value in trace.items() if key != "review"}),
    }
    trace["review"] = review
    payload["review_history"] = history[-200:]
    return review


def to_core_trace(trace):
    """Map the local trace review record into the portable core contract."""
    local_review = deepcopy(trace.get("review") or {})
    local_status = local_review.get("status") or "draft"
    status = {
        "reviewed": "approved",
        "partial": "source_checked_structure",
        "rejected": "rejected",
        "deferred": "deferred",
    }.get(local_status, "draft")
    value = deepcopy(trace)
    value["review"] = ReviewState(
        status=status,
        scope="local_trace_geometry_calibration_gap_review",
        note=str(local_review.get("note") or ""),
        reviewer=str(local_review.get("reviewer") or "")[:200],
    ).model_dump(mode="json")
    return FigureTrace.model_validate(value)


def write(directory, payload, overlay_name="trace-overlay.png"):
    directory.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    (directory / "trace.json").write_text(raw, encoding="utf-8")
    return directory / overlay_name


def execute(panel_dir, folder, item, result, settings):
    """Run and archive one local trace attempt for an archived paper panel."""
    panel_dir = Path(panel_dir)
    folder = Path(folder)
    crop_path = panel_dir / "crop.png"
    if not crop_path.is_file():
        raise ValueError("Archived panel crop is missing.")
    source_sha256 = hashlib.sha256(crop_path.read_bytes()).hexdigest()
    expected = (result.get("transform") or {}).get("crop_sha256")
    if expected and expected != source_sha256:
        raise ValueError("Archived panel crop changed before local tracing.")
    plot = result.get("plot") or {}
    bounds = plot.get("plot_bounds") if isinstance(plot, dict) else None
    bounds_source = "saved_plot_bounds"
    if not isinstance(bounds, dict):
        proposal = result.get("proposal") or {}
        bounds = proposal.get("plot_bounds") if isinstance(proposal, dict) else None
        if not isinstance(bounds, dict):
            raise ValueError("Panel result has no usable plot rectangle to trace.")
        plot = {
            "plot_bounds": bounds,
            "x_axis": proposal.get("x_axis"),
            "y_axis": proposal.get("y_axis"),
        }
        bounds_source = "model_proposal_unreviewed"
    payload = analyze_image(crop_path, plot, settings, source_sha256=source_sha256)
    payload["plot_bounds_source"] = bounds_source
    if bounds_source == "model_proposal_unreviewed":
        payload["warnings"].append(
            "Plot bounds came from the model proposal because no saved workspace bounds were available; verify the frame before reviewing this draft trace."
        )
    destination = panel_dir / f"trace-{payload['trace_run_id']}"
    overlay_path = write(destination, payload)
    render_overlay(crop_path, payload, overlay_path)
    crop_relative = str(item.get("crop") or "").replace("\\", "/")
    overlay_relative = overlay_path.relative_to(folder).as_posix()
    item.setdefault("curve_trace_attempts", []).append(payload["trace_run_id"])
    item["curve_trace"] = summary(payload, overlay=overlay_relative, crop=crop_relative)
    return payload, item["curve_trace"]
