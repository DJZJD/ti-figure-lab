import json
import zipfile
from io import BytesIO

import pytest

from backend import paper_jobs as pj


def external_fixture(tmp_path):
    job_id = 'a' * 32
    jobs = tmp_path / 'jobs'
    folder = jobs / job_id
    folder.mkdir(parents=True)
    state = {
        'id': job_id,
        'paper': 'C01',
        'status': 'ready',
        'revision': 1,
        'graph_run': {},
        'vision_runs': {},
    }
    (folder / 'job.json').write_text(json.dumps(state), encoding='utf-8')
    source = tmp_path / 'C01' / 'organized'
    source.mkdir(parents=True)
    image = source / 'C01_Fig01.png'
    image.write_bytes(b'synthetic image bytes')
    manifest = {
        'candidate_id': 'C01',
        'title': 'Synthetic',
        'images': [{
            'source_file': 'raw.png',
            'organized_file': image.name,
            'asset_kind': 'figure',
            'figure_number': 1,
            'width_px': 100,
            'height_px': 100,
        }],
    }
    (source / 'C01_manifest.json').write_text(
        json.dumps(manifest), encoding='utf-8'
    )
    (source / 'C01_figures.csv').write_text(
        'organized_file\nC01_Fig01.png\n', encoding='utf-8'
    )
    return jobs, job_id, source


def test_attach_external_figures_updates_job_and_archive(tmp_path):
    jobs, job_id, source = external_fixture(tmp_path)
    result = pj.attach_external_figures(jobs, job_id, source)
    assert result['reused'] is False
    assert result['images'] == 1
    folder = jobs / job_id
    state = json.loads((folder / 'job.json').read_text(encoding='utf-8'))
    assert state['revision'] == 2
    assert state['external_figures']['image_count'] == 1
    assert (folder / 'external-figures' / 'C01_Fig01.png').is_file()
    assert (folder / 'external-figures' / 'attachment.json').is_file()
    with zipfile.ZipFile(BytesIO(pj.bundle(jobs, job_id))) as archive:
        assert 'external-figures/C01_Fig01.png' in archive.namelist()


def test_attach_external_figures_rejects_wrong_paper(tmp_path):
    jobs, job_id, source = external_fixture(tmp_path)
    manifest_path = source / 'C01_manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['candidate_id'] = 'C02'
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(ValueError, match='different paper'):
        pj.attach_external_figures(jobs, job_id, source)
