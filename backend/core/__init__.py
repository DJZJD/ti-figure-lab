"""Material-agnostic contracts and profile support for paper extraction."""

from .contracts import (
    CellEvidenceRef,
    DocumentBundle,
    DocumentMetadata,
    EvidenceRef,
    ExtractionRecord,
    ExtractionTable,
    FigureAxis,
    FigureAxisTick,
    FigureCalibrationCheck,
    FigurePlot,
    FigurePoint,
    FigureResource,
    FigureSeries,
    ReviewState,
    TableColumn,
)
from .profiles import ProfileSpec, load_profile, load_registry
from .table_binding import TableBindingRequest, build_bundle, load, record

__all__ = [
    "DocumentBundle",
    "CellEvidenceRef",
    "DocumentMetadata",
    "EvidenceRef",
    "ExtractionRecord",
    "ExtractionTable",
    "FigureAxis",
    "FigureAxisTick",
    "FigureCalibrationCheck",
    "FigurePlot",
    "FigurePoint",
    "FigureResource",
    "FigureSeries",
    "ProfileSpec",
    "ReviewState",
    "TableColumn",
    "TableBindingRequest",
    "build_bundle",
    "load",
    "load_profile",
    "load_registry",
    "record",
]
