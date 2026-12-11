import json

import pytest
from pydantic import ValidationError

from backend.core.contracts import (
    DocumentMetadata,
    ExtractionTable,
    FigureAxis,
    FigurePeakMetrics,
    FigurePlot,
    FigureSeries,
    TableColumn,
)
from backend.core.profiles import load_profile, load_registry


def test_extraction_table_requires_rectangular_rows():
    with pytest.raises(ValidationError, match='expected 2'):
        ExtractionTable(
            table_id='T1',
            page=1,
            columns=[TableColumn(label='A'), TableColumn(label='B')],
            rows=[['1']],
        )


def test_document_metadata_keeps_profile_neutral_identity():
    document = DocumentMetadata(document_id='paper-1', source_name='paper.pdf')

    assert document.document_id == 'paper-1'
    assert document.metadata == {}


def test_profile_registry_loads_active_titanium_and_planned_iron():
    from pathlib import Path

    registry = load_registry(Path('profiles'))

    assert registry['titanium'].status == 'active'
    assert registry['titanium'].version == '0.1.0'
    assert registry['iron'].status == 'planned'
    assert 'tifm_export' in registry['titanium'].capabilities


def test_profile_rejects_identity_that_does_not_match_directory(tmp_path):
    root = tmp_path / 'profiles'
    folder = root / 'wrong-name'
    folder.mkdir(parents=True)
    path = folder / 'profile.json'
    path.write_text(json.dumps({
        'schema_version': 'paper-profile/1',
        'id': 'different',
        'version': '1',
        'display_name': 'Different',
        'material_family': 'metal',
        'status': 'planned',
        'capabilities': [],
        'contracts': {},
        'prompts': {},
        'notes': '',
    }), encoding='utf-8')

    with pytest.raises(ValueError, match='does not match directory'):
        load_profile(path)


def test_figure_plot_rejects_unknown_axis_and_duplicate_series_ids():
    axis = FigureAxis(axis_id='x', title='2-theta', unit='deg', scale='linear')
    with pytest.raises(ValidationError, match='unknown axis'):
        FigurePlot(
            plot_id='plot-1',
            axes=[axis],
            series=[FigureSeries(series_id='peaks', x_axis_id='missing')],
        )

    with pytest.raises(ValidationError, match='series IDs must be unique'):
        FigurePlot(
            plot_id='plot-1',
            axes=[axis],
            series=[
                FigureSeries(series_id='peaks', x_axis_id='x'),
                FigureSeries(series_id='peaks', x_axis_id='x'),
            ],
        )


def test_peak_metrics_keep_missing_and_measured_values_distinct():
    missing = FigurePeakMetrics()
    assert missing.intensity_value is None
    assert missing.intensity_status == 'not_reported'
    assert missing.fwhm_value is None
    assert missing.fwhm_status == 'not_reported'

    measured = FigurePeakMetrics(
        intensity_value=42,
        intensity_unit='a.u.',
        intensity_basis='relative',
        intensity_status='reported_numeric',
        fwhm_value=0.21,
        fwhm_unit='deg',
        fwhm_status='derived_numeric',
        source_method='digitized_graph',
        confidence='medium',
    )
    assert measured.intensity_value == 42
    assert measured.fwhm_value == 0.21

    with pytest.raises(ValidationError, match='requires a numeric value'):
        FigurePeakMetrics(intensity_status='reported_numeric')
    with pytest.raises(ValidationError, match='conflicts'):
        FigurePeakMetrics(fwhm_value=0.2, fwhm_status='not_reported')
    with pytest.raises(ValidationError, match='intensity_basis'):
        FigurePeakMetrics(
            intensity_value=42,
            intensity_basis='pixel_height',
            intensity_status='derived_numeric',
        )
