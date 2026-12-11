import csv
import io
import json

import pytest

from backend.core import records_export, table_binding


def candidate():
    return {
        'candidate_id': 'C20',
        'table_candidate_id': 'C20-P001-T01',
        'comparison_hash': 'a' * 64,
        'page': 1,
        'table_number': 1,
        'caption': 'Processing and tensile properties.',
        'pdf': 'C20.pdf',
        'integrity_flags': [],
        'docling': {'page_bbox': {'left': 10, 'top': 20, 'right': 900, 'bottom': 700}},
    }


def manual_entry():
    return {
        'manual_entry_id': 'structure-1',
        'revision': 2,
        'table_candidate_id': 'C20-P001-T01',
        'candidate_comparison_hash': 'a' * 64,
        'source_page': 1,
        'source_caption': 'Table 1. Processing and tensile properties.',
        'status': 'source_checked_structure',
        'columns': [
            {'label': 'Aging Temperature', 'unit': 'degC'},
            {'label': 'UTS', 'unit': 'MPa'},
        ],
        'rows': [['500', '1000 +/- 12'], ['550', 'not_reported']],
        'note': 'Checked against page 1.',
        'scope': 'manual_table_structure_not_scientific_value_approval',
        'draft_hash': 'b' * 64,
    }


def request(**updates):
    payload = {
        'expected_comparison_hash': 'a' * 64,
        'expected_draft_hash': 'b' * 64,
        'expected_binding_hash': None,
        'status': 'source_checked_values',
        'sample_column_index': None,
        'profile_id': None,
        'columns': [
            {
                'column_index': 0,
                'role': 'condition',
                'quantity': '',
                'field_path': None,
                'condition_name': 'aging_temperature',
                'unit': None,
            },
            {
                'column_index': 1,
                'role': 'quantity',
                'quantity': 'ultimate_tensile_strength',
                'field_path': 'mechanical.uts',
                'condition_name': '',
                'unit': None,
            },
        ],
        'rows': [
            {'row_index': 0, 'sample_label': 'Alloy-A-500', 'sample_id': '', 'conditions': {}},
            {'row_index': 1, 'sample_label': 'Alloy-A-550', 'sample_id': '', 'conditions': {}},
        ],
        'note': 'Bound every quantity cell to its row and source page.',
    }
    payload.update(updates)
    return table_binding.TableBindingRequest(**payload)


def test_binding_creates_cell_evidence_conditions_and_records(tmp_path):
    saved = table_binding.record(tmp_path, candidate(), manual_entry(), request())
    bundle = table_binding.build_bundle(
        candidate(), manual_entry(), saved, page_image_url='/api/page'
    )
    records = bundle.records

    assert len(records) == 2
    assert len(bundle.tables[0].cell_evidence) == 2
    first, second = records
    assert first.normalized_value == 1000
    assert first.uncertainty_text == '12'
    assert first.uncertainty_kind == 'unspecified'
    assert first.conditions['aging_temperature'] == '500 degC'
    assert first.sample_labels == ['Alloy-A-500']
    assert first.evidence[0].artifact.endswith(':r1:c2')
    assert second.value_status == 'not_reported'
    assert second.normalized_value is None


def test_binding_uses_exact_cell_bbox_and_marks_table_fallback(tmp_path):
    parsed = candidate()
    parsed.update(row_count=2, column_count=2)
    parsed['docling'].update({
        'rows': [['500', '1000 +/- 12'], ['550', 'not_reported']],
        'cells': [
            {
                'start_row_offset_idx': 0,
                'end_row_offset_idx': 1,
                'start_col_offset_idx': 1,
                'end_col_offset_idx': 2,
                'bbox': {
                    'l': 100,
                    't': 200,
                    'r': 180,
                    'b': 220,
                    'coord_origin': 'TOPLEFT',
                },
            },
        ],
    })

    saved = table_binding.record(tmp_path, parsed, manual_entry(), request())
    bundle = table_binding.build_bundle(
        parsed, manual_entry(), saved, page_image_url='/api/page'
    )
    first = bundle.records[0]
    second = bundle.records[1]

    assert first.evidence[0].bbox_scope == 'cell'
    assert first.evidence[0].bbox['l'] == 100.0
    assert first.evidence[0].page_image_url == '/api/page?cell_row=1&cell_column=2'
    assert second.evidence[0].bbox_scope == 'table'
    assert second.evidence[0].bbox == parsed['docling']['page_bbox']


