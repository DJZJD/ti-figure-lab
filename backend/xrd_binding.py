"""Bind image-first IDs without permitting the model to change their geometry."""
import hashlib
from typing import Literal
from pydantic import Field
from PIL import Image, ImageDraw
from . import paper_jobs as pj
from .controlled_labels import resolve_labels
from .models import Document, Measurement, Point
from .geometry import evaluate

class Decision(pj.Strict):
    candidate_id: str = Field(max_length=64)
    decision: Literal['keep','reject','uncertain']
    sample_label: str = Field(max_length=200)
    curve_label: str = Field(max_length=200)
    evidence: str = Field(min_length=1,max_length=1500)

class Bindings(pj.Strict):
    decisions: list[Decision] = Field(max_length=300)
    warnings: list[str] = Field(max_length=30)


def cluster_binding_measurements(rows, pixel_tolerance_px=6, angle_tolerance_deg=0.15):
    """Group same-sample raster duplicates without merging distinct samples."""
    by_sample = {}
    for row in rows:
        by_sample.setdefault(row['sample_label'], []).append(row)
    clusters = []
    for sample, sample_rows in by_sample.items():
        sample_rows = sorted(sample_rows, key=lambda row: row['candidate']['x'])
        active = []
        anchor_x = None
        for row in sample_rows:
            candidate = row['candidate']
            angle = candidate.get('two_theta_deg')
            if active:
                anchor_angle = active[0]['candidate'].get('two_theta_deg')
                same_pixels = candidate['x'] - anchor_x <= pixel_tolerance_px
                same_angle = (
                    isinstance(angle, (int, float))
                    and isinstance(anchor_angle, (int, float))
                    and abs(angle - anchor_angle) <= angle_tolerance_deg
                )
                if same_pixels and same_angle:
                    active.append(row)
                    continue
            if active:
                clusters.append(active)
            active = [row]
            anchor_x = candidate['x']
        if active:
            clusters.append(active)

    grouped = []
    for members in clusters:
        signature = ','.join(sorted(row['candidate']['id'] for row in members))
        cluster_id = 'pc-' + hashlib.sha256(signature.encode()).hexdigest()[:12]
        representative = max(
            members,
            key=lambda row: (
                float(row['candidate'].get('local_rise_px') or 0),
                -float(row['candidate'].get('distance_px') or 0),
            ),
        )
        values = [row['candidate'].get('two_theta_deg') for row in members]
        grouped.append({
            'id': cluster_id,
            'sample_label': representative['sample_label'],
            'representative_candidate_id': representative['candidate']['id'],
            'merged_candidate_ids': [row['candidate']['id'] for row in members],
            'two_theta_values_deg': values,
            'notice': (
                'Candidate-level raster de-duplication only. It does not confirm '
                'peak identity, phase assignment or scientific validity.'
            ),
            'members': members,
        })
    return grouped


def apply_bindings(path,result,bindings,pages=None):
    candidates=result['calibration_check']['image_first_candidates']
    index={c['id']:c for c in candidates};seen=set()
    for d in bindings.decisions:
        if d.candidate_id not in index or d.candidate_id in seen:
            raise ValueError('Unknown or duplicate candidate ID; no bindings applied.')
        seen.add(d.candidate_id)
        if d.decision=='keep' and (not d.sample_label.strip() or not d.curve_label.strip()):
            raise ValueError('Kept candidates require explicit sample and curve labels.')
    if seen!=set(index):raise ValueError('Every candidate needs an explicit decision.')
    doc=Document.model_validate(result['document']);doc.measurements=[];provenance=[];deferred=[]
    kept_rows=[]
    requested_labels = [
        value
        for decision in bindings.decisions
        if decision.decision == 'keep'
        for value in (decision.sample_label, decision.curve_label)
    ]
    resolved,label_checks = resolve_labels(requested_labels, pages or ())
    for d in bindings.decisions:
        c=index[d.candidate_id]
        if d.decision!='keep':
            deferred.append(dict(id=c['id'],reason=d.decision+': '+d.evidence));continue
        sample_label = resolved.get(d.sample_label, d.sample_label)
        curve_label = resolved.get(d.curve_label, d.curve_label)
        row = {
            'candidate': c,
            'binding': d.model_dump(),
            'sample_label': sample_label,
            'curve_label': curve_label,
            'evidence': d.evidence,
        }
        kept_rows.append(row)

    clusters = cluster_binding_measurements(kept_rows)
    merged = set()
    for cluster in clusters:
        representative = next(
            row for row in cluster['members']
            if row['candidate']['id'] == cluster['representative_candidate_id']
        )
        c = representative['candidate']
        aliases = [row['candidate']['id'] for row in cluster['members'] if row is not representative]
        merged.update(aliases)
        note = (
            'Local pixel candidate; model binding requires review. '
            + representative['evidence']
        )
        if aliases:
            note += (
                f" Peak cluster {cluster['id']} merged raster duplicates: "
                + ', '.join(aliases)
                + '.'
            )
        doc.measurements.append(Measurement(
            id=c['id'], kind='point', points=[Point(x=c['x'], y=c['y'])],
            sample=cluster['sample_label'], label=representative['curve_label'],
            acquisition='model_vision', note=note[:2000],
        ))
        provenance.append(dict(
            id=c['id'], method='local_candidate_model_binding', candidate=c,
            binding=representative['binding'],
            cluster={key: value for key, value in cluster.items() if key != 'members'},
            warnings=[
                'Identity and peak validity require human review.',
                'Nearby same-sample candidates were grouped as raster duplicates, not accepted scientific peaks.',
            ],
        ))
        for candidate_id in aliases:
            deferred.append(dict(
                id=candidate_id,
                reason=f"Merged into peak cluster {cluster['id']} represented by {c['id']}; retained in provenance.",
            ))

    label_warnings = []
    for original, check in label_checks.items():
        if check['method'] == 'unique_one_edit_source_match':
            label_warnings.append(
                f"Source-text label normalization: {original} -> {check['normalized_value']} "
                f"({check['source_occurrences']} source occurrences). Verify the printed figure label."
            )
        elif check['method'] == 'ambiguous_source_match':
            label_warnings.append(
                f"Sample label {original} has multiple one-edit source matches; it was not changed."
            )
    # All-rejected responses are valid, but yield no accepted scientific data.
    pj.write_json(path/'before-binding-result.json',result)
    result=dict(result,document=doc.model_dump(),measurements=evaluate(doc)['measurements'],provenance=provenance,
        deferred=deferred,warnings=result['warnings']+bindings.warnings+label_warnings,
        binding=bindings.model_dump(),label_checks=label_checks,
        peak_clusters=[{key: value for key, value in cluster.items() if key != 'members'}
                       for cluster in clusters if len(cluster['merged_candidate_ids']) > 1],
        scientifically_approved=False)
    im=Image.open(path/'crop.png').convert('RGB');draw=ImageDraw.Draw(im)
    for m in doc.measurements:
        x,y=m.points[0].x,m.points[0].y;draw.ellipse((x-5,y-5,x+5,y+5),outline='#ed2350',width=2);draw.text((x+6,y),m.id,fill='#ed2350')
    im.save(path/'overlay.png');pj.write_json(path/'result.json',result)
    return result
