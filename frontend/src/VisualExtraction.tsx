import React,{useState} from 'react';
import {FigureReviewControls,PanelReview,ReviewProgress} from './FigureReview';
import {CurveTraceControls,CurveTraceSummary} from './CurveTrace';

type Panel={candidate_overlay?:string;region_candidates?:{candidates:{id:string;area_px2:number}[]};local_recompute?:{status:string;error?:string};remeasure?:{status:string;error?:string};id:string;page:number;locator:string;status:string;error?:string;crop?:string;overlay?:string;project_id?:string;curve_trace?:CurveTraceSummary;review?:PanelReview;review_progress?:ReviewProgress;result?:{calibration_check?:{image_first_candidates?:{id:string;x:number;y:number;two_theta_deg:number}[]};measurements:{id:string;values:Record<string,number>;units:Record<string,string>;peak?:{intensity_value:number|null;intensity_unit:string;intensity_basis:string;intensity_status:string;fwhm_value:number|null;fwhm_unit:string;fwhm_status:string;source_method:string;confidence:string;confidence_note:string}}[];provenance:{id:string;method:string;warnings:string[]}[];warnings:string[];deferred:{id:string;reason:string}[]}};

export type VisualRun={id:string;kind:string;status:string;calls_attempted:number;max_calls:number;panels:Panel[];deferred:string[];error?:string};

type VisualJob={id:string;revision:number;status:string;vision_runs?:Record<string,VisualRun>;graph_run?:{status:string}};

const xrdObjective='Find one XRD panel. Identify each trace from this paper’s legend and context, including stacked traces. Propose visible 2-theta peak positions with curve/sample labels. Defer overlaps or unclear peaks; do not measure arbitrary vertical offsets.';

