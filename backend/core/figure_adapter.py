"""Translate archived graph and XRD results into material-neutral figures."""

from pathlib import Path

from .contracts import (
    DocumentBundle,
    DocumentMetadata,
    EvidenceRef,
    FigureAxis,
    FigureAxisTick,
    FigureCalibrationCheck,
    FigurePeakMetrics,
    FigurePlot,
    FigurePoint,
    FigureResource,
    FigureSeries,
    FigureTrace,
    ReviewState,
)


def _panel_state(panel_review, scope, checked=None):
    review = panel_review or {}
    status = review.get("status") or "unreviewed"
    mapped = {
        "reviewed": "approved",
        "rejected": "rejected",
        "deferred": "deferred",
        "partial": "source_checked_structure",
        "needs_recheck": "draft",
        "unreviewed": "draft",
    }.get(status, "draft")
    if checked is False and mapped != "rejected":
        mapped = "deferred" if mapped == "deferred" else "draft"
    return ReviewState(
        status=mapped,
        revision=max(0, int(review.get("workspace_revision") or 0)),
        scope=scope,
        reviewer=str(review.get("reviewer") or "")[:200],
        note=str(review.get("stale_reason") or review.get("note") or "")[:4000],
    )


def _draft(scope, note="", revision=0):
    return ReviewState(
        status="draft",
        revision=max(0, int(revision or 0)),
        scope=scope,
        note=note,
    )


def _point_review(status, scope, revision=0, panel_review=None):
    panel_status = (panel_review or {}).get("status")
    if panel_status == "rejected":
        normalized = "rejected"
    elif status == "accepted" and panel_status == "reviewed":
        normalized = "approved"
    elif status == "accepted":
        normalized = "source_checked_values"
    else:
        normalized = "draft"
    return ReviewState(
        status=normalized,
        revision=max(0, int(revision or 0)),
        scope=scope,
        reviewer=str((panel_review or {}).get("reviewer") or "")[:200],
    )


def _crop_pixel(point, width, height):
    return dict(
        pixel_x=float(point.get("x", 0)) * width / 1000,
        pixel_y=float(point.get("y", 0)) * height / 1000,
    )


def _page_url(job_id, page):
    return f"/api/paper-jobs/{job_id}/assets/pages/page-{int(page):03d}.png"


def _figure_evidence(job_id, item, transform, artifact, crop_sha256):
    page = int(item.get("page") or transform.get("page") or 1)
    evidence = [
        EvidenceRef(
            artifact=artifact,
            page=page,
            bbox_scope="region",
            sha256=crop_sha256,
            note="Archived crop used for local calibration and sequence extraction.",
        )
    ]
    model_box = transform.get("model_box")
    if isinstance(model_box, dict):
        evidence.append(
            EvidenceRef(
                artifact=f"pages/page-{page:03d}.png",
                page=page,
                bbox={**model_box, "coordinate_space": "normalized_1000"},
                bbox_scope="region",
                page_image_url=_page_url(job_id, page),
                note="Selected figure region on the rendered PDF page.",
            )
        )
    for row in item.get("validated_evidence") or []:
        quote = str(row.get("quote") or "").strip()
        if not quote:
            continue
        evidence.append(
            EvidenceRef(
                artifact=f"pages/page-{int(row.get('page') or page):03d}.png",
                page=int(row.get("page") or page),
                caption=quote,
                bbox_scope="none",
                page_image_url=_page_url(job_id, int(row.get("page") or page)),
                note=f"Validated {row.get('role') or 'source'} quote.",
            )
        )
    return evidence


def _caption(item):
    rows = item.get("validated_evidence") or []
    caption = next((row for row in rows if row.get("role") == "caption"), None)
    if caption:
        return str(caption.get("quote") or "")[:4000] or None
    return None


def _series_id(index):
    return f"series-{index:03d}"


def _graph_acquisition(value):
    return {
        "manual": "manual",
        "model_vision": "model",
        "peak_assist": "local_pixel_algorithm",
        "region_assist": "local_pixel_algorithm",
    }.get(str(value or ""), "unknown")


