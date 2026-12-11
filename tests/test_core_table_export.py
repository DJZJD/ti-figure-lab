import csv
import io
import json

import pytest

from backend.core.profiles import ProfileSpec
from backend.core.table_export import build_table_bundle, content_type, serialize


def candidate():
    return {
        'candidate_id': 'C14',
        'table_candidate_id': 'C14-P005-T01',
        'comparison_hash': 'a' * 64,
        'page': 5,
        'table_number': 1,
        'caption': 'Lamellar width and mechanical properties.',
        'pdf': r'C:\private\papers\C14.pdf',
        'integrity_flags': ['source_checked'],
        'docling': {'page_bbox': {'left': 10, 'top': 20, 'right': 900, 'bottom': 700}},
    }


def manual_entry():
    return {
        'manual_entry_id': 'entry-1',
        'revision': 2,
        'table_candidate_id': 'C14-P005-T01',
        'candidate_comparison_hash': 'a' * 64,
        'source_page': 5,
        'source_caption': 'Table 1. Lamellar width and mechanical properties.',
        'status': 'source_checked_structure',
        'columns': [
            {'label': 'Aging Temperature', 'unit': 'degC'},
            {'label': 'UTS', 'unit': 'MPa'},
        ],
        'rows': [['510', '1365 +/- 3'], ['520', '1339 +/- 1.7']],
        'note': 'Compared with the source page.',
        'scope': 'manual_table_structure_not_scientific_value_approval',
        'draft_hash': 'b' * 64,
    }


def test_table_bundle_preserves_evidence_without_absolute_source_path():
    bundle = build_table_bundle(
        candidate(), manual_entry(), page_image_url='/api/table-candidates/x/page-image'
    )
    payload = bundle.model_dump(mode='json')

    assert payload['document']['source_name'] == 'C14.pdf'
    assert 'C:\\private' not in json.dumps(payload)
    assert payload['tables'][0]['review']['status'] == 'source_checked_structure'
    assert payload['tables'][0]['evidence'][0]['record_hash'] == 'a' * 64
    assert payload['tables'][0]['evidence'][0]['sha256'] is None


def test_table_bundle_can_carry_profile_identity():
    profile = ProfileSpec(
        id='titanium',
        version='0.1.0',
        display_name='Titanium alloys',
        material_family='metal',
        status='active',
    )
    bundle = build_table_bundle(candidate(), manual_entry(), profile=profile)

    assert bundle.profile_id == 'titanium'
    assert bundle.profile_version == '0.1.0'


def test_table_export_formats_are_machine_and_human_readable():
    bundle = build_table_bundle(candidate(), manual_entry())

    json_payload = json.loads(serialize(bundle, 'json'))
    assert json_payload['tables'][0]['rows'][0] == ['510', '1365 +/- 3']

    csv_rows = list(csv.reader(io.StringIO(serialize(bundle, 'csv').decode('utf-8'))))
    assert csv_rows[0] == ['Aging Temperature (degC)', 'UTS (MPa)']
    assert csv_rows[1] == ['510', '1365 +/- 3']

    markdown = serialize(bundle, 'md').decode('utf-8')
    assert '| Aging Temperature (degC) | UTS (MPa) |' in markdown
    assert 'source_checked_structure' in markdown

    text = serialize(bundle, 'txt').decode('utf-8')
    assert '# review_scope=manual_table_structure_not_scientific_value_approval' in text
    assert '510\t1365 +/- 3' in text
    assert content_type('md').startswith('text/markdown')


def test_table_export_rejects_stale_or_unknown_inputs():
    changed = {**manual_entry(), 'candidate_comparison_hash': 'c' * 64}
    with pytest.raises(ValueError, match='comparison changed'):
        build_table_bundle(candidate(), changed)

    bundle = build_table_bundle(candidate(), manual_entry())
    with pytest.raises(ValueError, match='Unsupported'):
        serialize(bundle, 'xlsx')
