"""Portable JSON, CSV and text exports for figure sequence resources."""

import csv
import io
import json

from .contracts import DocumentBundle
from .table_export import FORMATS


def _data(bundle):
    return bundle.model_dump(mode="json") if isinstance(bundle, DocumentBundle) else bundle


def _single_line(value):
    return " ".join(str(value or "").split())


def _compact_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _headers():
    return [
        "figure_id",
        "figure_kind",
        "page",
        "artifact",
        "series_id",
        "series_kind",
        "series_label",
        "point_id",
        "point_role",
        "x",
        "y",
        "x_unit",
        "y_unit",
        "quantity",
        "sample_ids",
        "sample_labels",
        "conditions",
        "pixel_x",
        "pixel_y",
        "pixel_space",
        "source_candidate_id",
        "acquisition",
        "value_status",
        "review_status",
        "evidence_page",
        "evidence_bbox_scope",
        "figure_review_status",
        "axis_review_status",
        "series_review_status",
        "panel_reviewer",
        "row_kind",
        "trace_id",
        "trace_label",
        "segment_id",
        "trace_sample_index",
        "segment_index",
        "segment_start_sample_index",
        "segment_end_sample_index",
        "trace_channel",
        "trace_method",
        "trace_uncertainty_px",
        "trace_geometry_quality",
        "trace_gap_id",
        "trace_gap_kind",
        "trace_gap_start_pixel_x",
        "trace_gap_end_pixel_x",
        "trace_review_status",
        "trace_reviewer",
        "trace_note",
        "artifact_sha256",
        "trace_source_sha256",
        "peak_position_2theta",
        "peak_intensity",
        "peak_intensity_unit",
        "peak_intensity_basis",
        "peak_intensity_status",
        "peak_fwhm_2theta",
        "peak_fwhm_unit",
        "peak_fwhm_status",
        "peak_source_method",
        "peak_confidence",
        "peak_confidence_note",
        "peak_review_status",
    ]


def _rows(data):
    result = []
    for figure in data.get("figures") or []:
        plot = figure.get("plot") or {}
        axes = {axis["axis_id"]: axis for axis in plot.get("axes") or []}
        for series in plot.get("series") or []:
            x_axis = axes.get(series.get("x_axis_id")) or {}
            y_axis = axes.get(series.get("y_axis_id")) or {}
            points = series.get("points") or []
            traces = series.get("traces") or []

            def row_for(*, row_kind, point=None, trace=None, segment=None, gap=None):
                point = point or {}
                trace = trace or {}
                segment = segment or {}
                gap = gap or {}
                evidence = point.get("evidence") or figure.get("evidence") or []
                trace_review = trace.get("review") or {}
                peak = point.get("peak") or {}
                return [
                    figure.get("figure_id"),
                    figure.get("kind"),
                    figure.get("page"),
                    figure.get("artifact"),
                    series.get("series_id"),
                    series.get("kind"),
                    series.get("label"),
                    point.get("point_id"),
                    point.get("point_role") or row_kind,
                    point.get("x"),
                    point.get("y"),
                    x_axis.get("unit"),
                    y_axis.get("unit"),
                    point.get("quantity"),
                    ";".join(point.get("sample_ids") or series.get("sample_ids") or []),
                    ";".join(point.get("sample_labels") or series.get("sample_labels") or []),
                    _compact_json(point.get("conditions") or series.get("conditions") or {}),
                    point.get("pixel_x"),
                    point.get("pixel_y"),
                    plot.get("pixel_space"),
                    point.get("source_candidate_id"),
                    point.get("acquisition") or ("local_pixel_algorithm" if trace else None),
                    point.get("value_status"),
                    (point.get("review") or {}).get("status")
                    if point
                    else trace_review.get("status") or series.get("review", {}).get("status"),
                    evidence[0].get("page") if evidence else None,
                    evidence[0].get("bbox_scope") if evidence else None,
                    (figure.get("review") or {}).get("status"),
                    (x_axis.get("review") or {}).get("status"),
                    (series.get("review") or {}).get("status"),
                    (figure.get("review") or {}).get("reviewer"),
                    row_kind,
                    trace.get("trace_id"),
                    trace.get("label"),
                    segment.get("segment_id"),
                    point.get("sample_index"),
                    segment.get("segment_index"),
                    segment.get("start_sample_index"),
                    segment.get("end_sample_index"),
                    trace.get("channel"),
                    trace.get("method"),
                    trace.get("uncertainty_px"),
                    trace.get("geometry_quality"),
                    gap.get("gap_id"),
                    gap.get("kind"),
                    gap.get("start_pixel_x"),
                    gap.get("end_pixel_x"),
                    trace_review.get("status"),
                    trace_review.get("reviewer"),
                    trace_review.get("note"),
                    figure.get("artifact_sha256"),
                    trace.get("source_sha256"),
                    point.get("x") if peak else None,
                    peak.get("intensity_value"),
                    peak.get("intensity_unit"),
                    peak.get("intensity_basis"),
                    peak.get("intensity_status"),
                    peak.get("fwhm_value"),
                    peak.get("fwhm_unit"),
                    peak.get("fwhm_status"),
                    peak.get("source_method"),
                    peak.get("confidence"),
                    peak.get("confidence_note"),
                    (peak.get("review") or {}).get("status"),
                ]

            for point in points:
                result.append(row_for(row_kind="point", point=point))
            for trace in traces:
                for segment in trace.get("segments") or []:
                    for point in segment.get("points") or []:
                        result.append(
                            row_for(
                                row_kind="trace_sample",
                                point=point,
                                trace=trace,
                                segment=segment,
                            )
                        )
                for gap in trace.get("gaps") or []:
                    result.append(
                        row_for(row_kind="trace_gap", trace=trace, gap=gap)
                    )
            if not points and not traces:
                result.append(row_for(row_kind="series"))
    return result


def serialize(bundle, format_name):
    normalized_format = str(format_name).casefold().strip()
    if normalized_format not in FORMATS:
        raise ValueError(f"Unsupported figure export format: {format_name}")
    data = _data(bundle)
    if not data.get("figures"):
        raise ValueError("No figure sequence resources are available.")
    if normalized_format == "json":
        return (
            json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode("utf-8")
    headers = _headers()
    rows = _rows(data)
    if normalized_format == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(rows)
        return output.getvalue().encode("utf-8")
    if normalized_format == "md":
        display = [
            "figure_id",
            "series_label",
            "point_id",
            "point_role",
            "x",
            "y",
            "x_unit",
            "y_unit",
            "review_status",
            "row_kind",
            "trace_id",
            "segment_id",
            "trace_sample_index",
            "trace_review_status",
            "peak_position_2theta",
            "peak_intensity",
            "peak_fwhm_2theta",
            "peak_source_method",
            "peak_confidence",
        ]
        positions = [headers.index(name) for name in display]
        lines = [
            "# Figure sequence records",
            "",
            "| " + " | ".join(display) + " |",
            "| " + " | ".join("---" for _ in display) + " |",
        ]
        lines.extend(
            "| "
            + " | ".join(
                _single_line(row[position]).replace("|", "\\|")
                for position in positions
            )
            + " |"
            for row in rows
        )
        return ("\n".join(lines) + "\n").encode("utf-8")
    lines = [
        f"# document_id={data['document']['document_id']}",
        f"# figure_count={len(data['figures'])}",
        "\t".join(headers),
    ]
    lines.extend("\t".join(_single_line(value) for value in row) for row in rows)
    return ("\n".join(lines) + "\n").encode("utf-8")