def _group_points(rows, *, kind, project_revision=0, review_scope, panel_review=None):
    groups = {}
    for row in rows:
        key = (str(row.get("sample_label") or ""), str(row.get("curve_label") or ""))
        groups.setdefault(key, []).append(row)
    series = []
    for index, ((sample, curve), members) in enumerate(groups.items(), 1):
        points = []
        for row in members:
            x = row.get("x")
            y = row.get("y")
            pixel = row.get("pixel") or {}
            point_review = _point_review(
                row.get("status"), review_scope, project_revision, panel_review
            )
            peak = None
            if kind == "xrd_pattern":
                peak_row = row.get("peak") or {}
                peak = FigurePeakMetrics(
                    intensity_value=peak_row.get("intensity_value"),
                    intensity_unit=str(peak_row.get("intensity_unit") or ""),
                    intensity_basis=str(peak_row.get("intensity_basis") or "unknown"),
                    intensity_status=str(
                        peak_row.get("intensity_status") or "not_reported"
                    ),
                    fwhm_value=peak_row.get("fwhm_value"),
                    fwhm_unit=str(peak_row.get("fwhm_unit") or "deg"),
                    fwhm_status=str(peak_row.get("fwhm_status") or "not_reported"),
                    source_method=str(peak_row.get("source_method") or "unknown"),
                    confidence=str(peak_row.get("confidence") or "unassessed"),
                    confidence_note=str(peak_row.get("confidence_note") or "")[:2000],
                    note=str(peak_row.get("note") or "")[:4000],
                    review=point_review,
                )
            points.append(
                FigurePoint(
                    point_id=str(row["id"]),
                    point_role="marker" if kind == "marker_plot" else "peak",
                    x=float(x) if isinstance(x, (int, float)) else None,
                    y=float(y) if isinstance(y, (int, float)) else None,
                    pixel_x=float(pixel["x"]) if "x" in pixel else row.get("pixel_x"),
                    pixel_y=float(pixel["y"]) if "y" in pixel else row.get("pixel_y"),
                    quantity=str(row.get("quantity") or ""),
                    sample_labels=[sample] if sample else [],
                    conditions=dict(row.get("conditions") or {}),
                    acquisition=str(row.get("acquisition") or "unknown"),
                    value_status=str(row.get("value_status") or "unknown"),
                    source_candidate_id=row.get("source_candidate_id"),
                    peak=peak,
                    note=str(row.get("note") or "")[:4000],
                    review=point_review,
                )
            )
        series.append(
            FigureSeries(
                series_id=_series_id(index),
                label=" / ".join(value for value in (sample, curve) if value),
                kind="marker_series" if kind == "marker_plot" else "peak_list",
                x_axis_id="x",
                y_axis_id="y" if kind == "marker_plot" else None,
                sample_labels=[sample] if sample else [],
                points=points,
                review=_panel_state(
                    panel_review,
                    review_scope,
                    checked=(panel_review or {}).get("binding_checked"),
                ),
            )
        )
    return series


def _trace_review(trace):
    local = (trace.get("review") or {}) if isinstance(trace, dict) else {}
    local_status = local.get("status") or "draft"
    status = {
        "reviewed": "approved",
        "partial": "source_checked_structure",
        "rejected": "rejected",
        "deferred": "deferred",
    }.get(local_status, "draft")
    return ReviewState(
        status=status,
        scope="local_trace_geometry_calibration_gap_review",
        reviewer=str(local.get("reviewer") or "")[:200],
        note=str(local.get("note") or "")[:4000],
    )


def _local_trace_series(payload, *, kind):
    if not isinstance(payload, dict):
        return []
    result = []
    for trace in payload.get("traces") or []:
        if not isinstance(trace, dict):
            continue
        core_trace = FigureTrace(
            trace_id=str(trace["trace_id"]),
            label=str(trace.get("label") or ""),
            channel=str(trace.get("channel") or "dark"),
            method=str(trace.get("method") or "local pixel trace"),
            source_sha256=trace.get("source_sha256"),
            segments=trace.get("segments") or [],
            gaps=trace.get("gaps") or [],
            bbox_px=trace.get("bbox_px"),
            geometry_quality=trace.get("geometry_quality"),
            uncertainty_px=trace.get("uncertainty_px"),
            warnings=trace.get("warnings") or [],
            review=_trace_review(trace),
        )
        result.append(
            FigureSeries(
                series_id=f"trace-{core_trace.trace_id}",
                label=core_trace.label,
                kind="spectrum" if kind == "xrd" else "curve",
                x_axis_id="x",
                y_axis_id="y" if kind == "graph" else None,
                traces=[core_trace],
                warnings=[
                    "Dense trace samples are digitized positions, not independent experiments.",
                    *core_trace.warnings,
                ],
                review=core_trace.review,
            )
        )
    return result


