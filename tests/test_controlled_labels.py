from backend.controlled_labels import resolve_label, resolve_labels, source_token_counts
from backend.xrd_binding import cluster_binding_measurements


def test_unique_one_edit_label_correction_uses_repeated_source_text():
    pages = [{
        'text': 'TriWQ sample was quenched. TriWQ appears again; TriAC is separate.'
    }]
    values, checks = resolve_labels(['TiWQ'], pages)
    check = checks['TiWQ']
    assert values['TiWQ'] == 'TriWQ'
    assert check['normalized_value'] == 'TriWQ'
    assert check['method'] == 'unique_one_edit_source_match'
    assert check['source_occurrences'] == 2


def test_short_unknown_label_is_not_silently_corrected():
    counts = source_token_counts([{'text': 'A1 A1 A2 A2'}])
    check = resolve_label('A9', counts)
    assert check['normalized_value'] == 'A9'
    assert check['method'] == 'too_short_for_safe_correction'


def test_alphanumeric_label_starting_with_digits_is_exact_source_match():
    pages = [{'text': 'The 810WQ sample and 810WQ repeat are listed in Table 2.'}]
    values, checks = resolve_labels(['810WQ'], pages)
    assert values['810WQ'] == '810WQ'
    assert checks['810WQ']['method'] == 'exact_source_match'


def test_peak_clustering_requires_same_sample_and_close_raster_angle():
    rows = [
        {'sample_label': 'S1', 'candidate': {'id': 'c1', 'x': 10, 'y': 100, 'two_theta_deg': 35.00, 'local_rise_px': 5}},
        {'sample_label': 'S1', 'candidate': {'id': 'c2', 'x': 12, 'y': 80, 'two_theta_deg': 35.04, 'local_rise_px': 20}},
        {'sample_label': 'S1', 'candidate': {'id': 'c3', 'x': 60, 'y': 90, 'two_theta_deg': 40.00, 'local_rise_px': 8}},
        {'sample_label': 'S2', 'candidate': {'id': 'c4', 'x': 11, 'y': 100, 'two_theta_deg': 35.00, 'local_rise_px': 7}},
    ]
    clusters = cluster_binding_measurements(rows)
    by_representative = {cluster['representative_candidate_id']: cluster for cluster in clusters}
    assert set(by_representative) == {'c2', 'c3', 'c4'}
    assert by_representative['c2']['merged_candidate_ids'] == ['c1', 'c2']
    assert by_representative['c4']['sample_label'] == 'S2'
