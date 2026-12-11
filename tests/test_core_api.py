import importlib
import sys

from fastapi.testclient import TestClient


def candidate():
    return {
        'candidate_id': 'C14',
        'table_candidate_id': 'C14-P005-T01',
        'comparison_hash': 'a' * 64,
        'page': 5,
        'table_number': 1,
        'caption': 'Lamellar width and mechanical properties.',
        'pdf': 'C14.pdf',
        'integrity_flags': [],
        'docling': {'page_bbox': {'left': 10, 'top': 20, 'right': 900, 'bottom': 700}},
    }


def entry(status='source_checked_structure'):
    return {
        'manual_entry_id': 'entry-1',
        'revision': 2,
        'table_candidate_id': 'C14-P005-T01',
        'candidate_comparison_hash': 'a' * 64,
        'source_page': 5,
        'source_caption': 'Table 1. Lamellar width and mechanical properties.',
        'status': status,
        'columns': [{'label': 'Aging Temperature', 'unit': 'degC'}],
        'rows': [['510']],
        'note': 'Compared with the source page.',
        'scope': 'manual_table_structure_not_scientific_value_approval',
        'draft_hash': 'b' * 64,
    }


def client(tmp_path, monkeypatch, manual_entry):
    monkeypatch.setenv('TIFIGURE_DATA', str(tmp_path / 'data'))
    sys.modules.pop('backend.app', None)
    module = importlib.import_module('backend.app')
    monkeypatch.setattr(module, 'table_candidate_dataset', lambda: {})
    monkeypatch.setattr(module.table_candidate_review, 'find', lambda dataset, ident: candidate())
    monkeypatch.setattr(module.table_manual_entry, 'load', lambda root, ident: manual_entry)
    return TestClient(module.app, headers={'X-TiFigure-Client': 'workbench'})


def test_core_table_api_returns_bundle_and_source_checked_export(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch, entry()) as api:
        bundle = api.get('/api/core/tables/C14-P005-T01')
        assert bundle.status_code == 200, bundle.text
        assert bundle.json()['tables'][0]['review']['status'] == 'source_checked_structure'

        exported = api.get('/api/core/tables/C14-P005-T01/export/csv')
        assert exported.status_code == 200, exported.text
        assert exported.headers['content-type'].startswith('text/csv')
        assert 'attachment; filename="C14-P005-T01.csv"' == exported.headers['content-disposition']
        assert exported.text.startswith('Aging Temperature (degC)')


def test_core_table_api_blocks_draft_export(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch, entry('draft')) as api:
        response = api.get('/api/core/tables/C14-P005-T01/export/json')
        assert response.status_code == 409
        assert 'source-checked' in response.json()['detail']


def test_core_profile_field_catalog_route(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch, entry()) as api:
        response = api.get('/api/core/profiles/titanium/fields')
        assert response.status_code == 200, response.text
        fields = response.json()['fields']
        assert any(field['code'] == 'yield_strength' for field in fields)
        assert any(field['semantic_path'] == 'mechanical.fracture_toughness' for field in fields)

        missing = api.get('/api/core/profiles/missing/fields')
        assert missing.status_code == 404


def test_core_table_binding_route_adds_records_and_record_export(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch, entry()) as api:
        payload = {
            'expected_comparison_hash': 'a' * 64,
            'expected_draft_hash': 'b' * 64,
            'expected_binding_hash': None,
            'status': 'source_checked_values',
            'sample_column_index': None,
            'profile_id': 'titanium',
            'columns': [{
                'column_index': 0,
                'role': 'quantity',
                'quantity': 'aging_temperature',
                'field_path': 'processing.aging_temperature',
                'condition_name': '',
                'unit': None,
            }],
            'rows': [{
                'row_index': 0,
                'sample_label': 'Alloy-A',
                'sample_id': '',
                'conditions': {},
            }],
            'note': 'Bound the reviewed value to its source row.',
        }
        saved = api.post('/api/core/tables/C14-P005-T01/binding', json=payload)
        assert saved.status_code == 200, saved.text
        assert saved.json()['record_count'] == 1

        bundle = api.get('/api/core/tables/C14-P005-T01?profile=titanium')
        assert bundle.status_code == 200, bundle.text
        assert bundle.json()['records'][0]['value_status'] == 'reported_numeric'
        assert bundle.json()['records'][0]['profile_fields']['processing.aging_temperature'] == 510
        assert bundle.json()['tables'][0]['cell_evidence'][0]['column_index'] == 0

        exported = api.get('/api/core/tables/C14-P005-T01/records/export/csv')
        assert exported.status_code == 200, exported.text
        assert exported.headers['content-disposition'].endswith('-records.csv"')
        assert exported.text.splitlines()[0].startswith('record_id,table_id,row_index')


def test_core_table_binding_keeps_pending_custom_field(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch, entry()) as api:
        payload = {
            'expected_comparison_hash': 'a' * 64,
            'expected_draft_hash': 'b' * 64,
            'expected_binding_hash': None,
            'status': 'source_checked_values',
            'sample_column_index': None,
            'profile_id': 'titanium',
            'columns': [{
                'column_index': 0,
                'role': 'quantity',
                'quantity': 'fatigue_life',
                'field_path': 'mechanical.custom.fatigue_life',
                'condition_name': '',
                'unit': 'cycles',
            }],
            'rows': [{
                'row_index': 0,
                'sample_label': 'Alloy-A',
                'sample_id': '',
                'conditions': {},
            }],
            'note': 'Keep a source quantity that is not yet in the profile catalog.',
        }
        saved = api.post('/api/core/tables/C14-P005-T01/binding', json=payload)
        assert saved.status_code == 200, saved.text
        assert saved.json()['binding']['profile_id'] == 'titanium'

        bundle = api.get('/api/core/tables/C14-P005-T01').json()
        record = bundle['records'][0]
        assert record['quantity'] == 'fatigue_life'
        assert record['field_path'] == 'mechanical.custom.fatigue_life'
        assert record['profile_fields'] == {
            'mechanical.custom.fatigue_life': 510
        }
        assert record['unit'] == 'cycles'