def _graph_rows(result, project):
    revision = int((project or {}).get("revision") or 0)
    if project:
        document = project.get("document") or {}
        evaluated = {
            row["id"]: row for row in ((project.get("results") or {}).get("measurements") or [])
        }
        rows = []
        for measurement in document.get("measurements") or []:
            values = (evaluated.get(measurement.get("id")) or {}).get("values") or {}
            point = (measurement.get("points") or [{}])[0]
            rows.append(
                dict(
                    id=measurement.get("id"),
                    x=values.get("x"),
                    y=values.get("y"),
                    pixel=point,
                    sample_label=measurement.get("sample") or "",
                    curve_label=measurement.get("label") or "",
                    acquisition=_graph_acquisition(measurement.get("acquisition")),
                    value_status="reported_numeric" if "x" in values else "unknown",
                    source_candidate_id=measurement.get("id"),
                    status=measurement.get("status") or "needs_review",
                    note=measurement.get("note") or "",
                )
            )
        return rows, revision
    rows = []
    for point in result.get("points") or []:
        rows.append(
            dict(
                id=point.get("id"),
                x=point.get("x"),
                y=point.get("y"),
                pixel=point.get("pixel") or {},
                sample_label=point.get("sample_label") or "",
                curve_label=point.get("curve_label") or "",
                acquisition="model_selected_local_candidate"
                if result.get("pixel_refinement")
                else "model",
                value_status="reported_numeric",
                source_candidate_id=point.get("id"),
                status="needs_review",
                note=point.get("binding_evidence") or "",
            )
        )
    return rows, 0


def _saved_graph_axes(document, result, panel_review=None):
    graph = document.get("graph") or {}
    result_axes = result.get("plot") or {}
    axes = []
    for dimension, axis_id in (("x", "x"), ("y", "y")):
        axis = graph.get(dimension) or {}
        points = axis.get("points") or []
        values = axis.get("values") or []
        read = result_axes.get(f"{dimension}_axis") or {}
        ticks = []
        for index, (point, value) in enumerate(zip(points, values), 1):
            ticks.append(
                FigureAxisTick(
                    tick_id=f"{axis_id}-calibration-{index:03d}",
                    value=float(value),
                    pixel_x=float(point["x"]),
                    pixel_y=float(point["y"]),
                    review=_panel_state(
                        panel_review,
                        "saved_workspace_axis_tick_not_scientific_approval",
                        checked=(panel_review or {}).get("axis_checked"),
                    ),
                )
            )
        axes.append(
            FigureAxis(
                axis_id=axis_id,
                title=str(read.get("title") or f"{axis_id.upper()} axis"),
                unit=str(axis.get("unit") or read.get("unit") or ""),
                scale=str(axis.get("scale") or "linear"),
                ticks=ticks,
                review=_panel_state(
                    panel_review,
                    "saved_workspace_axis_calibration_not_scientific_approval",
                    checked=(panel_review or {}).get("axis_checked"),
                ),
            )
        )
    return axes


