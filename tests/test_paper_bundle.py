import hashlib
import io
import json
import zipfile
import pytest
from backend.core.paper_bundle import assemble, package
from backend.core.contracts import DocumentBundle, DocumentMetadata, ExtractionRecord


def job():
    return dict(id='iron-demo',paper='Synthetic Fe',filename='fixture.pdf',pdf_sha256='a'*64,revision=3,
        records=[dict(id='r1',quantity='coercive_field',value=120,raw_value='120 +/- 8',unit='A/m',
            sample_label='Fe-A',conditions='room temperature',page=1,locator='Table 1',
            evidence_quote='Synthetic Fe-A coercive field 120 +/- 8 A/m',review_status='needs_review')])


def test_iron_arbitrary_quantity_and_missing_value():
    state=job();state['records'][0]['value']=None
    bundle=assemble(state)
    row=bundle.records[0]
    assert row.quantity=='coercive_field' and row.unit=='A/m'
    assert row.normalized_value is None and row.value_status=='unknown'
    assert row.raw_value=='120 +/- 8' and row.review.status=='draft'
    assert bundle.profile_id is None


def test_review_correction_preserves_source_and_never_becomes_approved():
    state=job();state['records'][0].update(review_status='accepted',review=dict(
        corrected_value=0,corrected_unit='A/m',corrected_sample_label='Fe-B',reviewer='Test',note='Synthetic only'))
    row=assemble(state).records[0]
    assert row.normalized_value==0 and row.sample_labels==['Fe-B']
    assert row.raw_value=='120 +/- 8' and row.review.status=='source_checked_values'
    state['records'][0]['review_status']='rejected'
    row=assemble(state).records[0]
    assert row.review.status=='rejected' and row.normalized_value==120


def test_table_source_identity_and_duplicate_protection():
    state=job();table=DocumentBundle(document=DocumentMetadata(document_id='table',source_sha256='b'*64))
    with pytest.raises(ValueError,match='source'):assemble(state,table_bundles=[table])
    table.document.source_sha256=state['pdf_sha256']
    table.records=[ExtractionRecord(record_id='cell-1',quantity='magnetization',unit='A/m')]
    assert len(assemble(state,table_bundles=[table]).records)==2
    with pytest.raises(ValueError,match='Duplicate'):assemble(state,table_bundles=[table,table])


def test_package_roundtrip_hashes_original_records_and_empty_sections():
    state=job();bundle=assemble(state)
    evidence={'t':{'structure_history':{'history':[{'revision':1}]},'binding_history':None}}
    raw=package(bundle,state,b'isolated-evidence-fixture',{'omitted_tables':[{'table_id':'t','status':'not_exportable'}]},evidence)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert json.loads(z.read('document.json'))==bundle.model_dump(mode='json')
        assert json.loads(z.read('reported-source-records.json'))==state['records']
        assert json.loads(z.read('table-evidence.json'))==evidence
        assert json.loads(z.read('coverage.json'))['training_ready'] is False
        assert 'figures.csv' not in z.namelist()
        for f in json.loads(z.read('manifest.json'))['files']:
            assert hashlib.sha256(z.read(f['path'])).hexdigest()==f['sha256']


def test_api_matches_pdf_bytes_and_reports_unexportable_tables(tmp_path, monkeypatch):
    import importlib
    from fastapi import HTTPException, Response
    api=importlib.import_module('backend.app')
    source=tmp_path/'source.pdf';source.write_bytes(b'synthetic paper A')
    other=tmp_path/'other.pdf';other.write_bytes(b'synthetic paper B')
    state=job();state['pdf_sha256']=hashlib.sha256(source.read_bytes()).hexdigest()
    monkeypatch.setattr(api.paper_jobs,'snapshot',lambda *args:state)
    monkeypatch.setattr(api.paper_jobs,'job_path',lambda *args:tmp_path)
    monkeypatch.setattr(api.paper_jobs,'busy',lambda state:False)
    monkeypatch.setattr(api,'PAPER_SOURCE_ROOT',tmp_path)
    def no_figures(*args):raise HTTPException(404,'No figures')
    monkeypatch.setattr(api,'_core_paper_figure_bundle',no_figures)
    monkeypatch.setattr(api,'papers_archive',lambda ident:Response(b'evidence fixture'))
    monkeypatch.setattr(api,'table_candidate_dataset',lambda:dict(candidates=[
        dict(table_candidate_id='same-label-other-paper',pdf=str(other)),
        dict(table_candidate_id='matching',pdf=str(source)),
        dict(table_candidate_id='pending',pdf=str(source))]))
    visited=[]
    def table_bundle(ident):
        visited.append(ident)
        if ident=='pending':raise HTTPException(409,'Review required')
        return DocumentBundle(document=DocumentMetadata(document_id=ident),
            records=[ExtractionRecord(record_id='cell-1',quantity='magnetization')]),{'structure_history':{},'binding_history':None}
    monkeypatch.setattr(api,'_core_table_export_snapshot',table_bundle)
    response=api.papers_unified_package(state['id'])
    with zipfile.ZipFile(io.BytesIO(response.body)) as z:
        coverage=json.loads(z.read('coverage.json'))
        assert [t['table_id'] for t in coverage['included_tables']]==['matching']
        assert coverage['omitted_tables']==[dict(table_id='pending',status='not_exportable',reason='Review required')]
        assert len(json.loads(z.read('document.json'))['records'])==2
        assert list(json.loads(z.read('table-evidence.json')))==['matching']
    assert visited==['matching','pending']
    source.write_bytes(b'changed')
    with pytest.raises(HTTPException) as error:api.papers_unified_package(state['id'])
    assert error.value.status_code==409 and 'PDF changed' in error.value.detail


def test_table_export_snapshots_histories_under_edit_locks(tmp_path, monkeypatch):
    import importlib
    api=importlib.import_module('backend.app')
    structures=tmp_path/'structures';bindings=tmp_path/'bindings'
    structures.mkdir();bindings.mkdir()
    structure={'current':{'revision':2},'history':[{'revision':1},{'revision':2}]}
    binding={'current':{'revision':1},'history':[{'revision':1}]}
    (structures/'table-1.json').write_text(json.dumps(structure),encoding='utf-8')
    (bindings/'table-1.json').write_text(json.dumps(binding),encoding='utf-8')
    monkeypatch.setattr(api,'TABLE_MANUAL_ENTRY_ROOT',structures)
    monkeypatch.setattr(api,'TABLE_BINDING_ROOT',bindings)
    def build(ident):
        assert api.table_manual_entry.LOCK.locked()
        assert api.core_table_binding.LOCK.locked()
        return DocumentBundle(document=DocumentMetadata(document_id=ident))
    monkeypatch.setattr(api,'core_table_bundle',build)
    bundle,evidence=api._core_table_export_snapshot('table-1')
    assert bundle.document.document_id=='table-1'
    assert evidence=={'structure_history':structure,'binding_history':binding}
    assert not api.table_manual_entry.LOCK.locked()
    assert not api.core_table_binding.LOCK.locked()
