"""Material-neutral paper exports; aggregation never grants scientific approval."""
import hashlib
import io
import json
import zipfile

from .contracts import DocumentBundle, DocumentMetadata, ExtractionRecord, EvidenceRef, ReviewState
from . import figure_export, records_export


def assemble(job, figure_bundle=None, table_bundles=(), warnings=()):
    bundle = DocumentBundle(document=DocumentMetadata(
        document_id=job['id'], title=job.get('paper'), source_name=job.get('filename'),
        source_sha256=job['pdf_sha256']), warnings=list(warnings))
    for row in job.get('records', []):
        decision = row.get('review_status', 'needs_review')
        correction = row.get('review') or {}
        accepted = decision == 'accepted'
        value = correction.get('corrected_value') if accepted else row.get('value')
        unit = correction.get('corrected_unit', '') if accepted else (row.get('unit') or '')
        sample = correction.get('corrected_sample_label', '') if accepted else (row.get('sample_label') or '')
        bundle.records.append(ExtractionRecord(
            record_id='reported:'+row['id'], quantity=row.get('quantity') or '',
            raw_value=str(row.get('raw_value') or ''), normalized_value=value,
            value_text='' if value is None else str(value), unit=unit,
            unit_status='reported' if unit else 'not_reported',
            value_status='reported_numeric' if isinstance(value, (float,int)) and not isinstance(value,bool) else 'unknown',
            uncertainty_kind='unspecified', sample_labels=[sample] if sample else [],
            conditions={'source_conditions':str(row.get('conditions') or '')},
            evidence=[EvidenceRef(artifact='source.pdf', page=row.get('page'),
                sha256=job['pdf_sha256'], caption=row.get('locator'),
                note=str(row.get('evidence_quote') or '')[:4000])],
            review=ReviewState(status='source_checked_values' if accepted else ('rejected' if decision=='rejected' else 'draft'),
                revision=job['revision'], reviewer=str(correction.get('reviewer') or ''),
                scope='Reported-value review; not training approval', note=str(correction.get('note') or ''))))
    if figure_bundle:
        if figure_bundle.document.source_sha256 != job['pdf_sha256']:
            raise ValueError('Figure source does not match the paper PDF.')
        bundle.figures = figure_bundle.figures
        bundle.warnings.extend(figure_bundle.warnings)
    for table in table_bundles:
        if table.document.source_sha256 != job['pdf_sha256']:
            raise ValueError('Table source does not match the paper PDF.')
        bundle.tables.extend(table.tables)
        bundle.records.extend(table.records)
        bundle.warnings.extend(table.warnings)
    for objects, key in [(bundle.tables,'table_id'),(bundle.records,'record_id'),(bundle.figures,'figure_id')]:
        ids=[getattr(obj,key) for obj in objects]
        if len(ids)!=len(set(ids)):raise ValueError('Duplicate IDs in the unified paper package.')
    return DocumentBundle.model_validate(bundle.model_dump())


def package(bundle, job, evidence_archive, coverage, table_evidence=None):
    def encoded(value):return json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
    files={'document.json':encoded(bundle.model_dump(mode='json')),
        'reported-source-records.json':encoded(job.get('records',[])),
        'table-evidence.json':encoded(table_evidence or {}),
        'coverage.json':encoded({**coverage,'training_ready':False,'final_master':False,
            'paper_job_revision':job['revision'],'warnings':bundle.warnings}),
        'evidence-archive.zip':evidence_archive,
        'README.txt':b'Unified paper review package. Not a final master or training certification.\n'
            b'document.json preserves independent review states. reported-source-records.json retains original proposals and corrections.\n'
            b'evidence-archive.zip contains the source PDF, model rounds, crops and saved workspaces.\n'
            b'table-evidence.json contains included table candidates and saved structure/binding histories.\n'
            b'Text/table duplicates are not silently merged. Omitted tables are listed in coverage.json.\n'
            b'Trace samples are digitized geometry, not independent experimental observations.\n'}
    if bundle.records:files['records.csv']=records_export.serialize(bundle,'csv')
    if bundle.figures:files['figures.csv']=figure_export.serialize(bundle,'csv')
    manifest={'schema_version':'unified-paper-package/1','training_ready':False,
        'files':[{'path':name,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)} for name,raw in files.items()]}
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
        for name,raw in files.items():z.writestr(name,raw)
        z.writestr('manifest.json',encoded(manifest))
    return output.getvalue()