def build_graph_figure(*, job_id, run_id, item, result, artifact, project=None, panel_review=None, local_trace=None):
    review_context=dict(panel_review or {})
    project_revision=int((project or {}).get('revision') or 0)
    if project and not review_context.get('workspace_revision'):
        review_context['workspace_revision']=project_revision
    transform = result.get("transform") or {}
    width = int(transform.get("crop_width") or 1)
    height = int(transform.get("crop_height") or 1)
    read_axes = result.get("plot") or {}
    if project:
        axes = _saved_graph_axes(project.get("document") or {}, result, review_context)
    else:
        axes = []
        for dimension, axis_id in (("x", "x"), ("y", "y")):
            read = read_axes.get(f"{dimension}_axis")
            if not isinstance(read, dict):
                continue
            ticks = []
            for index, tick in enumerate(read.get("ticks") or [], 1):
                pixel = _crop_pixel(tick, width, height)
                ticks.append(
                    FigureAxisTick(
                        tick_id=f"{axis_id}-tick-{index:03d}",
                        value=float(tick["value"]),
                        **pixel,
                        review=_panel_state(
                            review_context,
                            "automatic_axis_tick_not_scientifically_approved",
                            checked=review_context.get("axis_checked"),
                        ),
                    )
                )
            axes.append(
                FigureAxis(
                    axis_id=axis_id,
                    title=str(read.get("title") or "Unknown axis"),
                    unit=str(read.get("unit") or ""),
                    scale="linear",
                    ticks=ticks,
                    review=_panel_state(
                        review_context,
                        "automatic_axis_calibration_not_scientifically_approved",
                        checked=review_context.get("axis_checked"),
                    ),
                )
            )
    if len(axes) != 2:
        raise ValueError("Graph result does not contain both calibrated axes.")

    rows, project_revision = _graph_rows(result, project)
    trace_series = _local_trace_series(local_trace, kind="graph")
    if not rows and not trace_series:
        raise ValueError("Graph result contains no reviewable points.")
    scope = "saved_workspace_review_not_scientific_approval" if project else "automatic_graph_geometry_not_scientifically_approved"
    series = _group_points(
        rows,
        kind="marker_plot",
        project_revision=project_revision,
        review_scope=scope,
        panel_review=review_context,
    ) if rows else []
    series.extend(trace_series)
    checks = []
    for dimension, check in (result.get("tick_checks") or {}).items():
        checks.append(
            FigureCalibrationCheck(
                check_id=f"{dimension}-third-tick",
                axis_id=dimension,
                observed_value=float(check["check_tick"]["value"])
                if isinstance(check.get("check_tick"), dict)
                and isinstance(check["check_tick"].get("value"), (int, float))
                else None,
                predicted_value=float(check["predicted_value"])
                if isinstance(check.get("predicted_value"), (int, float))
                else None,
                pixel_residual=float(check["pixel_residual"])
                if isinstance(check.get("pixel_residual"), (int, float))
                else None,
                tolerance_px=float(check.get("tolerance_px") or 3),
                meaning=str(check.get("meaning") or ""),
            )
        )
    plot_review = _panel_state(review_context, scope)
    plot = FigurePlot(
        plot_id=f"graph-{run_id}-{item['id']}",
        kind="line_plot" if trace_series else "marker_plot",
        pixel_space="crop",
        source_region={
            "left": 0,
            "top": 0,
            "right": width,
            "bottom": height,
            "coordinate_space": "crop_pixels",
        },
        axes=axes,
        series=series,
        calibration_checks=checks,
        warnings=list(result.get("model_warnings") or []),
        review=plot_review,
    )
    return FigureResource(
        figure_id=f"{job_id}:graph:{run_id}:{item['id']}",
        page=item.get("page") or transform.get("page"),
        caption=_caption(item),
        kind="curve_plot" if trace_series and not rows else "marker_plot",
        artifact=artifact,
        artifact_sha256=transform.get("crop_sha256"),
        width_px=width,
        height_px=height,
        evidence=_figure_evidence(
            job_id, item, transform, artifact, transform.get("crop_sha256")
        ),
        plot=plot,
        review=plot_review,
    )


def _axis_from_document(document, panel_review=None):
    axis = ((document.get("graph") or {}).get("x") or {})
    points = axis.get("points") or []
    values = axis.get("values") or []
    ticks = []
    for index, (point, value) in enumerate(zip(points, values), 1):
        ticks.append(
            FigureAxisTick(
                tick_id=f"x-calibration-{index:03d}",
                value=float(value),
                pixel_x=float(point["x"]),
                pixel_y=float(point["y"]),
                review=_panel_state(
                    panel_review,
                    "automatic_axis_tick_not_scientifically_approved",
                    checked=(panel_review or {}).get("axis_checked"),
                ),
            )
        )
    return FigureAxis(
        axis_id="x",
        title="2-theta",
        unit=str(axis.get("unit") or "deg"),
        scale=str(axis.get("scale") or "linear"),
        ticks=ticks,
        review=_panel_state(
            panel_review,
            "automatic_axis_calibration_not_scientifically_approved",
            checked=(panel_review or {}).get("axis_checked"),
        ),
    )


