import React,{useState} from 'react';
import {GraphMapping,Mapping} from './GraphMapping';
import {FigureReviewControls,PanelReview,ReviewProgress} from './FigureReview';
import {CurveTraceControls,CurveTraceSummary} from './CurveTrace';

type GraphPoint={id:string;x:number;y:number;sample_label:string;curve_label:string;flags:string[]};
type GraphPanel={id:string;page:number;locator:string;status:string;error:string|null;crop?:string;overlay?:string;project_id?:string;mapping?:Mapping;refinement?:{status:string;calls_attempted?:number;error?:string};curve_trace?:CurveTraceSummary;
  review?:PanelReview;review_progress?:ReviewProgress;
  result?:{pixel_refinement?:boolean;points:GraphPoint[];calibration:{x:{unit:string};y:{unit:string}};model_warnings:string[];tick_checks:Record<string,{pixel_residual:number}>}};
export type GraphRun={id:string;status:string;objective:string;calls_attempted:number;max_calls:number;active_stage?:string;panels:GraphPanel[];deferred:string[];error:string|null;notice:string};
type GraphJob={id:string;revision:number;status:string;graph_run?:GraphRun};
async function post<T>(path:string,body:unknown):Promise<T>{
  const r=await fetch('/api/paper-jobs'+path,{method:'POST',headers:{'X-TiFigure-Client':'workbench','Content-Type':'application/json'},body:JSON.stringify(body)});
  const result=await r.json();if(!r.ok)throw new Error(typeof result.detail==='string'?result.detail:'Invalid graph request.');return result;
}

