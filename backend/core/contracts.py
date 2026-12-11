"""Core extraction records shared by every material profile."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


DOCUMENT_BUNDLE_SCHEMA = "paper-extraction-document/1"


class CoreModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class EvidenceRef(CoreModel):
    artifact: str = Field(min_length=1, max_length=300)
    page: int | None = Field(default=None, ge=1)
    caption: str | None = Field(default=None, max_length=4000)
    bbox: dict[str, float | str] | None = None
    bbox_scope: Literal["none", "page", "table", "cell", "region"] = "none"
    page_image_url: str | None = Field(default=None, max_length=1000)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    record_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    note: str = Field(default="", max_length=4000)


class ReviewState(CoreModel):
    status: Literal[
        "unreviewed",
        "draft",
        "source_checked_structure",
        "source_checked_values",
        "approved",
        "rejected",
        "deferred",
    ] = "unreviewed"
    revision: int = Field(default=0, ge=0)
    record_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    scope: str = Field(default="", max_length=300)
    reviewer: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=4000)


class TableColumn(CoreModel):
    label: str = Field(min_length=1, max_length=200)
    unit: str = Field(default="", max_length=80)
    field_path: str | None = Field(default=None, max_length=300)


class CellEvidenceRef(CoreModel):
    row_index: int = Field(ge=0)
    column_index: int = Field(ge=0)
    evidence: EvidenceRef
    review: ReviewState = Field(default_factory=ReviewState)


class ExtractionTable(CoreModel):
    table_id: str = Field(min_length=1, max_length=120)
    page: int = Field(ge=1)
    table_number: int | None = Field(default=None, ge=1)
    caption: str | None = Field(default=None, max_length=4000)
    columns: list[TableColumn] = Field(min_length=1, max_length=100)
    rows: list[list[str]] = Field(default_factory=list, max_length=10000)
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=50)
    cell_evidence: list[CellEvidenceRef] = Field(default_factory=list, max_length=200000)
    review: ReviewState = Field(default_factory=ReviewState)
    warnings: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_rectangular_rows(self):
        width = len(self.columns)
        for index, row in enumerate(self.rows, start=1):
            if len(row) != width:
                raise ValueError(
                    f"Table row {index} has {len(row)} cells; expected {width}."
                )
            if any(len(cell) > 4000 for cell in row):
                raise ValueError(f"Table row {index} contains an oversized cell.")
        return self


class ExtractionRecord(CoreModel):
    record_id: str = Field(min_length=1, max_length=160)
    table_id: str | None = Field(default=None, max_length=120)
    row_index: int | None = Field(default=None, ge=0)
    column_index: int | None = Field(default=None, ge=0)
    quantity: str = Field(default="", max_length=300)
    field_path: str | None = Field(default=None, max_length=300)
    raw_value: str = Field(default="", max_length=4000)
    normalized_value: int | float | str | None = None
    value_text: str = Field(default="", max_length=4000)
    unit: str = Field(default="", max_length=120)
    unit_status: Literal["reported", "not_reported", "dimensionless"] = "reported"
    value_status: Literal[
        "reported_numeric",
        "reported_text",
        "not_reported",
        "not_measured",
        "not_applicable",
        "below_detection_limit",
        "deferred",
        "extraction_failed",
        "unknown",
    ] = "unknown"
    uncertainty_text: str = Field(default="", max_length=1000)
    uncertainty_kind: Literal[
        "none", "sd", "se", "ci", "unspecified", "range", "other"
    ] = "none"
    qualifier: Literal["eq", "approx", "gt", "ge", "lt", "le"] = "eq"
    data_origin: Literal[
        "author_reported", "derived", "predicted", "cited", "unknown"
    ] = "author_reported"
    sample_labels: list[str] = Field(default_factory=list, max_length=1000)
    sample_ids: list[str] = Field(default_factory=list, max_length=1000)
    conditions: dict[str, str] = Field(default_factory=dict)
    profile_fields: dict[str, int | float | str | None] = Field(default_factory=dict)
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=100)
    review: ReviewState = Field(default_factory=ReviewState)


class FigureAxisTick(CoreModel):
    tick_id: str = Field(min_length=1, max_length=160)
    value: float
    pixel_x: float | None = Field(default=None, ge=0)
    pixel_y: float | None = Field(default=None, ge=0)
    source_candidate_id: str | None = Field(default=None, max_length=160)
    label: str = Field(default="", max_length=300)
    review: ReviewState = Field(default_factory=ReviewState)


class FigureAxis(CoreModel):
    axis_id: str = Field(min_length=1, max_length=120)
    title: str = Field(default="Unknown axis", min_length=1, max_length=300)
    unit: str = Field(default="", max_length=120)
    scale: Literal["linear", "log10", "categorical", "unknown"] = "unknown"
    ticks: list[FigureAxisTick] = Field(default_factory=list, max_length=100)
    warnings: list[str] = Field(default_factory=list, max_length=100)
    review: ReviewState = Field(default_factory=ReviewState)

    @model_validator(mode="after")
    def unique_ticks(self):
        ids = [tick.tick_id for tick in self.ticks]
        if len(ids) != len(set(ids)):
            raise ValueError("Figure axis tick IDs must be unique.")
        return self


class FigureCalibrationCheck(CoreModel):
    check_id: str = Field(min_length=1, max_length=160)
    axis_id: str | None = Field(default=None, max_length=120)
    check_tick_id: str | None = Field(default=None, max_length=160)
    observed_value: float | None = None
    predicted_value: float | None = None
    pixel_residual: float | None = Field(default=None, ge=0)
    tolerance_px: float | None = Field(default=None, ge=0)
    meaning: str = Field(default="", max_length=1000)


class FigurePeakMetrics(CoreModel):
    """Optional peak-table fields attached to a point.

    The peak position remains the point's calibrated x value. Intensity and
    FWHM are separate because they can be reported by the paper, read from a
    calibrated plot, or unavailable. Missing values are not zero.
    """

    intensity_value: float | None = Field(default=None, ge=0)
    intensity_unit: str = Field(default="", max_length=80)
    intensity_basis: Literal[
        "absolute", "relative", "normalized", "not_applicable", "unknown"
    ] = "unknown"
    intensity_status: Literal[
        "reported_numeric", "derived_numeric", "not_reported", "deferred", "unknown"
    ] = "not_reported"
    fwhm_value: float | None = Field(default=None, ge=0)
    fwhm_unit: str = Field(default="deg", max_length=80)
    fwhm_status: Literal[
        "reported_numeric", "derived_numeric", "not_reported", "deferred", "unknown"
    ] = "not_reported"
    source_method: Literal[
        "reported_table",
        "reported_text",
        "digitized_graph",
        "local_algorithm",
        "model",
        "manual",
        "unknown",
    ] = "unknown"
    confidence: Literal["high", "medium", "low", "unassessed"] = "unassessed"
    confidence_note: str = Field(default="", max_length=2000)
    note: str = Field(default="", max_length=4000)
    review: ReviewState = Field(default_factory=ReviewState)

    @model_validator(mode="after")
    def validate_missing_values(self):
        for label, value, status in (
            ("intensity", self.intensity_value, self.intensity_status),
            ("FWHM", self.fwhm_value, self.fwhm_status),
        ):
            if status in ("reported_numeric", "derived_numeric") and value is None:
                raise ValueError(f"Peak {label} status requires a numeric value.")
            if status in ("not_reported", "deferred") and value is not None:
                raise ValueError(f"Peak {label} value conflicts with its missing/deferred status.")
        return self


class FigurePoint(CoreModel):
    point_id: str = Field(min_length=1, max_length=160)
    point_role: Literal[
        "marker", "curve_sample", "peak", "peak_candidate", "bar", "other"
    ] = "other"
    x: float | None = None
    y: float | None = None
    pixel_x: float | None = Field(default=None, ge=0)
    pixel_y: float | None = Field(default=None, ge=0)
    quantity: str = Field(default="", max_length=300)
    sample_labels: list[str] = Field(default_factory=list, max_length=1000)
    sample_ids: list[str] = Field(default_factory=list, max_length=1000)
    conditions: dict[str, str] = Field(default_factory=dict)
    acquisition: Literal[
        "manual",
        "model",
        "model_selected_local_candidate",
        "local_pixel_algorithm",
        "derived",
        "reported",
        "unknown",
    ] = "unknown"
    value_status: Literal[
        "reported_numeric",
        "reported_text",
        "derived_numeric",
        "not_reported",
        "deferred",
        "extraction_failed",
        "unknown",
    ] = "unknown"
    source_candidate_id: str | None = Field(default=None, max_length=160)
    peak: FigurePeakMetrics | None = None
    note: str = Field(default="", max_length=4000)
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=20)
    review: ReviewState = Field(default_factory=ReviewState)

    @model_validator(mode="after")
    def preserve_some_locator(self):
        if self.x is None and self.y is None and self.pixel_x is None and self.pixel_y is None:
            raise ValueError("A figure point needs a numeric or pixel locator.")
        return self


class FigureTracePoint(CoreModel):
    """One column-wise sample along a digitized continuous trace.

    Trace samples are extraction geometry, not independent experimental
    observations. Pixel coordinates are always retained; calibrated values
    are present only when the corresponding axis has a usable calibration.
    """

    sample_index: int = Field(ge=0)
    pixel_x: float = Field(ge=0)
    pixel_y: float = Field(ge=0)
    x: float | None = None
    y: float | None = None
    uncertainty_px: float | None = Field(default=None, ge=0)
    value_status: Literal[
        "calibrated",
        "x_only",
        "pixel_only",
        "outside_calibration",
    ] = "pixel_only"
    flags: list[str] = Field(default_factory=list, max_length=20)


class FigureTraceSegment(CoreModel):
    segment_id: str = Field(min_length=1, max_length=160)
    segment_index: int = Field(ge=0)
    start_sample_index: int = Field(ge=0)
    end_sample_index: int = Field(ge=0)
    points: list[FigureTracePoint] = Field(min_length=2, max_length=100000)

    @model_validator(mode="after")
    def validate_order_and_bounds(self):
        if self.start_sample_index != self.points[0].sample_index:
            raise ValueError("Trace segment start does not match its first sample.")
        if self.end_sample_index != self.points[-1].sample_index:
            raise ValueError("Trace segment end does not match its last sample.")
        indices = [point.sample_index for point in self.points]
        if any(left >= right for left, right in zip(indices, indices[1:])):
            raise ValueError("Trace sample indices must increase within a segment.")
        return self


class FigureTraceGap(CoreModel):
    gap_id: str = Field(min_length=1, max_length=160)
    kind: Literal[
        "missing_ink",
        "occlusion",
        "color_ambiguity",
        "overlap",
        "axis_overlap",
        "short_segment",
        "other",
    ] = "missing_ink"
    start_pixel_x: float = Field(ge=0)
    end_pixel_x: float = Field(ge=0)
    note: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def validate_gap_extent(self):
        if self.end_pixel_x < self.start_pixel_x:
            raise ValueError("Trace gap end cannot precede its start.")
        return self


class FigureTrace(CoreModel):
    trace_id: str = Field(min_length=1, max_length=160)
    label: str = Field(default="", max_length=500)
    channel: str = Field(default="dark", max_length=80)
    method: str = Field(min_length=1, max_length=1000)
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    segments: list[FigureTraceSegment] = Field(min_length=1, max_length=500)
    gaps: list[FigureTraceGap] = Field(default_factory=list, max_length=2000)
    bbox_px: list[float] | None = Field(default=None, min_length=4, max_length=4)
    geometry_quality: float | None = Field(default=None, ge=0, le=1)
    uncertainty_px: float | None = Field(default=None, ge=0)
    warnings: list[str] = Field(default_factory=list, max_length=100)
    review: ReviewState = Field(default_factory=ReviewState)

    @model_validator(mode="after")
    def unique_trace_members(self):
        segment_ids = [segment.segment_id for segment in self.segments]
        if len(segment_ids) != len(set(segment_ids)):
            raise ValueError("Trace segment IDs must be unique within a trace.")
        sample_count = sum(len(segment.points) for segment in self.segments)
        if sample_count > 100000:
            raise ValueError("A trace contains too many samples.")
        return self


class FigureSeries(CoreModel):
    series_id: str = Field(min_length=1, max_length=160)
    label: str = Field(default="", max_length=500)
    kind: Literal[
        "marker_series",
        "curve",
        "spectrum",
        "peak_list",
        "peak_candidates",
        "bar_series",
        "other",
    ] = "other"
    x_axis_id: str | None = Field(default=None, max_length=120)
    y_axis_id: str | None = Field(default=None, max_length=120)
    sample_labels: list[str] = Field(default_factory=list, max_length=1000)
    sample_ids: list[str] = Field(default_factory=list, max_length=1000)
    conditions: dict[str, str] = Field(default_factory=dict)
    points: list[FigurePoint] = Field(default_factory=list, max_length=100000)
    traces: list[FigureTrace] = Field(default_factory=list, max_length=1000)
    warnings: list[str] = Field(default_factory=list, max_length=100)
    review: ReviewState = Field(default_factory=ReviewState)

    @model_validator(mode="after")
    def unique_points(self):
        ids = [point.point_id for point in self.points]
        if len(ids) != len(set(ids)):
            raise ValueError("Figure point IDs must be unique within a series.")
        trace_ids = [trace.trace_id for trace in self.traces]
        if len(trace_ids) != len(set(trace_ids)):
            raise ValueError("Figure trace IDs must be unique within a series.")
        return self


class FigurePlot(CoreModel):
    plot_id: str = Field(min_length=1, max_length=160)
    kind: Literal[
        "marker_plot",
        "line_plot",
        "spectrum",
        "xrd_pattern",
        "bar_chart",
        "other",
    ] = "other"
    pixel_space: Literal[
        "crop", "page_render", "pdf_page", "normalized_1000", "unknown"
    ] = "unknown"
    source_region: dict[str, float | str] | None = None
    axes: list[FigureAxis] = Field(default_factory=list, max_length=10)
    series: list[FigureSeries] = Field(default_factory=list, max_length=1000)
    calibration_checks: list[FigureCalibrationCheck] = Field(
        default_factory=list, max_length=100
    )
    warnings: list[str] = Field(default_factory=list, max_length=100)
    review: ReviewState = Field(default_factory=ReviewState)

    @model_validator(mode="after")
    def validate_references_and_ids(self):
        axis_ids = [axis.axis_id for axis in self.axes]
        if len(axis_ids) != len(set(axis_ids)):
            raise ValueError("Figure axis IDs must be unique within a plot.")
        series_ids = [series.series_id for series in self.series]
        if len(series_ids) != len(set(series_ids)):
            raise ValueError("Figure series IDs must be unique within a plot.")
        known_axes = set(axis_ids)
        for series in self.series:
            for axis_id in (series.x_axis_id, series.y_axis_id):
                if axis_id is not None and axis_id not in known_axes:
                    raise ValueError(
                        f"Figure series {series.series_id} references an unknown axis."
                    )
        return self


class FigureResource(CoreModel):
    figure_id: str = Field(min_length=1, max_length=160)
    page: int | None = Field(default=None, ge=1)
    caption: str | None = Field(default=None, max_length=4000)
    kind: str = Field(default="unknown", max_length=100)
    artifact: str = Field(default="", max_length=1000)
    artifact_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    width_px: int | None = Field(default=None, ge=1)
    height_px: int | None = Field(default=None, ge=1)
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=100)
    plot: FigurePlot | None = None
    review: ReviewState = Field(default_factory=ReviewState)


class DocumentMetadata(CoreModel):
    document_id: str = Field(min_length=1, max_length=160)
    title: str | None = Field(default=None, max_length=4000)
    doi: str | None = Field(default=None, max_length=300)
    source_name: str | None = Field(default=None, max_length=1000)
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    metadata: dict[str, str] = Field(default_factory=dict)


class DocumentBundle(CoreModel):
    schema_version: Literal["paper-extraction-document/1"] = (
        DOCUMENT_BUNDLE_SCHEMA
    )
    document: DocumentMetadata
    profile_id: str | None = Field(default=None, max_length=100)
    profile_version: str | None = Field(default=None, max_length=100)
    tables: list[ExtractionTable] = Field(default_factory=list, max_length=1000)
    figures: list[FigureResource] = Field(default_factory=list, max_length=5000)
    records: list[ExtractionRecord] = Field(default_factory=list, max_length=100000)
    warnings: list[str] = Field(default_factory=list, max_length=1000)