def test_exact_cell_bbox_maps_reviewed_rows_after_parser_header_rows(tmp_path):
    parsed = candidate()
    parsed.update(row_count=2, column_count=2)
    parsed['docling'].update({
        'rows': [['Aging Temperature', 'UTS'], ['500', '1000 +/- 12']],
        'cells': [
            {
                'start_row_offset_idx': 0,
                'end_row_offset_idx': 1,
                'start_col_offset_idx': 0,
                'end_col_offset_idx': 2,
                'column_header': True,
                'bbox': {'l': 90, 't': 100, 'r': 200, 'b': 120},
            },
            {
                'start_row_offset_idx': 1,
                'end_row_offset_idx': 2,
                'start_col_offset_idx': 1,
                'end_col_offset_idx': 2,
                'column_header': False,
                'bbox': {
                    'l': 150,
                    't': 130,
                    'r': 190,
                    'b': 142,
                    'coord_origin': 'TOPLEFT',
                },
            },
        ],
    })
    reviewed = {**manual_entry(), 'rows': [['500', '1000 +/- 12']]}
    row_request = request(rows=[
        {'row_index': 0, 'sample_label': 'Alloy-A-500', 'sample_id': '', 'conditions': {}},
    ])

    saved = table_binding.record(tmp_path, parsed, reviewed, row_request)
    bundle = table_binding.build_bundle(parsed, reviewed, saved)

    evidence = bundle.records[0].evidence[0]
    assert evidence.bbox_scope == 'cell'
    assert evidence.bbox['t'] == 130.0
    assert evidence.bbox['b'] == 142.0


def test_binding_requires_source_checked_structure_and_unique_samples(tmp_path):
    draft = {**manual_entry(), 'status': 'draft'}
    with pytest.raises(ValueError, match='source-checked table structure'):
        table_binding.record(tmp_path, candidate(), draft, request())
    duplicate = request(rows=[
        {'row_index': 0, 'sample_label': 'Same', 'sample_id': '', 'conditions': {}},
        {'row_index': 1, 'sample_label': 'Same', 'sample_id': '', 'conditions': {}},
    ])
    with pytest.raises(ValueError, match='unique'):
        table_binding.record(tmp_path, candidate(), manual_entry(), duplicate)


def test_binding_is_append_only_and_requires_current_hash(tmp_path):
    first = table_binding.record(tmp_path, candidate(), manual_entry(), request())
    with pytest.raises(ValueError, match='hash is required'):
        table_binding.record(
            tmp_path,
            candidate(),
            manual_entry(),
            request(status='draft'),
        )
    second = table_binding.record(
        tmp_path,
        candidate(),
        manual_entry(),
        request(expected_binding_hash=first['binding_hash']),
    )

    assert second['revision'] == 2
    assert second['parent_binding_hash'] == first['binding_hash']
    assert table_binding.load(tmp_path, 'C20-P001-T01') == second


def test_records_export_preserves_status_conditions_and_review(tmp_path):
    saved = table_binding.record(tmp_path, candidate(), manual_entry(), request())
    bundle = table_binding.build_bundle(candidate(), manual_entry(), saved)

    csv_rows = list(csv.reader(io.StringIO(records_export.serialize(bundle, 'csv').decode('utf-8'))))
    assert csv_rows[0][0] == 'record_id'
    assert csv_rows[0][-1] == 'evidence_bbox_scope'
    assert csv_rows[1][5] == 'Alloy-A-500'
    assert csv_rows[2][12] == 'not_reported'

    payload = json.loads(records_export.serialize(bundle, 'json'))
    assert payload['records'][0]['review']['status'] == 'source_checked_values'
    assert payload['tables'][0]['cell_evidence'][0]['row_index'] == 0

    markdown = records_export.serialize(bundle, 'md').decode('utf-8')
    assert '| record_id | sample_id | quantity |' in markdown
    assert 'not_reported' in markdown