export function GraphExtraction<T extends GraphJob>({job,onChanged,onOpen}:{job:T;onChanged:(j:T)=>void;onOpen:(id:string)=>Promise<void>}){
  const [objective,setObjective]=useState('Extract visible data marker centers from one clear material-property graph. Identify its axis ticks, units, curve labels and sample conditions. Defer ambiguous plots.');
  const [limit,setLimit]=useState(1),[consent,setConsent]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const graph=job.graph_run;
  async function act(fn:()=>Promise<void>){setBusy(true);setError('');try{await fn();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <section className="paper-graph-section"><div className="paper-task-card-head"><div><span className="eyebrow">FIGURE DIGITIZATION</span><h3>Graph digitization</h3><p>Locate panels and data markers, then send the proposed points to the measurement workbench.</p></div><details className="extraction-limits"><summary>Scope</summary><p>Single unbroken linear axes and visible markers only. Curves are not traced continuously. A third-tick check is a consistency signal, not scientific validation.</p></details></div>
    {!graph&&<fieldset disabled={busy||job.status==='running'}>
      <details className="extraction-settings"><summary>Extraction settings</summary><label>Graph objective<textarea aria-label="Graph extraction objective" rows={3} value={objective} maxLength={1500} onChange={e=>{setObjective(e.target.value);setConsent(false);}}/></label>
      <label>Maximum panels<select value={limit} onChange={e=>{setLimit(Number(e.target.value));setConsent(false);}}>{[1,2,3].map(n=><option key={n} value={n}>{n}</option>)}</select></label>
      <p>Up to {1+2*limit} model calls, no retries. Text and selected page images are transmitted. Token limits are not a price cap.</p></details>
      <div className="paper-primary-action"><button className="primary" disabled={!consent||objective.trim().length<5} onClick={()=>void act(async()=>{onChanged(await post<T>(`/${job.id}/graphs/run`,{expected_revision:job.revision,objective,max_panels:limit}));setConsent(false);})}>Run graph extraction</button><label className="check"><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>Send the paper text and selected images to DeepSeek.</label></div>
    </fieldset>}
    {graph&&<><div className="extraction-status" role="status"><strong>{graph.status}</strong><span>{graph.calls_attempted}/{graph.max_calls} calls {graph.active_stage?'· '+graph.active_stage:''}</span><small>{graph.panels.some(p=>p.result?.pixel_refinement)?'Original and refined geometry are retained separately. Review is required.':graph.notice}</small></div>
      {graph.error&&<p className="warning-text">{graph.error}</p>}
      {graph.panels.map(p=><div className="paper-candidate" key={p.id}><h4>p.{p.page} · {p.locator} · {p.status} · panel {p.review?.status?.replaceAll('_',' ')||'unreviewed'}</h4>
        {p.error&&<p className="warning-text">{p.error}</p>}
        {!p.refinement&&graph.status!=='running'&&<><p>Optional pixel refinement: detects dark rectangular frames and colored hollow markers locally, then sends the crop and numbered candidates in one model call to read labels. Unsupported images may be deferred.</p><button disabled={busy} onClick={()=>void act(async()=>{onChanged(await post<T>(`/${job.id}/graphs/${p.id}/refine`,{}));})}>Refine with local pixels · 1 DeepSeek call</button></>}
        {p.refinement&&<p className="hint">Pixel refinement: {p.refinement.status} · {p.refinement.calls_attempted??0} additional call(s) attempted. {p.refinement.error||'Original proposal retained; refined values still require review.'}</p>}
        {p.result&&<>
          <a href={`/api/paper-jobs/${job.id}/assets/${p.crop}`} target="_blank" rel="noreferrer">Open original crop</a>{' · '}
          <a href={`/api/paper-jobs/${job.id}/assets/${p.overlay}`} target="_blank" rel="noreferrer">Open geometry overlay</a>
          <img className="graph-overlay" src={`/api/paper-jobs/${job.id}/assets/${p.overlay}`} alt="Unreviewed graph proposal: blue reference ticks and red marker centers"/>
          <p className="extraction-legend"><span className="legend-tick"/> Reference ticks <span className="legend-point"/> Proposed points · {p.result.points.length} markers require review.</p>
          <FigureReviewControls<T> jobId={job.id} jobRevision={job.revision} kind="graph" panelId={p.id} projectId={p.project_id} review={p.review} progress={p.review_progress} axesTotal={2} curveTotal={new Set(p.result.points.map(r=>`${r.sample_label}\u0000${r.curve_label}`)).size} pointTotal={p.result.points.length} disabled={busy||graph.status==='running'} onSaved={onChanged}/>
          <CurveTraceControls<T> jobId={job.id} kind="graph" panelId={p.id} jobRevision={job.revision} trace={p.curve_trace} disabled={busy||graph.status==='running'} onChanged={onChanged}/>
          <details className="extraction-data"><summary>Point values and exports ({p.result.points.length})</summary><div className="graph-point-table"><table><thead><tr><th>Marker</th><th>Sample / curve</th><th>X ({p.result.calibration.x.unit})</th><th>Y ({p.result.calibration.y.unit})</th></tr></thead><tbody>{p.result.points.map(r=><tr key={r.id}><td>{r.id}</td><td>{r.sample_label||'Unresolved'} / {r.curve_label}</td><td>{Number(r.x.toPrecision(5))}</td><td>{Number(r.y.toPrecision(5))}</td></tr>)}</tbody></table></div>
          <div className="manual-exports" aria-label="Core figure sequence exports"><span>Export</span>{[['json','JSON'],['csv','CSV'],['md','Markdown'],['txt','TXT']].map(([format,label])=><a className="manual-export-link" download={`paper-${job.id.slice(0,12)}-graph-${p.id}.${format}`} href={`/api/core/paper-jobs/${job.id}/figures/graph/${p.id}/export/${format}`} key={format}>{label}</a>)}</div></details>
          <details className="extraction-warnings"><summary>Checks and warnings</summary>{p.result.model_warnings.map((w,i)=><p className="warning-text" key={i}>{w}</p>)}{p.result.points.some(r=>r.flags.length>0)&&<p className="warning-text">Some sample bindings are unresolved.</p>}<p>Third-tick residuals: {Object.entries(p.result.tick_checks).map(([axis,c])=>`${axis.toUpperCase()} ${c.pixel_residual.toFixed(2)} crop px`).join(' · ')}. Not a measurement-error estimate.</p></details>
          <button disabled={busy||graph.status==='running'} onClick={()=>void act(async()=>{const r=await post<{project_id:string;job:T}>(`/${job.id}/graphs/${p.id}/open`,{});onChanged(r.job);await onOpen(r.project_id);})}>{p.project_id?'Reopen review workspace':'Open points for review / correction'}</button>
          <GraphMapping mapping={p.mapping} disabled={busy||!p.project_id} onMap={async(reference_id,paper_short_id)=>{
            const response=await fetch('/api/projects/'+p.project_id);if(!response.ok)throw new Error('Reopen the saved workspace first.');
            const workspace=await response.json();
            const mapped=await post<{job:T;proposal:Mapping;saved:boolean}>(`/${job.id}/graphs/${p.id}/mapping`,{reference_id,paper_short_id,expected_revision:workspace.revision,time_tolerance_h:0.02});
            onChanged(mapped.job);if(!mapped.saved)throw new Error('No unique supported target found. Check conditions, units and existing samples; nothing was saved.');
          }}/>
        </>}
      </div>)}
      {graph.deferred.map((d,i)=><p className="warning-text" key={i}>{d}</p>)}
      {graph.status!=='running'&&<p>To explicitly retry with another objective, import the PDF as a new job. This preserves the original run and avoids automatic paid retries.</p>}
    </>}
    {error&&<p role="alert" className="warning-text">{error}</p>}
  </section>;
}
