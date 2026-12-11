import json

import pytest

from backend import table_candidate_review
from test_api import client


def write_candidates(root, baseline_root):
    root.mkdir(parents=True)
    baseline_root.mkdir(parents=True)
    pdf = root / 'source.pdf'
    pdf.write_bytes(b'not-read-by-comparison-tests')
    candidate = {
        'schema': 'tifigure-local-table-candidates/2',
        'candidate_id': 'C01',
        'pdf': str(pdf),
        'tables': [{
            'table_candidate_id': 'C01-D-P001-T01',
            'page': 1,
            'table_number': 1,
            'row_count': 2,
            'column_count': 2,
            'rows': [['Sample', 'UTS'], ['A', '900']],
            'caption': 'Table 1. Tensile properties',
            'integrity_flags': [],
            'extraction_method': 'docling_tableformer_fast',
            'page_bbox': {'l': 10, 't': 300, 'r': 200, 'b': 200},
            'caption_bbox': {'l': 10, 't': 320, 'r': 180, 'b': 305},
            'cells': [],
        }],
    }
    baseline = {
        'candidate_id': 'C01',
        'tables': [{
            'table_candidate_id': 'C01-P001-T01',
            'page': 1,
            'column_count': 2,
            'rows': [['Table 1. Tensile properties'], ['A', '900']],
        }],
    }
    (root / 'C01_tables.json').write_text(json.dumps(candidate), encoding='utf-8')
    (baseline_root / 'C01_tables.json').write_text(json.dumps(baseline), encoding='utf-8')
    return pdf


def test_comparison_keeps_both_parsers_and_scores_without_approval(tmp_path):
    root, baseline = tmp_path / 'normalized', tmp_path / 'baseline'
    write_candidates(root, baseline)
    dataset = table_candidate_review.build(root, baseline)
    item = table_candidate_review.find(dataset, 'C01-D-P001-T01')
    assert item['relation'] == 'same_page_candidates_need_review'
    assert item['docling']['rows'][1] == ['A', '900']
    assert item['pdfplumber_candidates'][0]['table_candidate_id'] == 'C01-P001-T01'
    assert item['pdfplumber_candidates'][0]['match']['table_number_in_rows'] is True
    assert item['pdfplumber_candidates'][0]['match']['rank_score_not_accuracy'] > 0.45
    assert 'not certified' in item['notice'].lower() or 'review aids only' in item['notice'].lower()


def test_review_history_is_append_only_and_binds_comparison_hash(tmp_path):
    root, baseline, reviews = tmp_path / 'normalized', tmp_path / 'baseline', tmp_path / 'reviews'
    write_candidates(root, baseline)
    item = table_candidate_review.find(table_candidate_review.build(root, baseline), 'C01-D-P001-T01')
    request = table_candidate_review.ReviewRequest(
        expected_comparison_hash=item['comparison_hash'],
        decision='docling_preferred',
        note='Cell boundaries checked against the source page.',
    )
    first = table_candidate_review.record(reviews, item, request)
    second = table_candidate_review.record(reviews, item, request)
    payload = json.loads((reviews / 'C01-D-P001-T01.json').read_text(encoding='utf-8'))
    assert first['review_id'] != second['review_id']
    assert len(payload['history']) == 2
    assert payload['current']['decision'] == 'docling_preferred'
    assert payload['current']['scope'] == 'parser_candidate_review_not_scientific_value_approval'
    with pytest.raises(ValueError, match='changed'):
        table_candidate_review.record(reviews, item, request.model_copy(update={'expected_comparison_hash': '0' * 64}))


def test_bbox_rectangle_respects_top_left_and_bottom_left_origins():
    top_left = table_candidate_review._bbox_rectangle({
        'l': 10, 't': 700, 'r': 30, 'b': 720, 'coord_origin': 'TOPLEFT',
    }, page_height=750, scale=2)
    bottom_left = table_candidate_review._bbox_rectangle({
        'l': 10, 't': 50, 'r': 30, 'b': 30,
    }, page_height=750, scale=2)

    assert top_left == (20.0, 1400.0, 60.0, 1440.0)
    assert bottom_left == (20.0, 1400.0, 60.0, 1440.0)


def test_candidate_api_lists_details_and_persists_review(tmp_path, monkeypatch, client):
    import backend.app as server

    root, baseline = tmp_path / 'normalized', tmp_path / 'baseline'
    write_candidates(root, baseline)
    monkeypatch.setattr(server, 'TABLE_CANDIDATE_ROOT', root)
    monkeypatch.setattr(server, 'TABLE_CANDIDATE_BASELINE_ROOT', baseline)
    monkeypatch.setattr(server, 'TABLE_CANDIDATE_REVIEW_ROOT', tmp_path / 'reviews')

    listing = client.get('/api/table-candidates')
    assert listing.status_code == 200, listing.text
    assert listing.json()['summary']['tables'] == 1
    assert listing.json()['summary']['risk_candidates'] == 0
    assert listing.json()['items'][0]['risk_level'] == 'low'
    detail = client.get('/api/table-candidates/C01-D-P001-T01')
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body['audit']['risk_level'] == 'low'
    assert body['audit']['glyph_repairs_applied'] == 0
    response = client.post('/api/table-candidates/C01-D-P001-T01/review', json={
        'expected_comparison_hash': body['comparison_hash'],
        'decision': 'manual_extraction_required',
        'note': 'Merged header remains unresolved.',
    })
    assert response.status_code == 200, response.text
    assert client.get('/api/table-candidates/C01-D-P001-T01').json()['review']['decision'] == 'manual_extraction_required'
    stale = client.post('/api/table-candidates/C01-D-P001-T01/review', json={
        'expected_comparison_hash': '0' * 64,
        'decision': 'reject_candidate',
        'note': 'Stale request should not be recorded.',
    })
    assert stale.status_code == 409