def _xrd_axis(result, width, height, panel_review=None):
    proposal = result.get("proposal") or {}
    read = proposal.get("x_axis")
    if isinstance(read, dict):
        ticks = []
        for index, tick in enumerate(read.get("ticks") or [], 1):
            pixel = _crop_pixel(tick, width, height)
            ticks.append(
                FigureAxisTick(
                    tick_id=f"x-tick-{index:03d}",
                    value=float(tick["value"]),
                    **pixel,
                    review=_panel_state(
                        panel_review,
                        "model_axis_tick_pending_review",
                        checked=(panel_review or {}).get("axis_checked"),
                    ),
                )
            )
        return FigureAxis(
            axis_id="x",
            title=str(read.get("title") or "2-theta"),
            unit=str(read.get("unit") or "deg"),
            scale="linear",
            ticks=ticks,
            review=_panel_state(
                panel_review,
                "model_axis_calibration_pending_review",
                checked=(panel_review or {}).get("axis_checked"),
            ),
        )
    return _axis_from_document(result.get("document") or {}, panel_review)


def _method_acquisition(method):
    return {
        "local_candidate_model_binding": "model_selected_local_candidate",
        "local_peak_snap": "local_pixel_algorithm",
        "model_peak": "model",
        "manual": "manual",
    }.get(str(method or ""), "unknown")


def _peak_source_method(method):
    return {
        "local_candidate_model_binding": "model",
        "local_peak_snap": "local_algorithm",
        "model_peak": "model",
        "manual": "manual",
    }.get(str(method or ""), "unknown")


def _xrd_measurement_rows(result, project):
    revision = int((project or {}).get("revision") or 0)
    document = (project or {}).get("document") or result.get("document") or {}
    evaluated = {
        row["id"]: row
        for row in (
            (project or {}).get("results", {}).get("measurements")
            or result.get("measurements")
            or []
        )
    }
    provenance = {row.get("id"): row for row in result.get("provenance") or []}
    rows = []
    for measurement in document.get("measurements") or []:
        ident = measurement.get("id")
        check = evaluated.get(ident) or {}
        values = check.get("values") or {}
        point = (measurement.get("points") or [{}])[0]
        provenance_row = provenance.get(ident) or {}
        rows.append(
            dict(
                id=ident,
                x=values.get("x"),
                y=None,
                pixel=point,
                sample_label=measurement.get("sample") or "",
                curve_label=measurement.get("label") or "",
                acquisition=_method_acquisition(provenance_row.get("method")),
                value_status="derived_numeric" if values.get("x") is not None else "unknown",
                source_candidate_id=ident,
                status=measurement.get("status") or "needs_review",
                note=measurement.get("note") or "",
                quantity="two_theta",
                peak=measurement.get("peak")
                or {
                    "source_method": _peak_source_method(provenance_row.get("method")),
                    "intensity_status": "not_reported",
                    "fwhm_status": "not_reported",
                    "confidence": "unassessed",
                    "confidence_note": "Not reported or reliably read; no value was inferred.",
                },
            )
        )
    return rows, revision


def _xrd_candidate_series(result):
    candidates = ((result.get("calibration_check") or {}).get("image_first_candidates") or [])
    if not candidates:
        return None
    decisions = {
        row.get("candidate_id"): row
        for row in ((result.get("binding") or {}).get("decisions") or [])
    }
    points = []
    for candidate in candidates:
        ident = str(candidate["id"])
        decision = decisions.get(ident)
        if decision:
            review = {
                "reject": ReviewState(
                    status="rejected", scope="candidate_binding_review_not_scientific_approval"
                ),
                "uncertain": ReviewState(
                    status="deferred", scope="candidate_binding_review_not_scientific_approval"
                ),
                "keep": _draft("candidate_binding_review_not_scientific_approval"),
            }[decision["decision"]]
        else:
            review = _draft("unbound_image_first_candidate")
        points.append(
            FigurePoint(
                point_id=ident,
                point_role="peak_candidate",
                x=float(candidate["two_theta_deg"])
                if isinstance(candidate.get("two_theta_deg"), (int, float))
                else None,
                y=None,
                pixel_x=float(candidate["x"]),
                pixel_y=float(candidate["y"]),
                quantity="two_theta",
                sample_labels=[decision["sample_label"]]
                if decision and decision.get("sample_label")
                else [],
                acquisition="local_pixel_algorithm",
                value_status="derived_numeric"
                if isinstance(candidate.get("two_theta_deg"), (int, float))
                else "unknown",
                source_candidate_id=ident,
                note=str((decision or {}).get("evidence") or "Unassigned image-first pixel candidate.")[
                    :4000
                ],
                peak=FigurePeakMetrics(
                    source_method="local_algorithm",
                    intensity_status="not_reported",
                    fwhm_status="not_reported",
                    confidence="unassessed",
                    confidence_note="Pixel candidate only; no intensity or FWHM inferred.",
                    review=review,
                ),
                review=review,
                conditions={},
            )
        )
    return FigureSeries(
        series_id="image-first-candidates",
        label="Image-first XRD peak candidates",
        kind="peak_candidates",
        x_axis_id="x",
        points=points,
        warnings=[
            "Candidate IDs are pixel geometry, not phase identities or accepted scientific peaks."
        ],
        review=_draft("image_first_candidate_list_not_scientifically_approved"),
    )


