import React,{useEffect,useState} from 'react';

export type TraceReview={schema_version?:string;status:string;geometry_checked:boolean;calibration_checked:boolean;gaps_checked:boolean;reviewer?:string;note?:string;updated_at?:string|null};
export type TraceSummary={trace_id:string;label:string;segment_count:number;sample_count:number;gap_count:number;geometry_quality:number|null;uncertainty_px:number|null;warnings:string[];review:TraceReview};
export type CurveTraceSummary={schema_version:string;trace_run_id:string;source_sha256:string;channel:string;method:string;overlay?:string|null;crop?:string|null;warnings:string[];traces:TraceSummary[]};

type JobRevision={id:string;revision:number};

function TraceReviewEditor<T extends JobRevision>({jobId,kind,panelId,jobRevision,trace,disabled,onChanged}:{jobId:string;kind:'graph'|'xrd';panelId:string;jobRevision:number;trace:TraceSummary;disabled?:boolean;onChanged:(job:T)=>void}){
  const [geometry,setGeometry]=useState(Boolean(trace.review?.geometry_checked));
  const [calibration,setCalibration]=useState(Boolean(trace.review?.calibration_checked));
  const [gaps,setGaps]=useState(Boolean(trace.review?.gaps_checked));
  const [reviewer,setReviewer]=useState(trace.review?.reviewer||''),[note,setNote]=useState(trace.review?.note||'');
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  useEffect(()=>{setGeometry(Boolean(trace.review?.geometry_checked));setCalibration(Boolean(trace.review?.calibration_checked));setGaps(Boolean(trace.review?.gaps_checked));setReviewer(trace.review?.reviewer||'');setNote(trace.review?.note||'');setError('');},[trace.trace_id,trace.review?.updated_at,trace.review?.status]);
  async function save(decision:'save'|'reject'|'defer'){
    if(!reviewer.trim()){setError('Enter a reviewer before recording a trace decision.');return;}
    setBusy(true);setError('');
    try{
      const response=await fetch(`/api/paper-jobs/${jobId}/figures/${kind}/${panelId}/trace/${trace.trace_id}/review`,{method:'POST',headers:{'Content-Type':'application/json','X-TiFigure-Client':'workbench'},body:JSON.stringify({expected_job_revision:jobRevision,geometry_checked:geometry,calibration_checked:calibration,gaps_checked:gaps,decision,reviewer,note})});
      const result=await response.json();
      if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'Trace review was not recorded.');
      onChanged(result as T);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <div className="trace-review-editor">
    <div className="trace-review-checks">
      <label className="check"><input type="checkbox" checked={geometry} onChange={e=>setGeometry(e.target.checked)}/>Segments follow visible ink</label>
      <label className="check"><input type="checkbox" checked={calibration} onChange={e=>setCalibration(e.target.checked)}/>Axis values match calibration</label>
      <label className="check"><input type="checkbox" checked={gaps} onChange={e=>setGaps(e.target.checked)}/>Gaps and overlaps remain unbridged</label>
    </div>
    <div className="trace-review-meta"><label>Reviewer<input value={reviewer} maxLength={200} onChange={e=>setReviewer(e.target.value)}/></label><label>Note<input value={note} maxLength={4000} onChange={e=>setNote(e.target.value)}/></label></div>
    <div className="candidate-actions"><button disabled={busy} onClick={()=>void save('save')}>Save trace review</button><button disabled={busy} onClick={()=>void save('defer')}>Defer</button><button disabled={busy} onClick={()=>void save('reject')}>Reject</button></div>
    {error&&<p role="alert" className="warning-text">{error}</p>}
  </div>;
}

export function CurveTraceControls<T extends JobRevision>({jobId,kind,panelId,jobRevision,trace,disabled,onChanged}:{jobId:string;kind:'graph'|'xrd';panelId:string;jobRevision:number;trace?:CurveTraceSummary;disabled?:boolean;onChanged:(job:T)=>void}){
  const [channel,setChannel]=useState<'dark'|'red'|'green'|'blue'|'magenta'|'cyan'>('dark');
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function run(){
    setBusy(true);setError('');
    try{
      const response=await fetch(`/api/paper-jobs/${jobId}/figures/${kind}/${panelId}/trace`,{method:'POST',headers:{'Content-Type':'application/json','X-TiFigure-Client':'workbench'},body:JSON.stringify({expected_job_revision:jobRevision,channel,dark_threshold:110,min_component_width_percent:5,max_traces:6})});
      const result=await response.json();
      if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'Local trace could not be created.');
      onChanged(result as T);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  const allDisabled=Boolean(disabled||busy);
  return <details className="curve-trace-panel">
    <summary>Curve / spectrum tracing {trace?`· ${trace.traces.length} candidate${trace.traces.length===1?'':'s'}`:''}</summary>
    <p className="hint">Local deterministic tracing. It follows connected ink in one reviewed plot rectangle and splits at every missing column. It does not identify the curve, fill gaps, or convert pixels into intensity without a calibrated y-axis.</p>
    <div className="curve-trace-run"><label>Ink channel<select value={channel} disabled={allDisabled} onChange={e=>setChannel(e.target.value as typeof channel)}><option value="dark">Dark / neutral</option><option value="red">Red</option><option value="green">Green</option><option value="blue">Blue</option><option value="magenta">Magenta</option><option value="cyan">Cyan</option></select></label><button disabled={allDisabled} onClick={()=>void run()}>{trace?'Trace another channel':'Run local trace'}</button></div>
    {error&&<p role="alert" className="warning-text">{error}</p>}
    {trace&&<>
      <div className="curve-trace-links"><a href={`/api/paper-jobs/${jobId}/assets/${trace.overlay}`} target="_blank" rel="noreferrer">Open trace overlay</a><a href={`/api/paper-jobs/${jobId}/figures/${kind}/${panelId}/trace`} target="_blank" rel="noreferrer">Open full trace JSON</a><span>{trace.channel} · {trace.method}</span></div>
      {trace.overlay&&<img className="graph-overlay trace-overlay" alt="Local connected-component curve trace proposal" src={`/api/paper-jobs/${jobId}/assets/${trace.overlay}`}/>} 
      <div className="curve-trace-list">{trace.traces.map(item=><details key={item.trace_id} className="curve-trace-item"><summary><strong>{item.trace_id}</strong><span>{item.segment_count} segment{item.segment_count===1?'':'s'} · {item.sample_count} samples · {item.gap_count} gap{item.gap_count===1?'':'s'}</span><em className={`review-state review-state-${item.review?.status||'draft'}`}>{item.review?.status||'draft'}</em></summary>{item.warnings.map((warning,index)=><p className="warning-text" key={index}>{warning}</p>)}<TraceReviewEditor<T> jobId={jobId} kind={kind} panelId={panelId} jobRevision={jobRevision} trace={item} disabled={disabled} onChanged={onChanged}/></details>)}</div>
      {trace.warnings.length>0&&<details><summary>Trace checks</summary>{trace.warnings.map((warning,index)=><p className="warning-text" key={index}>{warning}</p>)}</details>}
    </>}
  </details>;
}
