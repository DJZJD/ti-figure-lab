import React,{useEffect,useState} from 'react';
import {GraphExtraction,GraphRun} from './GraphExtraction';
import {ReportedMapping,ReportedMap} from './ReportedMapping';
import {VisualExtraction,VisualRun} from './VisualExtraction';

type Review={corrected_value:number|null;corrected_unit:string;corrected_sample_label:string;reviewer:string;note:string};
type CellEvidence={status:string;reason?:string;notice?:string;source_image?:string;overlay_image?:string;cell?:{expression:string;unit:string;sample_label:string;quantity:string;uncertainty_kind:string}};
type Row={id:string;kind:string;quantity:string;definition:string;sample_label:string;conditions:string;value:number|null;raw_value:string;unit:string;page:number;locator:string;evidence_quote:string;condition_page:number|null;condition_quote:string;notes:string;checks:string[];evidence_image:string|null;review_status:string;review:Review|null;table_evidence?:CellEvidence};
type Job={vision_runs?:Record<string,VisualRun>;reported_mapping?:ReportedMap;external_figures?:{image_count:number;manifest:string;attached_at:string};extraction_scope?:string;id:string;paper:string;filename:string;status:string;revision:number;request_hash?:string;page_count?:number;textless_pages?:number[];records:Row[];deferred_items:{page:number;locator:string;reason:string}[];limitations:string[];model_limitations?:string[];summary?:string;error:string|null;usage?:Record<string,number>;graph_run?:GraphRun;table_evidence_run?:{summary?:Record<string,number>;error?:string}};
type PaperTask='reported'|'figures'|'xrd'|'records'|'export';
function reviewSummary(job:Job,kind:'graph'|'xrd'){
  const panels=kind==='graph'?(job.graph_run?.panels||[]):(job.vision_runs?.xrd?.panels||[]);
  if(!panels.length)return '';
  const reviewed=panels.filter(p=>p.review?.status==='reviewed').length;
  const pending=panels.filter(p=>p.review?.status==='needs_recheck').length;
  const points=panels.reduce((n,p)=>n+(p.review_progress?.accepted_points||0),0),total=panels.reduce((n,p)=>n+(p.review_progress?.proposed_points||0),0);
  return ` (${reviewed}/${panels.length} panels${total?` · ${points}/${total} points`:''}${pending?' !':''})`;
}
function suggestedTask(job:Job):PaperTask{
  if(job.status==='ready'&&!job.records.length)return 'reported';
  if(job.graph_run?.status==='running')return 'figures';
  if(Object.values(job.vision_runs||{}).some(run=>run.status==='running'))return 'xrd';
  if(job.records.length)return 'records';
  return 'reported';
}
async function request<T>(path:string,body?:unknown):Promise<T>{
  const response=await fetch('/api/paper-jobs'+path,{method:body?'POST':'GET',headers:{'X-TiFigure-Client':'workbench',...(body&&!(body instanceof FormData)?{'Content-Type':'application/json'}:{})},body:body instanceof FormData?body:body?JSON.stringify(body):undefined});
  const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Invalid paper request. Check fields.');return data;
}
function Candidate({job,row,onSaved}:{job:Job;row:Row;onSaved:(j:Job)=>void}){
  const [reviewer,setReviewer]=useState(row.review?.reviewer||''),[note,setNote]=useState(row.review?.note||'');
  const [value,setValue]=useState(String(row.review?.corrected_value??row.value??'')),[unit,setUnit]=useState(row.review?.corrected_unit??row.unit),[sample,setSample]=useState(row.review?.corrected_sample_label??row.sample_label);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function decide(decision:string){setBusy(true);setError('');try{
    if(value.trim()!==''&&!Number.isFinite(Number(value)))throw new Error('Use a finite numeric value, or leave blank and defer.');
    onSaved(await request<Job>(`/${job.id}/records/${row.id}/review`,{expected_revision:job.revision,decision,reviewer,note,
      corrected_value:value.trim()===''?null:Number(value),corrected_unit:unit,corrected_sample_label:sample}));
  }catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <details className="paper-candidate"><summary><strong>{row.quantity}</strong> · {row.raw_value} {row.unit} · {row.sample_label||'Unbound sample'} · {row.review_status}{row.checks.length?' · Flags':''}</summary>
    <p>{row.definition}<br/>Conditions: {row.conditions||'Unresolved'}</p>
    <p>p.{row.page} · {row.locator} · <a target="_blank" rel="noreferrer" href={`/api/paper-jobs/${job.id}/assets/pages/page-${String(row.page).padStart(3,'0')}.png`}>Open full page</a></p>
    {row.table_evidence&&<section><h4>Independent PDF cell evidence · {row.table_evidence.status}</h4>
      <p>{row.table_evidence.cell?.sample_label} · {row.table_evidence.cell?.quantity} · {row.table_evidence.cell?.expression} {row.table_evidence.cell?.unit}</p>
      {row.table_evidence.overlay_image&&<><img className="paper-evidence" alt="Original PDF table with highlighted header, sample label and numeric cell" src={`/api/paper-jobs/${job.id}/assets/${row.table_evidence.overlay_image}`}/><p>Orange: column header · Blue: sample label · Red: center and uncertainty cell. <a target="_blank" rel="noreferrer" href={`/api/paper-jobs/${job.id}/assets/${row.table_evidence.source_image}`}>Open unmarked table crop</a></p></>}
      <p>{row.table_evidence.reason||row.table_evidence.notice}</p><p>Uncertainty type and sample conditions remain unverified. Original model quote warnings below are retained; a supported cell does not repair the quote or approve the result.</p>
    </section>}
    {row.evidence_image&&<img className="paper-evidence" alt="Automatically cropped source text evidence" src={`/api/paper-jobs/${job.id}/assets/${row.evidence_image}`}/>}
    <blockquote>{row.evidence_quote}</blockquote>
    {row.condition_quote&&<p>Condition evidence (p.{row.condition_page}): {row.condition_quote}</p>}
    {row.checks.map((w,i)=><p className="warning-text" key={i}>{w}</p>)}<p>{row.notes}</p>
    <fieldset disabled={busy}><div className="reported-grid"><label>Reviewed scalar<input value={value} onChange={e=>setValue(e.target.value)}/></label><label>Reviewed unit<input value={unit} onChange={e=>setUnit(e.target.value)}/></label><label>Reviewed sample label<input value={sample} onChange={e=>setSample(e.target.value)}/></label><label>Reviewer<input value={reviewer} onChange={e=>setReviewer(e.target.value)}/></label></div>
      <label>Review note / reason for correction<textarea value={note} onChange={e=>setNote(e.target.value)} placeholder="Check sample, units, definition, numerical source and any flags before accepting."/></label>
      <div className="candidate-actions"><button disabled={!note.trim()||!reviewer.trim()} onClick={()=>void decide('accepted')}>Accept reviewed value</button><button disabled={!note.trim()||!reviewer.trim()} onClick={()=>void decide('rejected')}>Reject</button><button disabled={!note.trim()||!reviewer.trim()} onClick={()=>void decide('needs_review')}>Keep pending</button></div>
    </fieldset>{error&&<p role="alert" className="warning-text">{error}</p>}
  </details>;
}

export function PaperJobs({onClose,onOpen,embedded=false}:{onClose?:()=>void;onOpen:(id:string)=>Promise<void>;embedded?:boolean}){
  const [scope,setScope]=useState('all');
  const [jobs,setJobs]=useState<Job[]>([]),[selected,setSelected]=useState<Job|null>(null),[paper,setPaper]=useState('PNEW'),[file,setFile]=useState<File|null>(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[packet,setPacket]=useState<unknown>(null),[consent,setConsent]=useState(false);
  const [standardPackage,setStandardPackage]=useState<{archive:string}|null>(null);
  const [draftPackage,setDraftPackage]=useState<{archive:string}|null>(null);
  const [task,setTask]=useState<PaperTask>('reported'),[importOpen,setImportOpen]=useState(false);
  async function reload(){const r=await request<{items:Job[]}>('');setJobs(r.items);return r.items;}
  useEffect(()=>{void reload().then(items=>{if(!items.length){setImportOpen(true);return;}const first=items[0];setSelected(current=>current??first);setTask(current=>current==='reported'?suggestedTask(first):current);}).catch(e=>setError(e.message));},[]);
  useEffect(()=>{if(!selected)return;if(selected?.status!=='running'&&selected?.graph_run?.status!=='running'&&!Object.values(selected?.vision_runs||{}).some(r=>r.status==='running'))return;let disposed=false;const timer=setInterval(()=>{
    void request<Job>('/'+selected.id).then(j=>{if(!disposed)setSelected(j);}).catch(e=>{if(!disposed)setError(e.message);});
  },2000);return()=>{disposed=true;clearInterval(timer);};},[selected?.id,selected?.status,selected?.graph_run?.status,selected?.vision_runs]);
  async function act(fn:()=>Promise<void>){setBusy(true);setError('');try{await fn();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  function choose(job:Job){setSelected(job);setTask(suggestedTask(job));setPacket(null);setConsent(false);setStandardPackage(null);setDraftPackage(null);setError('');}
  async function refreshJobs(){await act(async()=>{const rows=await reload();if(selected){const fresh=rows.find(job=>job.id===selected.id);if(fresh)setSelected(fresh);}});}
  return <div className={embedded?'paper-workspace':'modal-backdrop'}><section className={'modal paper-dialog'+(embedded?' embedded-paper-page':'')} role={embedded?undefined:'dialog'} aria-modal={embedded?undefined:true} aria-labelledby="paper-title">
    <header className="paper-workspace-head"><div><span className="eyebrow">PAPER LIBRARY</span><h2 id="paper-title">Paper extraction</h2><p>Import, extract and review one paper at a time.</p></div><div className="paper-head-actions"><button onClick={()=>setImportOpen(value=>!value)}>{importOpen?'Cancel import':'New paper'}</button><button disabled={busy} onClick={()=>void refreshJobs()}>Refresh</button>{!embedded&&<button disabled={busy} onClick={onClose}>Close</button>}</div></header>
    {importOpen&&<fieldset className="paper-import-panel" disabled={busy}><div className="reported-grid"><label>Paper label<input value={paper} maxLength={40} onChange={e=>setPaper(e.target.value)}/></label><label>Source PDF (up to 40 MiB / 60 pages)<input type="file" accept=".pdf" onChange={e=>setFile(e.target.files?.[0]||null)}/></label></div>
      <label>Reported-value scope<select value={scope} onChange={e=>setScope(e.target.value)}><option value="all">All supported fields</option><option value="mechanical_properties">Mechanical properties</option></select></label>
      <div className="paper-import-actions"><button className="primary" disabled={!file} onClick={()=>void act(async()=>{const form=new FormData();form.append('file',file!);form.append('paper',paper);form.append('scope',scope);choose(await request<Job>('',form));await reload();setImportOpen(false);})}>{busy?'Importing…':'Import PDF'}</button><span className="muted">Local preparation only. No model call.</span></div>
    </fieldset>}
    <div className="paper-layout"><nav className="paper-job-list" aria-label="Paper jobs"><div className="paper-list-heading"><span>{jobs.length} papers</span><small>Local archive</small></div>{jobs.map(j=><button disabled={busy} key={j.id} aria-pressed={selected?.id===j.id} onClick={()=>choose(j)}><b>{j.paper}</b><small>{j.filename}</small><span className="paper-job-status">{j.status.replaceAll('_',' ')} · {j.records.length} records</span></button>)}{!jobs.length&&<p className="muted">No paper jobs yet.</p>}</nav>
    <div className="paper-detail">{selected?<>
      <div className="paper-detail-head"><div><span className="paper-status-pill">{selected.status.replaceAll('_',' ')}</span><h3>{selected.paper}</h3><p>{selected.page_count??0} pages · {selected.external_figures?.image_count??0} attached images · {selected.records.length} candidates · {selected.records.filter(r=>r.review_status==='accepted').length} reviewed</p></div><div className="paper-inline-links"><a target="_blank" rel="noreferrer" href={`/api/paper-jobs/${selected.id}/assets/source.pdf`}>PDF</a>{selected.status!=='running'&&selected.graph_run?.status!=='running'&&!Object.values(selected.vision_runs||{}).some(r=>r.status==='running')&&<a href={`/api/paper-jobs/${selected.id}/archive`}>Archive</a>}</div></div>
      {selected.error&&<p className="warning-text">{selected.error}</p>}
      <div className="paper-task-tabs" role="tablist" aria-label="Paper tasks">
        {([['reported','Reported values'],['figures','Graphs'+reviewSummary(selected,'graph')],['xrd','XRD'+reviewSummary(selected,'xrd')],['records',`Review records (${selected.records.length})`],['export','Export']] as [PaperTask,string][]).map(([key,label])=><button role="tab" aria-selected={task===key} className={task===key?'active':''} onClick={()=>setTask(key)} key={key}>{label}</button>)}
      </div>
      <div className="paper-task-panel" role="tabpanel">
        {task==='reported'&&<section className="paper-task-card"><div className="paper-task-card-head"><div><h3>Reported values</h3><p>Extract numeric and categorical results explicitly stated in the paper text.</p></div><span className="paper-count">{selected.records.length} candidates</span></div>
          {selected.status==='ready'&&selected.graph_run?.status!=='running'&&!Object.values(selected.vision_runs||{}).some(r=>r.status==='running')&&<><div className="paper-primary-action"><button className="primary" disabled={busy||!consent} onClick={()=>void act(async()=>{setSelected(await request<Job>('/'+selected.id+'/run',{expected_revision:selected.revision,request_hash:selected.request_hash}));setConsent(false);})}>{busy?'Starting…':'Run reported-value extraction'}</button><label className="check"><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>Send the paper text to DeepSeek. This can use API balance.</label></div>
            <div className="paper-secondary-actions"><button disabled={busy} onClick={()=>void act(async()=>setPacket(await request('/'+selected.id+'/request')))}>Preview request</button><details><summary>Scope and limits</summary><p>One bounded call, no automatic retry. Native text is sent; page images are not. Token limits are not a price cap.</p></details></div></>}
          {packet!==null&&<details className="paper-json"><summary>Exact request JSON</summary><pre className="record-context">{JSON.stringify(packet,null,2)}</pre></details>}
          {selected.status==='running'&&<p className="paper-running" role="status">Extraction is running. Keep the local server running.</p>}
          {selected.status==='awaiting_review'&&<div className="paper-next-step"><strong>Extraction complete</strong><p>{selected.records.length} candidates are waiting for review.</p><button className="primary" onClick={()=>setTask('records')}>Review candidates</button></div>}
          {selected.summary&&<p className="paper-summary">{selected.summary}</p>}
          {selected.usage&&<details><summary>API usage</summary><p>{JSON.stringify(selected.usage)}</p></details>}
        </section>}
        {task==='figures'&&!!selected.page_count&&<GraphExtraction key={selected.id} job={selected} onChanged={setSelected} onOpen={onOpen}/>} 
        {task==='xrd'&&!!selected.page_count&&<VisualExtraction key={selected.id} job={selected} onChanged={setSelected} onOpen={onOpen}/>} 
        {task==='records'&&<section className="paper-task-card"><div className="paper-task-card-head"><div><h3>Review records</h3><p>Open a candidate to verify its quote, table cell, sample condition and value.</p></div><span className="paper-count">{selected.records.length}</span></div>
          {selected.status==='awaiting_review'&&!selected.table_evidence_run&&<button disabled={busy} onClick={()=>void act(async()=>setSelected(await request<Job>(`/${selected.id}/table-evidence`,{expected_revision:selected.revision})))}>Locate table cells locally</button>}
          {selected.table_evidence_run&&<p className="hint">Local table evidence: {selected.table_evidence_run.error||JSON.stringify(selected.table_evidence_run.summary)}.</p>}
          <div className="paper-record-list">{selected.records.map(r=><Candidate key={selected.id+':'+r.id+':'+selected.revision} job={selected} row={r} onSaved={setSelected}/>)}{!selected.records.length&&<p className="muted">No records yet. Run reported-value extraction first.</p>}</div>
          <details className="paper-audit-details"><summary>Deferred tasks ({selected.deferred_items.length})</summary>{selected.deferred_items.map((d,i)=><p key={i}>p.{d.page} · {d.locator}: {d.reason}</p>)}</details>
        </section>}
        {task==='export'&&<section className="paper-task-card"><div className="paper-task-card-head"><div><h3>Export and mapping</h3><p>Create a draft package or map reviewed candidates to a reference master.</p></div></div>
          {selected.status!=='running'&&selected.graph_run?.status!=='running'&&!Object.values(selected.vision_runs||{}).some(r=>r.status==='running')&&<div className="paper-export-row"><div><h4>Unified paper package</h4><p>Reported values, source-matched reviewed tables, graph data and evidence archive. Review states are preserved; not training-ready.</p></div><a href={`/api/paper-jobs/${selected.id}/unified-package`}>Download unified ZIP</a></div>}
          {!!selected.records.length&&selected.status!=='running'&&selected.graph_run?.status!=='running'&&!Object.values(selected.vision_runs||{}).some(r=>r.status==='running')&&<div className="paper-export-row"><div><h4>Canonical draft</h4><p>Draft master and workbook from current candidates.</p></div><button disabled={busy} onClick={()=>void act(async()=>setDraftPackage(await request<{archive:string}>(`/${selected.id}/draft-package`,{})))}>Create draft package</button></div>}
          {draftPackage&&<p className="hint">Saved to <code>{draftPackage.archive}</code></p>}
          {selected.status==='awaiting_review'&&<ReportedMapping key={selected.id} mapping={selected.reported_mapping} revision={selected.revision} jobId={selected.id} disabled={busy} onMap={async(reference_id,paper_short_id)=>{setSelected(await request<Job>(`/${selected.id}/reported-mapping`,{reference_id,paper_short_id,expected_revision:selected.revision}));}}/>}
          {selected.reported_mapping?.reference_id&&selected.reported_mapping.saved_revision===selected.revision&&<div className="paper-export-row"><div><h4>Linked reference package</h4><p>Canonical data, review workbook and hash manifest.</p></div><button disabled={busy} onClick={()=>void act(async()=>setStandardPackage(await request<{archive:string}>(`/${selected.id}/tifm-package`,{})))}>Create linked package</button></div>}
          {standardPackage&&<p className="hint">Saved to <code>{standardPackage.archive}</code></p>}
          <details className="paper-audit-details"><summary>Coverage limitations</summary>{[...selected.limitations,...(selected.model_limitations||[])].map((l,i)=><p key={i}>{l}</p>)}</details>
        </section>}
      </div>
    </>:<div className="paper-empty"><h3>Select a paper</h3><p>Choose an existing archive on the left or import a new PDF.</p><button className="primary" onClick={()=>setImportOpen(true)}>Import paper</button></div>}</div></div>{error&&<p role="alert" className="warning-text paper-error">{error}</p>}
  </section></div>;
}