export function VisualExtraction<T extends VisualJob>({job,onChanged,onOpen}:{job:T;onChanged:(j:T)=>void;onOpen:(id:string)=>Promise<void>}){

  const kind:'xrd'='xrd';
  const [objective,setObjective]=useState(xrdObjective),[limit,setLimit]=useState(1);

  const [consent,setConsent]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');

  const [regions,setRegions]=useState<Record<string,string[]>>({});
  const running=job.status==='running'||job.graph_run?.status==='running'||Object.values(job.vision_runs||{}).some(r=>r.status==='running');

  async function post<R>(path:string,body:unknown):Promise<R>{const r=await fetch(`/api/paper-jobs/${job.id}/vision${path}`,{method:'POST',headers:{'Content-Type':'application/json','X-TiFigure-Client':'workbench'},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw new Error(typeof d.detail==='string'?d.detail:'Invalid visual request.');return d;}

  async function act(fn:()=>Promise<void>){setBusy(true);setError('');try{await fn();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}

  return <section className="paper-graph-section"><div className="paper-task-card-head"><div><span className="eyebrow">X-RAY DIFFRACTION</span><h3>XRD peak extraction</h3><p>Read 2-theta peak positions from a selected XRD panel and send proposals to review.</p></div><details className="extraction-limits"><summary>Scope</summary><p>Peak positions are extracted locally. Intensity and FWHM remain not reported unless a reviewer enters a reported or reliably read value. Phase identity, crystallite size and phase fraction are not certified.</p></details></div>

    {!job.vision_runs?.[kind]&&<fieldset disabled={busy||running}>
      <details className="extraction-settings"><summary>Extraction settings</summary><label>Visual extraction objective<textarea rows={3} value={objective} maxLength={1500} onChange={e=>{setObjective(e.target.value);setConsent(false);}}/></label>
      <label>Panel limit<select value={limit} onChange={e=>{setLimit(Number(e.target.value));setConsent(false);}}>{[1,2,3].map(n=><option key={n} value={n}>{n}</option>)}</select></label>
      <p>Up to {1+3*limit} model calls, no retries. The paper text and selected images are transmitted. Token limits are not a price cap.</p></details>
      <div className="paper-primary-action"><button className="primary" disabled={!consent||objective.trim().length<5} onClick={()=>void act(async()=>{onChanged(await post<T>('/run',{expected_revision:job.revision,kind,objective,max_panels:limit,bind_candidates:true}));setConsent(false);})}>Run XRD extraction</button><label className="check"><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>Send the paper text and selected images to DeepSeek.</label></div>
    </fieldset>}

    {Object.values(job.vision_runs||{}).map(run=><div key={run.id}><div className="extraction-status"><strong>{run.kind} · {run.status}</strong><span>{run.calls_attempted}/{run.max_calls} calls</span><small>Keep the local server running while this task is active.</small></div>

      {run.error&&<p className="warning-text">{run.error}</p>}

      {run.panels.map(p=><div className="paper-candidate" key={p.id}><h4>p.{p.page} · {p.locator} · {p.status} · panel {p.review?.status?.replaceAll('_',' ')||'unreviewed'}</h4>{p.error&&<p className="warning-text">{p.error}</p>}

        <button disabled={busy||running} onClick={()=>void act(async()=>{const r=await post<{job:T;project_id:string}>(`/${run.kind}/${p.id}/open-source`,{});onChanged(r.job);await onOpen(r.project_id);})}>Open archived crop for manual fallback</button>

        {p.remeasure?<p>Crop remeasurement: {p.remeasure.status} {p.remeasure.error||''}</p>:<button disabled={busy||running} onClick={()=>void act(async()=>onChanged(await post<T>(`/${run.kind}/${p.id}/remeasure`,{expected_revision:job.revision})))}>Remeasure archived crop with grid · 1 DeepSeek call</button>}

        {(p.local_recompute?<p>Local calibration recomputation: {p.local_recompute.status} {p.local_recompute.error||''}</p>:<button disabled={busy||running} onClick={()=>void act(async()=>onChanged(await post<T>(`/${run.kind}/${p.id}/recompute`,{expected_revision:job.revision})))}>Refine {run.kind==='xrd'?'X calibration':'scale bar'} locally · no model call</button>)}

        {run.kind==='micrograph'&&!p.candidate_overlay&&<button disabled={busy||running} onClick={()=>void act(async()=>onChanged(await post<T>(`/micrograph/${p.id}/propose-regions`,{expected_revision:job.revision})))}>Find local regions in archived ROI - no model call</button>}
        {p.candidate_overlay&&<details><summary>Independent region candidates - pixel geometry only</summary><p>No phase or physical scale has been validated. These are segmentation proposals, not accepted measurements.</p><img className="graph-overlay" alt="Unclassified local region candidates" src={`/api/paper-jobs/${job.id}/assets/${p.candidate_overlay}`}/><table><tbody>{p.region_candidates?.candidates.map(c=><tr key={c.id}><td><label><input type="checkbox" checked={(regions[p.id]||[]).includes(c.id)} onChange={e=>setRegions(v=>({...v,[p.id]:e.target.checked?[...(v[p.id]||[]),c.id]:(v[p.id]||[]).filter(id=>id!==c.id)}))}/>{c.id}</label></td><td>{c.area_px2.toFixed(1)} px²</td><td>Pending</td></tr>)}</tbody></table><button disabled={busy||running||!(regions[p.id]?.length)} onClick={()=>void act(async()=>{const r=await post<{job:T;project_id:string}>(`/micrograph/${p.id}/select-regions`,{expected_revision:job.revision,candidate_ids:regions[p.id]});onChanged(r.job);await onOpen(r.project_id);})}>Edit selected regions and calibrate scale</button><p>No candidates are selected automatically. Unselected candidates remain in the archive. Mark the original scale bar in the workspace before using physical areas.</p></details>}
        {p.result&&<><a target="_blank" rel="noreferrer" href={`/api/paper-jobs/${job.id}/assets/${p.crop}`}>Open original crop</a>

          <img className="graph-overlay" alt="Pending visual proposals: blue calibration, red objects or peaks" src={`/api/paper-jobs/${job.id}/assets/${p.overlay}`}/>

          {p.result.calibration_check?.image_first_candidates&&<details><summary>Independent pixel candidates  {p.result.calibration_check.image_first_candidates.length}  unassigned</summary><p>These candidates were located without model peak coordinates. Text and intersections may cause false positives. Verify before using.</p><img className="graph-overlay" alt="Independent pixel peak candidates" src={`/api/paper-jobs/${job.id}/assets/${p.crop?.replace(/crop\.png$/, 'candidates.png')}`}/><table><tbody>{p.result.calibration_check.image_first_candidates.map(c=><tr key={c.id}><td>{c.id}</td><td>{c.two_theta_deg.toFixed(3)} deg</td><td>Pending  no sample assigned</td></tr>)}</tbody></table></details>}

          <p>Blue: calibration · Red: proposed geometry. Check the source and every curve/object identity.</p>

          <FigureReviewControls<T> jobId={job.id} jobRevision={job.revision} kind="xrd" panelId={p.id} projectId={p.project_id} review={p.review} progress={p.review_progress} axesTotal={1} curveTotal={p.review_progress?.curves_total??0} pointTotal={p.result.measurements.length} disabled={busy||running} onSaved={onChanged}/>

          {run.kind==='xrd'&&<CurveTraceControls<T> jobId={job.id} kind="xrd" panelId={p.id} jobRevision={job.revision} trace={p.curve_trace} disabled={busy||running} onChanged={onChanged}/>}

          <details className="extraction-data"><summary>Peak table ({p.result.measurements.length})</summary><table><thead><tr><th>Peak</th><th>2θ</th><th>Intensity</th><th>FWHM</th><th>Source / confidence</th></tr></thead><tbody>{p.result.measurements.map(m=><tr key={m.id}><td>{m.id}</td><td>{m.values.x==null?'Not reported':`${Number(m.values.x.toPrecision(6))} ${m.units.x||''}`}</td><td>{m.peak?.intensity_value==null?'Not reported':`${m.peak.intensity_value} ${m.peak.intensity_unit||''} · ${m.peak.intensity_basis}`}</td><td>{m.peak?.fwhm_value==null?'Not reported':`${m.peak.fwhm_value} ${m.peak.fwhm_unit||''}`}</td><td>{m.peak?`${m.peak.source_method} · ${m.peak.confidence}`:p.result!.provenance.find(v=>v.id===m.id)?.method}</td></tr>)}</tbody></table>

          {run.kind==='xrd'&&<div className="manual-exports" aria-label="Core XRD sequence exports"><span>Export</span>{[['json','JSON'],['csv','CSV'],['md','Markdown'],['txt','TXT']].map(([format,label])=><a className="manual-export-link" download={`paper-${job.id.slice(0,12)}-xrd-${p.id}.${format}`} href={`/api/core/paper-jobs/${job.id}/figures/xrd/${p.id}/export/${format}`} key={format}>{label}</a>)}</div>}</details>

          <details><summary>Warnings and deferred objects</summary>{p.result.warnings.map((s,i)=><p key={i}>{s}</p>)}{p.result.provenance.map(v=><p key={v.id}>{v.id}: {v.warnings.join(' ')}</p>)}{p.result.deferred.map(d=><p key={d.id}>{d.id}: {d.reason}</p>)}</details>

          <button disabled={busy||running} onClick={()=>void act(async()=>{const r=await post<{job:T;project_id:string}>(`/${run.kind}/${p.id}/open`,{});onChanged(r.job);await onOpen(r.project_id);})}>{p.project_id?'Reopen visual review workspace':'Open for review / correction'}</button>

        </>}

      </div>)}{run.deferred.map((s,i)=><p className="warning-text" key={i}>{s}</p>)}

    </div>)}{error&&<p role="alert" className="warning-text">{error}</p>}

  </section>;

}