def build_xrd_figure(*, job_id, run_id, item, result, artifact, project=None, panel_review=None, local_trace=None):
    review_context=dict(panel_review or {})
    project_revision=int((project or {}).get('revision') or 0)
    if project and not review_context.get('workspace_revision'):
        review_context['workspace_revision']=project_revision
    transform = result.get("transform") or {}
    width = int(transform.get("crop_width") or 1)
    height = int(transform.get("crop_height") or 1)
    project_document = (project or {}).get("document") or {}
    if project and (project_document.get("graph") or {}).get("x"):
        axis = _axis_from_document(project_document, review_context)
    else:
        axis = _xrd_axis(result, width, height, review_context)
    rows, project_revision = _xrd_measurement_rows(result, project)
    scope = "saved_workspace_review_not_scientific_approval" if project else "xrd_geometry_pending_review"
    series = (
        _group_points(
            rows,
            kind="xrd_pattern",
            project_revision=project_revision,
            review_scope=scope,
            panel_review=review_context,
        )
        if rows
        else []
    )
    candidates = _xrd_candidate_series(result)
    if candidates:
        series.append(candidates)
    trace_series = _local_trace_series(local_trace, kind="xrd")
    series.extend(trace_series)
    if not series:
        raise ValueError("XRD result contains neither model peaks nor image-first candidates.")
    check = (result.get("calibration_check") or {}).get("x_third_tick") or {}
    checks = []
    if isinstance(check, dict) and check:
        checks.append(
            FigureCalibrationCheck(
                check_id="x-third-tick",
                axis_id="x",
                pixel_residual=float(check["pixel_residual"])
                if isinstance(check.get("pixel_residual"), (int, float))
                else None,
                tolerance_px=3,
                meaning="Internal tick consistency only; not recognition accuracy or uncertainty.",
            )
        )
    review = _panel_state(review_context, scope)
    plot = FigurePlot(
        plot_id=f"xrd-{run_id}-{item['id']}",
        kind="xrd_pattern",
        pixel_space="crop",
        source_region={
            "left": 0,
            "top": 0,
            "right": width,
            "bottom": height,
            "coordinate_space": "crop_pixels",
        },
        axes=[axis],
        series=series,
        calibration_checks=checks,
        warnings=list(result.get("warnings") or []),
        review=review,
    )
    return FigureResource(
        figure_id=f"{job_id}:xrd:{run_id}:{item['id']}",
        page=item.get("page") or transform.get("page"),
        caption=_caption(item),
        kind="xrd_pattern",
        artifact=artifact,
        artifact_sha256=transform.get("crop_sha256"),
        width_px=width,
        height_px=height,
        evidence=_figure_evidence(
            job_id, item, transform, artifact, transform.get("crop_sha256")
        ),
        plot=plot,
        review=review,
    )


def build_document_bundle(job, figures, warnings=None):
    source = job.get("filename")
    return DocumentBundle(
        document=DocumentMetadata(
            document_id=str(job["id"]),
            title=job.get("title") or job.get("paper"),
            doi=job.get("doi"),
            source_name=Path(source).name if isinstance(source, str) and source else None,
            source_sha256=job.get("pdf_sha256"),
            metadata={
                "paper": str(job.get("paper") or ""),
                "figure_evidence_schema": "paper-extraction-document/1",
            },
        ),
        profile_id=job.get("profile_id"),
        profile_version=job.get("profile_version"),
        figures=figures,
        warnings=list(warnings or []),
    )
