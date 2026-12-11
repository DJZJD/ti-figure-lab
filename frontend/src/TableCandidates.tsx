import React,{useEffect,useMemo,useState} from 'react';
import {ManualTableEditor,TableFragmentReview,type FragmentGroup,type ManualEntry} from './TableReviewExtras';

type Review={review_id:string;decided_at:string;comparison_hash:string;decision:string;note:string;scope:string};
type AuditIssue={code:string;severity:string;row:number|null;column:number|null;character_offset?:number;raw_text:string|null;context:string;suggested_character:string|null;suggested_text:string|null;source_bbox:unknown;auto_applied:boolean;requires_source_review:boolean;affected_rows?:number[]};
type Audit={risk_level:string;issue_counts:Record<string,number>;issues:AuditIssue[];column_units:Record<string,{unit_candidates:string[];header_examples:string[]}>;prose_rows:{row:number;characters:number;word_tokens:number;numeric_tokens:number}[];suggested_next_action_not_scientific_approval:string;glyph_repairs_applied:number};
type Item={candidate_id:string;table_candidate_id:string;page:number;table_number:number|null;caption:string|null;row_count:number;column_count:number;relation:string;integrity_flags:string[];risk_level:string;issue_codes:string[];comparison_hash:string;review:Review|null;manual_entry_status:string|null;manual_entry_revision:number|null};
type Listing={summary:{papers:number;tables:number;with_same_page_baseline:number;integrity_flagged:number;reviewed:number;risk_candidates:number;high_risk:number;medium_risk:number};items:Item[];notice:string};
type Baseline={table_candidate_id:string;page:number;row_count:number;column_count:number;rows:string[][];integrity_flags:string[];match:{table_number_in_rows:boolean;caption_token_jaccard:number;numeric_token_jaccard:number;rank_score_not_accuracy:number}};
type Detail={table_candidate_id:string;candidate_id:string;page:number;table_number:number|null;caption:string|null;row_count:number;column_count:number;relation:string;integrity_flags:string[];comparison_hash:string;docling:{rows:string[][];extraction_method:string;page_bbox:unknown;caption_bbox:unknown;cells:{start_row_offset_idx:number;start_col_offset_idx:number;bbox:unknown}[]};pdfplumber_candidates:Baseline[];audit:Audit;review:Review|null;fragment_group:FragmentGroup|null;manual_entry:ManualEntry|null;page_image_url:string;notice:string};

const decisions=[['docling_preferred','Keep Docling structure for extraction'],['pdfplumber_preferred','Use pdfplumber fallback for extraction'],['manual_extraction_required','Manual extraction required'],['reject_candidate','Reject this candidate']] as const;
const decisionLabel=(value:string)=>decisions.find(item=>item[0]===value)?.[1]||value;

async function request<T>(path:string,init?:RequestInit):Promise<T>{
  const response=await fetch('/api/table-candidates'+path,{...init,headers:{'X-TiFigure-Client':'workbench',...(init?.body?{'Content-Type':'application/json'}:{}),...(init?.headers||{})}});
  const data=await response.json().catch(()=>({detail:'The local service did not respond.'}));
  if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'The candidate request failed.');
  return data;
}

function CandidateTable({rows,empty,issues=[]}:{rows:string[][];empty:string;issues?:AuditIssue[]}){
  if(!rows.length)return <p className="muted">{empty}</p>;
  const flagged=new Map<string,AuditIssue[]>();
  for(const issue of issues){if(issue.row===null||issue.column===null)continue;const key=`${issue.row}:${issue.column}`;flagged.set(key,[...(flagged.get(key)||[]),issue]);}
  return <div className="candidate-table-wrap"><table className="candidate-table"><tbody>{rows.map((row,index)=><tr key={index}>{row.map((cell,column)=>{const cellIssues=flagged.get(`${index}:${column}`)||[];return <td className={cellIssues.length?'candidate-cell-risk':''} title={cellIssues.length?cellIssues.map(issue=>`${issue.code}: ${issue.suggested_text||'source review required'}`).join('\n'):undefined} key={column}>{cell||' '}{cellIssues.length>0&&<span className="cell-risk-mark">!</span>}</td>})}</tr>)}</tbody></table></div>;
}

