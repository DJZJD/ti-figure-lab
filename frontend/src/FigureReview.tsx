import React,{useEffect,useState} from 'react';

export type ReviewProgress={axes_checked?:number;axes_total?:number;curves_checked?:number;curves_total?:number;proposed_points?:number;workspace_points?:number;accepted_points?:number;pending_points?:number};
export type PanelReview={schema_version?:string;review_id?:string|null;status:string;axis_checked:boolean;binding_checked:boolean;points_checked:boolean;reviewer?:string;note?:string;workspace_revision?:number|null;updated_at?:string|null;stale_reason?:string;progress?:ReviewProgress};

type Props<T>={jobId:string;jobRevision:number;kind:'graph'|'xrd';panelId:string;projectId?:string;review?:PanelReview;progress?:ReviewProgress;axesTotal:number;curveTotal:number;pointTotal:number;disabled?:boolean;onSaved:(job:T)=>void};

function label(status:string){return status.replaceAll('_',' ');}

export function FigureReviewControls<T>({jobId,jobRevision,kind,panelId,projectId,review,progress,axesTotal,curveTotal,pointTotal,disabled,onSaved}:Props<T>){
  const [axis,setAxis]=useState(Boolean(review?.axis_checked)),[binding,setBinding]=useState(Boolean(review?.binding_checked)),[points,setPoints]=useState(Boolean(review?.points_checked));
  const [reviewer,setReviewer]=useState(review?.reviewer||''),[note,setNote]=useState(review?.note||''),[busy,setBusy]=useState(false),[error,setError]=useState('');
  useEffect(()=>{setAxis(Boolean(review?.axis_checked));setBinding(Boolean(review?.binding_checked));setPoints(Boolean(review?.points_checked));setReviewer(review?.reviewer||'');setNote(review?.note||'');setError('');},[review?.review_id,review?.status,review?.workspace_revision]);
  const p={...progress,...review?.progress};
  const axes=p?.axes_checked??(review?.axis_checked?axesTotal:0),curves=p?.curves_checked??(review?.binding_checked?curveTotal:0),accepted=p?.accepted_points??0,pending=p?.pending_points??0;
  async function record(decision:'save'|'reject'|'defer'){
    if(!projectId){setError('Open the review workspace before recording a panel decision.');return;}
    if(!reviewer.trim()){setError('Enter a reviewer before recording a panel decision.');return;}
    setBusy(true);setError('');
    try{
      const current=await fetch('/api/projects/'+projectId);const workspace=await current.json();
      if(!current.ok)throw new Error(typeof workspace.detail==='string'?workspace.detail:'Could not read the current workspace.');
      const response=await fetch(`/api/paper-jobs/${jobId}/figures/${kind}/${panelId}/review`,{method:'POST',headers:{'Content-Type':'application/json','X-TiFigure-Client':'workbench'},body:JSON.stringify({expected_job_revision:jobRevision,workspace_revision:workspace.revision,axis_checked:axis,binding_checked:binding,points_checked:points,decision,reviewer,note})});
      const result=await response.json();
      if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'Panel review was not recorded.');
      onSaved(result);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  const disabledAll=disabled||busy;
  return <section className={`panel-review panel-review-${review?.status||'unreviewed'}`}>
    <div className="panel-review-head"><strong>Panel review</strong><span className={`review-state review-state-${review?.status||'unreviewed'}`}>{label(review?.status||'unreviewed')}</span><span className="review-progress">Axes {axes}/{axesTotal} · Bindings {curves}/{curveTotal} · Points {accepted}/{pointTotal}{pending?` (${pending} pending)`:''}</span></div>
    {review?.status==='needs_recheck'&&<p className="warning-text">{review.stale_reason||'The workspace changed after this review. Check the panel again.'}</p>}
    <div className="panel-review-checks">
      <label className="check"><input type="checkbox" checked={axis} disabled={disabledAll} onChange={e=>setAxis(e.target.checked)}/>Axis scales, ticks and units</label>
      <label className="check"><input type="checkbox" checked={binding} disabled={disabledAll} onChange={e=>setBinding(e.target.checked)}/>Curve and sample binding</label>
      <label className="check"><input type="checkbox" checked={points} disabled={disabledAll} onChange={e=>setPoints(e.target.checked)}/>Every retained point or peak checked</label>
    </div>
    <div className="panel-review-meta"><label>Reviewer<input value={reviewer} maxLength={200} disabled={disabledAll} onChange={e=>setReviewer(e.target.value)}/></label><label>Note<input value={note} maxLength={4000} disabled={disabledAll} onChange={e=>setNote(e.target.value)}/></label></div>
    <div className="candidate-actions"><button className="primary" disabled={disabledAll||!projectId} onClick={()=>void record('save')}>Save checks</button><button disabled={disabledAll||!projectId} onClick={()=>void record('reject')}>Reject panel</button><button disabled={disabledAll||!projectId} onClick={()=>void record('defer')}>Defer panel</button>{!projectId&&<span className="muted">Open the workspace first.</span>}</div>
    {review?.updated_at&&<p className="tiny muted">{review.review_id?`Review ${review.review_id.slice(0,8)}`:''} · workspace r{review.workspace_revision??'?'} · {review.updated_at}</p>}
    {error&&<p role="alert" className="warning-text">{error}</p>}
  </section>;
}