type FindingGroup={key:string;label:string;severity:string;codes:string[];rawText:string|null;suggestedText:string|null;affectedRows:number[]};

function groupFindings(audit:Audit):FindingGroup[]{
  const groups=new Map<string,FindingGroup&{codeSet:Set<string>}>();
  for(const issue of audit.issues){
    const key=issue.row===null?`structural:${issue.code}`:`cell:${issue.row}:${issue.column}`;
    const label=issue.row===null?issue.code.replaceAll('_',' '):`Row ${issue.row+1} · Column ${(issue.column??0)+1}`;
    const existing=groups.get(key);
    if(existing){existing.codeSet.add(issue.code);existing.rawText=existing.rawText||issue.raw_text;existing.suggestedText=existing.suggestedText||issue.suggested_text;existing.affectedRows=issue.affected_rows||existing.affectedRows;if(issue.severity==='high')existing.severity='high';}
    else groups.set(key,{key,label,severity:issue.severity,codes:[],rawText:issue.raw_text,suggestedText:issue.suggested_text,affectedRows:issue.affected_rows||[],codeSet:new Set([issue.code])});
  }
  return [...groups.values()].map(group=>({...group,codes:[...group.codeSet]}));
}

export function TableCandidates({onClose,embedded=false}:{onClose?:()=>void;embedded?:boolean}){
  const [listing,setListing]=useState<Listing|null>(null),[selected,setSelected]=useState('');
  const [detail,setDetail]=useState<Detail|null>(null),[baselineIndex,setBaselineIndex]=useState(0);
  const [decision,setDecision]=useState('manual_extraction_required'),[note,setNote]=useState('');
  const [loading,setLoading]=useState(true),[busy,setBusy]=useState(false),[error,setError]=useState('');

  useEffect(()=>{const controller=new AbortController();setLoading(true);
    request<Listing>('',{signal:controller.signal}).then(data=>{setListing(data);setSelected(value=>value||data.items[0]?.table_candidate_id||'');setLoading(false);})
      .catch(cause=>{if(cause.name!=='AbortError'){setError(cause.message);setLoading(false);}});
    return()=>controller.abort();},[]);

  useEffect(()=>{setDetail(null);setBaselineIndex(0);setNote('');setDecision('manual_extraction_required');if(!selected)return;
    const controller=new AbortController();setLoading(true);setError('');
    request<Detail>('/'+selected,{signal:controller.signal}).then(data=>{setDetail(data);setLoading(false);})
      .catch(cause=>{if(cause.name!=='AbortError'){setError(cause.message);setLoading(false);}});
    return()=>controller.abort();},[selected]);

  const groups=useMemo(()=>{const result=new Map<string,Item[]>();for(const item of listing?.items||[]){const rows=result.get(item.candidate_id)||[];rows.push(item);result.set(item.candidate_id,rows);}return [...result.entries()];},[listing]);
  const baseline=detail?.pdfplumber_candidates[baselineIndex]||null;
  const findings=detail?groupFindings(detail.audit):[];
  const unitColumns=detail?Object.entries(detail.audit.column_units).filter(([,value])=>value.unit_candidates.length>0):[];
  const manualRequired=Boolean(detail&&(detail.relation==='docling_miss_pdfplumber_fallback'||detail.audit.suggested_next_action_not_scientific_approval==='manual_extraction_required'||detail.manual_entry));

  async function saveReview(){
    if(!detail||note.trim().length<3)return;setBusy(true);setError('');
    try{
      const result=await request<{review:Review}>('/'+detail.table_candidate_id+'/review',{method:'POST',body:JSON.stringify({expected_comparison_hash:detail.comparison_hash,decision,note:note.trim()})});
      setDetail(value=>value?{...value,review:result.review}:value);
      setListing(value=>value?{...value,items:value.items.map(item=>item.table_candidate_id===detail.table_candidate_id?{...item,review:result.review}:item),summary:{...value.summary,reviewed:value.summary.reviewed+(value.items.find(item=>item.table_candidate_id===detail.table_candidate_id&&!item.review)?1:0)}}:value);
      setNote('');
    }catch(cause){setError((cause as Error).message);}finally{setBusy(false);}
  }

  return <div className={embedded?'embedded-review-frame':'modal-backdrop'}><section className={'modal candidate-dialog'+(embedded?' embedded-review':'')} role={embedded?undefined:'dialog'} aria-modal={embedded?undefined:true} aria-labelledby="candidate-title">
    <div className="section-row"><div><span className="eyebrow">SOURCE-LEVEL REVIEW</span><h2 id="candidate-title">Table candidates</h2></div>{!embedded&&<button disabled={busy} onClick={onClose}>Close</button>}</div>
    <p className="muted">Compare parser structures on the original page and record which source needs manual inspection next. A decision here is not approval of rows, units, conditions or scientific values.</p>
    {listing&&<div className="candidate-stats"><span><b>{listing.summary.tables}</b> candidates</span><span><b>{listing.summary.reviewed}</b> reviewed</span><span><b>{listing.summary.risk_candidates}</b> risk findings</span><span><b>{listing.summary.high_risk}</b> high risk</span></div>}
    {error&&<p className="batch-warning" role="alert">{error}</p>}
    <div className="candidate-layout">
      <nav aria-label="Table candidate papers" className="candidate-nav">
        {loading&&!listing&&<p role="status">Loading candidates…</p>}
        {groups.map(([paper,items])=><div key={paper}><strong>{paper}</strong>{items.map(item=><button key={item.table_candidate_id} aria-pressed={selected===item.table_candidate_id} disabled={busy} onClick={()=>setSelected(item.table_candidate_id)}>
          <span>p.{item.page} · Table {item.table_number??'?'}</span><small>{item.row_count}×{item.column_count} · {item.review?decisionLabel(item.review.decision):'unreviewed'}{item.manual_entry_status?` · manual r${item.manual_entry_revision}`:''}{item.risk_level!=='low'?` · ${item.risk_level} risk`:''}</small>
        </button>)}</div>)}
        {!loading&&!groups.length&&<p>No normalized table candidates are available.</p>}
      </nav>
      <div className="candidate-content" aria-busy={loading||busy}>
        {loading&&detail&&<p role="status">Checking the selected source page…</p>}
        {!detail&&loading&&<p role="status">Loading candidate detail…</p>}
        {detail&&<>
          <div className="section-row candidate-heading"><div><span className="eyebrow">{detail.candidate_id} · PDF PAGE {detail.page}</span><h3>{detail.caption||'Caption not matched'}</h3></div><a href={detail.page_image_url+'?full=true'} target="_blank" rel="noreferrer">Open full source page</a></div>
          <div className="candidate-meta"><span className={`candidate-relation relation-${detail.relation}`}>{detail.relation.replaceAll('_',' ')}</span><span>{detail.row_count} rows · {detail.column_count} columns</span><span className={`candidate-risk risk-${detail.audit.risk_level}`}>{detail.audit.risk_level} audit risk</span>{detail.integrity_flags.map(flag=><span className="candidate-flag" key={flag}>{flag}</span>)}</div>
          <img className="candidate-page" src={detail.page_image_url} alt={`Source page ${detail.page} with candidate bounds`}/>
          <div className="candidate-columns">
            <section><div className="candidate-source-heading"><h4>Docling</h4><span>{detail.docling.extraction_method}</span></div><CandidateTable rows={detail.docling.rows} empty="No structured rows." issues={detail.audit.issues}/></section>
            <section><div className="candidate-source-heading"><h4>pdfplumber</h4>{detail.pdfplumber_candidates.length>1?<select aria-label="pdfplumber candidate" value={baselineIndex} onChange={event=>setBaselineIndex(Number(event.target.value))}>{detail.pdfplumber_candidates.map((item,index)=><option value={index} key={item.table_candidate_id}>{item.table_candidate_id}</option>)}</select>:<span>{baseline?.table_candidate_id||'No same-page candidate'}</span>}</div>
              {baseline?<><div className="candidate-rank"><span>table number {baseline.match.table_number_in_rows?'found':'not found'}</span><span>caption overlap {(baseline.match.caption_token_jaccard*100).toFixed(1)}%</span><span>numeric overlap {(baseline.match.numeric_token_jaccard*100).toFixed(1)}%</span></div><CandidateTable rows={baseline.rows} empty="No baseline rows."/></>:<p className="muted">No pdfplumber candidate is available on this page.</p>}
            </section>
          </div>
          <section className={`candidate-audit audit-${detail.audit.risk_level}`}><div className="section-row"><div><span className="eyebrow">PRE-REVIEW FINDINGS</span><h4>{findings.length?`${findings.length} source checks`:'No automated findings'}</h4></div><span className="candidate-action">{detail.audit.suggested_next_action_not_scientific_approval.replaceAll('_',' ')}</span></div>
            {findings.length>0?<div className="candidate-findings">{findings.map(finding=><div className="candidate-finding" key={finding.key}><div><strong>{finding.label}</strong><span className={`candidate-severity severity-${finding.severity}`}>{finding.severity}</span></div><span>{finding.codes.join(' · ')}</span>{finding.rawText&&<code>{finding.rawText}</code>}{finding.affectedRows.length>0&&<span>Affected rows: {finding.affectedRows.map(row=>row+1).join(', ')}</span>}<span>{finding.suggestedText?`Suggestion: ${finding.suggestedText}`:'Source review required'}</span></div>)}</div>:<p className="muted">No parser-risk heuristic matched this candidate.</p>}
            <div className="candidate-audit-footer"><span>{detail.audit.glyph_repairs_applied} automatic glyph repairs</span>{unitColumns.length>0&&<div className="candidate-units">{unitColumns.map(([column,value])=><span key={column}>Column {Number(column)+1}: {value.unit_candidates.join(', ')}</span>)}</div>}</div>
          </section>
          {detail.fragment_group&&<TableFragmentReview key={detail.fragment_group.group_id} group={detail.fragment_group} onReviewed={review=>setDetail(value=>value?.fragment_group?{...value,fragment_group:{...value.fragment_group,review}}:value)}/>}
          {manualRequired&&<ManualTableEditor key={detail.table_candidate_id} candidateId={detail.table_candidate_id} comparisonHash={detail.comparison_hash} initialEntry={detail.manual_entry} onSaved={entry=>{setDetail(value=>value?{...value,manual_entry:entry}:value);setListing(value=>value?{...value,items:value.items.map(item=>item.table_candidate_id===detail.table_candidate_id?{...item,manual_entry_status:entry.status,manual_entry_revision:entry.revision}:item)}:value);}}/>}
          <section className="candidate-review"><div className="section-row"><div><span className="eyebrow">DECISION HISTORY</span><h4>{detail.review?decisionLabel(detail.review.decision):'No review recorded'}</h4></div>{detail.review&&<time>{new Date(detail.review.decided_at).toLocaleString('en-US')}</time>}</div>{detail.review&&<p>{detail.review.note}</p>}
            <div className="candidate-review-form"><label>Next action<select value={decision} onChange={event=>setDecision(event.target.value)}>{decisions.map(([value,label])=><option value={value} key={value}>{label}</option>)}</select></label><label>Review note<textarea rows={3} value={note} placeholder="State what was checked and what remains unresolved." onChange={event=>setNote(event.target.value)}/></label><button className="primary" disabled={busy||note.trim().length<3} onClick={()=>void saveReview()}>{busy?'Saving…':'Record decision'}</button></div>
          </section>
          <p className="tiny muted">Same-page ranking uses table-number text, caption words and numeric tokens. It is not parser accuracy, completeness or scientific validation.</p>
        </>}
      </div>
    </div>
  </section></div>;
}
