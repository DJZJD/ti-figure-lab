import React,{useEffect,useState} from 'react';

export type FragmentMember={role:string;table_candidate_id:string;page:number;caption:string|null;row_count:number;column_count:number;rows:string[][];page_bbox:unknown;caption_bbox:unknown};
export type RegionEvidence={available:boolean;ink_fraction?:number;has_content?:boolean;reason?:string;threshold_not_table_certification?:number};
export type FragmentComparison={relationship_type:string|null;declared_row_overlap:number|null;headers_match:boolean;column_counts_match:boolean;source_row_count:number;target_row_count:number;source_body_rows_found_in_target:number;source_body_occurrences_found_in_target:number;source_body_occurrences_total:number;source_page_region:RegionEvidence;target_page_region:RegionEvidence;source_page_region_has_content:boolean|null;repeated_source_body_rows:string[];repeated_target_body_rows:string[];missing_source_body_rows:number[];target_only_body_rows:number[];source_is_exact_row_subset:boolean;recommended_primary_candidate_id:string|null;suggested_next_action_not_scientific_approval:string};
export type FragmentReview={review_id:string;decided_at:string;comparison_hash:string;decision:string;note:string;scope:string};
export type FragmentGroup={schema:string;group_id:string;candidate_id:string;table_number:number|null;relationship:Record<string,unknown>;members:FragmentMember[];comparison:FragmentComparison;notice:string;comparison_hash:string;review:FragmentReview|null};
export type ManualColumn={label:string;unit:string};
export type ManualEntry={manual_entry_id:string;revision:number;created_at:string;candidate_id:string;table_candidate_id:string;candidate_comparison_hash:string;source_page:number;source_caption:string|null;status:string;columns:ManualColumn[];rows:string[][];note:string;parent_draft_hash:string|null;draft_hash:string;scope:string};
type BindingRole='quantity'|'sample_label'|'condition'|'ignore';
type ColumnBinding={column_index:number;role:BindingRole;quantity:string;field_path:string|null;condition_name:string;unit:string|null};
type RowBinding={row_index:number;sample_label:string;sample_id:string;conditions:Record<string,string>};
type TableBinding={binding_id:string;revision:number;created_at:string;table_candidate_id:string;candidate_comparison_hash:string;manual_draft_hash:string;parent_binding_hash:string|null;binding_hash:string;scope:string;status:'draft'|'source_checked_values';sample_column_index:number|null;profile_id:string|null;columns:ColumnBinding[];rows:RowBinding[];note:string};
type BoundEvidence={page:number|null;bbox:Record<string,number|string>|null;bbox_scope:'none'|'page'|'table'|'cell'|'region';page_image_url:string|null};
type BoundRecord={record_id:string;row_index:number;column_index:number;sample_labels:string[];quantity:string;raw_value:string;unit:string;value_status:string;evidence:BoundEvidence[]};
type ProfileSummary={id:string;version:string;display_name:string;material_family:string;status:'active'|'planned'|'disabled';contracts:Record<string,string>;notes:string};
type ProfileField={code:string;label:string;aliases:string[];semantic_path:string;canonical_unit:string;accepted_units:string[];notes:string};
type ProfileFieldCatalog={schema_version:string;profile_id:string;fields:ProfileField[]};
type FieldValidation={field:ProfileField|null;quantityStatus:'matched'|'not_in_catalog';unitStatus:'matched'|'not_reported'|'incompatible'|'not_checked';message:string};

const normalizedToken=(value:string)=>value.trim().toLowerCase().replace(/[^a-z0-9]+/g,'_').replace(/^_+|_+$/g,'');
const normalizedUnit=(value:string)=>value.trim().toLowerCase().replace(/²/g,'2').replace(/³/g,'3').replace(/¹/g,'1').replace(/−/g,'-').replace(/[\s_]+/g,'');
function profileFieldForQuantity(catalog:ProfileFieldCatalog|null,quantity:string){
  const token=normalizedToken(quantity);
  if(!catalog||!token)return null;
  return catalog.fields.find(field=>[field.code,...field.aliases].some(candidate=>normalizedToken(candidate)===token))||null;
}
function validateProfileField(catalog:ProfileFieldCatalog|null,quantity:string,unit:string):FieldValidation{
  const field=profileFieldForQuantity(catalog,quantity);
  if(!field)return {field:null,quantityStatus:'not_in_catalog',unitStatus:'not_checked',message:'Unknown quantity; keep it as an explicit pending mapping.'};
  if(!unit.trim())return {field,quantityStatus:'matched',unitStatus:'not_reported',message:`${field.label}: the source does not report a unit.`};
  const unitMatch=field.accepted_units.some(candidate=>normalizedUnit(candidate)===normalizedUnit(unit));
  if(!unitMatch)return {field,quantityStatus:'matched',unitStatus:'incompatible',message:`${field.label}: ${unit} is not an accepted source unit.`};
  return {field,quantityStatus:'matched',unitStatus:'matched',message:`${field.label}: matched against the profile catalog.`};
}

const fragmentDecisions=[
  ['use_target_keep_fragment_evidence','Use target structure; keep fragment evidence'],
  ['merge_unique_rows_keep_evidence','Review unique rows before merging'],
  ['keep_fragments_separate','Keep fragments separate'],
  ['manual_merge_required','Manual merge required'],
  ['reject_false_fragment_relationship','Reject false fragment relationship'],
] as const;

async function requestJson<T>(path:string,init?:RequestInit):Promise<T>{
  const response=await fetch(path,{...init,headers:{'X-TiFigure-Client':'workbench',...(init?.body?{'Content-Type':'application/json'}:{}),...(init?.headers||{})}});
  const data=await response.json().catch(()=>({detail:'The local service did not respond.'}));
  if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'The request failed.');
  return data;
}

function RowsPreview({rows}:{rows:string[][]}){
  if(!rows.length)return <p className="muted">No rows available.</p>;
  return <div className="candidate-table-wrap fragment-table-wrap"><table className="candidate-table"><tbody>{rows.map((row,index)=><tr key={index}>{row.map((cell,column)=><td key={column}>{cell||' '}</td>)}</tr>)}</tbody></table></div>;
}

export function TableFragmentReview({group,onReviewed}:{group:FragmentGroup;onReviewed:(review:FragmentReview)=>void}){
  const suggested=group.comparison.suggested_next_action_not_scientific_approval;
  const suggestedDecision=fragmentDecisions.some(item=>item[0]===suggested)?suggested:'use_target_keep_fragment_evidence';
  const [decision,setDecision]=useState(group.review?.decision||suggestedDecision);
  const [note,setNote]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const comparison=group.comparison;

  async function save(){
    if(note.trim().length<3)return;
    setBusy(true);setError('');
    try{
      const data=await requestJson<{review:FragmentReview}>(`/api/table-fragments/${group.group_id}/review`,{method:'POST',body:JSON.stringify({expected_comparison_hash:group.comparison_hash,decision,note:note.trim()})});
      onReviewed(data.review);setNote('');
    }catch(cause){setError((cause as Error).message);}finally{setBusy(false);}
  }

  return <section className="fragment-review">
    <div className="section-row"><div><span className="eyebrow">CROSS-PAGE FRAGMENT REVIEW</span><h4>{group.candidate_id} · Table {group.table_number??'?'}</h4></div><span className="candidate-action">{group.group_id}</span></div>
    <p className="muted">Both parser fragments remain intact. This review records which structure to inspect next; it does not merge or approve scientific values.</p>
    <div className="fragment-members">{group.members.map(member=><article key={member.table_candidate_id}>
      <div><strong>{member.role.replaceAll('_',' ')}</strong><span>Page {member.page}</span></div>
      <h5>{member.caption||member.table_candidate_id}</h5>
      <div className="candidate-rank"><span>{member.row_count} rows</span><span>{member.column_count} columns</span><span>{member.table_candidate_id}</span></div>
      <RowsPreview rows={member.rows}/>
      <a href={`/api/table-candidates/${member.table_candidate_id}/page-image?full=true`} target="_blank" rel="noreferrer">Open source page {member.page}</a>
    </article>)}</div>
    <div className="fragment-comparison">
      <span className={comparison.headers_match?'comparison-ok':'comparison-warn'}>{comparison.headers_match?'Headers match':'Headers differ'}</span>
      <span className={comparison.column_counts_match?'comparison-ok':'comparison-warn'}>{comparison.column_counts_match?'Column counts match':'Column counts differ'}</span>
      <span className={comparison.source_is_exact_row_subset?'comparison-ok':'comparison-warn'}>{comparison.source_is_exact_row_subset?'Exact row subset':'Subset not proven'}</span>
      <span>{comparison.source_body_occurrences_found_in_target}/{comparison.source_body_occurrences_total} source body occurrences found</span>
      {comparison.target_only_body_rows.length>0&&<span>Target-only rows: {comparison.target_only_body_rows.map(row=>row).join(', ')}</span>}
      {comparison.missing_source_body_rows.length>0&&<span>Missing source rows: {comparison.missing_source_body_rows.join(', ')}</span>}
      {comparison.source_page_region.available?<span className={comparison.source_page_region.has_content?'comparison-ok':'comparison-warn'}>Source page ink {((comparison.source_page_region.ink_fraction||0)*100).toFixed(3)}%</span>:<span className="comparison-warn">Source page content check unavailable</span>}
    </div>
    {comparison.source_page_region.available&&comparison.source_page_region.has_content===false&&<p className="fragment-false-warning"><b>The assigned source-page region appears blank.</b> The extracted rows may belong to another page. Do not treat this fragment as table evidence without confirming the original page.</p>}
    {comparison.recommended_primary_candidate_id&&<p className="fragment-recommendation">Suggested primary source: <b>{comparison.recommended_primary_candidate_id}</b>. Keep the other page as evidence.</p>}
    {comparison.repeated_source_body_rows.length>0&&<p className="tiny muted">Repeated source rows: {comparison.repeated_source_body_rows.join('; ')}</p>}
    {group.review&&<div className="fragment-current"><strong>Current decision:</strong> {fragmentDecisions.find(item=>item[0]===group.review?.decision)?.[1]||group.review.decision}<span>{new Date(group.review.decided_at).toLocaleString('en-US')}</span><p>{group.review.note}</p></div>}
    {error&&<p className="batch-warning" role="alert">{error}</p>}
    <div className="fragment-review-form"><label>Fragment next action<select value={decision} onChange={event=>setDecision(event.target.value)}>{fragmentDecisions.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label><label>Fragment review note<textarea rows={3} value={note} placeholder="State which page was checked and why the other remains evidence." onChange={event=>setNote(event.target.value)}/></label><button className="primary" disabled={busy||note.trim().length<3} onClick={()=>void save()}>{busy?'Saving…':'Record fragment decision'}</button></div>
  </section>;
}

const blankColumns=():ManualColumn[]=>[{label:'Column 1',unit:''},{label:'Column 2',unit:''}];
const blankRows=(columns:number):string[][]=>[Array.from({length:columns},()=>' ')];

export function ManualTableEditor({candidateId,comparisonHash,initialEntry,onSaved}:{candidateId:string;comparisonHash:string;initialEntry:ManualEntry|null;onSaved:(entry:ManualEntry)=>void}){
  const [entry,setEntry]=useState<ManualEntry|null>(initialEntry);
  const [columns,setColumns]=useState<ManualColumn[]>(initialEntry?.columns||blankColumns());
  const [rows,setRows]=useState<string[][]>(initialEntry?.rows||blankRows((initialEntry?.columns||blankColumns()).length));
  const [status,setStatus]=useState(initialEntry?.status||'draft');
  const [note,setNote]=useState('');
  const [pasted,setPasted]=useState('');
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState('');
  const [error,setError]=useState('');

  function setCell(rowIndex:number,columnIndex:number,value:string){setRows(current=>current.map((row,index)=>index===rowIndex?row.map((cell,column)=>column===columnIndex?value:cell):row));}
  function addColumn(){setColumns(current=>[...current,{label:`Column ${current.length+1}`,unit:''}]);setRows(current=>current.map(row=>[...row,'']));}
  function removeColumn(index:number){if(columns.length<=1)return;setColumns(current=>current.filter((_,position)=>position!==index));setRows(current=>current.map(row=>row.filter((_,position)=>position!==index)));}
  function addRow(){setRows(current=>[...current,Array.from({length:columns.length},()=> '')]);}
  function removeRow(index:number){if(rows.length<=1)return;setRows(current=>current.filter((_,position)=>position!==index));}
  function loadTsv(){const parsed=pasted.replace(/\r/g,'').split('\n').filter(line=>line.trim().length>0).map(line=>line.split('\t').map(cell=>cell.trim()));if(!parsed.length)return;const width=Math.max(...parsed.map(row=>row.length));if(width>20||parsed.length>100){setError('Pasted table exceeds the 20-column or 100-row limit.');return;}setColumns(Array.from({length:width},(_,index)=>({label:`Column ${index+1}`,unit:''})));setRows(parsed.map(row=>Array.from({length:width},(_,index)=>row[index]??'')));setPasted('');setError('');setMessage('Pasted rows loaded. Review column labels, units and cells before saving.');}

  async function save(){
    if(note.trim().length<3)return;
    setBusy(true);setError('');setMessage('');
    try{
      const data=await requestJson<{manual_entry:ManualEntry}>(`/api/table-candidates/${candidateId}/manual-entry`,{method:'POST',body:JSON.stringify({expected_comparison_hash:comparisonHash,expected_draft_hash:entry?.draft_hash||null,status,columns,rows,note:note.trim()})});
      setEntry(data.manual_entry);onSaved(data.manual_entry);setNote('');setMessage(`Revision ${data.manual_entry.revision} saved as ${data.manual_entry.status.replaceAll('_',' ')}.`);
    }catch(cause){setError((cause as Error).message);}finally{setBusy(false);}
  }

  return <section className="manual-table-entry">
    <div className="section-row"><div><span className="eyebrow">MANUAL TABLE WORKBENCH</span><h4>{entry?`Revision ${entry.revision} · ${entry.status.replaceAll('_',' ')}`:'No manual structure saved'}</h4></div>{entry&&<span className="manual-revision">{new Date(entry.created_at).toLocaleString('en-US')}</span>}</div>
    <p className="muted">Use this only after checking the original page. Parser candidates stay unchanged; each save appends a new manual revision. This is structure review, not final scientific-value approval.</p>
    {error&&<p className="batch-warning" role="alert">{error}</p>}{message&&<p className="manual-message" role="status">{message}</p>}
    <details className="manual-paste"><summary>Paste tab-separated rows</summary><textarea rows={5} value={pasted} placeholder="Paste rows copied from a spreadsheet. The first row can be used as a starting point and still needs labels and units." onChange={event=>setPasted(event.target.value)}/><button disabled={!pasted.trim()||busy} onClick={loadTsv}>Load rows</button></details>
    <div className="manual-table-wrap"><table className="manual-table"><thead><tr>{columns.map((column,index)=><th key={index}><input aria-label={`Column ${index+1} label`} value={column.label} placeholder="Column label" onChange={event=>setColumns(current=>current.map((item,position)=>position===index?{...item,label:event.target.value}:item))}/><input aria-label={`Column ${index+1} unit`} value={column.unit} placeholder="Unit (blank if none)" onChange={event=>setColumns(current=>current.map((item,position)=>position===index?{...item,unit:event.target.value}:item))}/>{columns.length>1&&<button className="manual-remove" title="Remove column" aria-label={`Remove column ${index+1}`} onClick={()=>removeColumn(index)}>×</button>}</th>)}<th className="manual-row-actions"/></tr></thead><tbody>{rows.map((row,rowIndex)=><tr key={rowIndex}>{row.map((cell,columnIndex)=><td key={columnIndex}><textarea aria-label={`Row ${rowIndex+1}, column ${columnIndex+1}`} rows={2} value={cell} onChange={event=>setCell(rowIndex,columnIndex,event.target.value)}/></td>)}<td className="manual-row-actions">{rows.length>1&&<button className="manual-remove" title="Remove row" aria-label={`Remove row ${rowIndex+1}`} onClick={()=>removeRow(rowIndex)}>×</button>}</td></tr>)}</tbody></table></div>
    <div className="manual-table-actions"><button disabled={busy} onClick={addColumn}>Add column</button><button disabled={busy} onClick={addRow}>Add row</button></div>
    <div className="manual-entry-form"><label>Structure status<select value={status} onChange={event=>setStatus(event.target.value)}><option value="draft">Draft</option><option value="source_checked_structure">Source-checked structure</option></select></label><label>Revision note<textarea rows={3} value={note} placeholder="State what was compared with the source; use not_reported for absent values." onChange={event=>setNote(event.target.value)}/></label><button className="primary" disabled={busy||note.trim().length<3} onClick={()=>void save()}>{busy?'Saving…':'Append manual revision'}</button></div>
    {entry&&<p className="tiny muted">Draft hash: {entry.draft_hash.slice(0,16)}… · Scope: {entry.scope.replaceAll('_',' ')}</p>}
    {entry?.status==='source_checked_structure'&&<div className="manual-exports" aria-label="Table exports"><span>Source-checked table</span>{[['json','JSON'],['csv','CSV'],['md','Markdown'],['txt','TXT']].map(([format,label])=><a className="manual-export-link" download={`${entry.table_candidate_id}.${format}`} href={`/api/core/tables/${encodeURIComponent(entry.table_candidate_id)}/export/${format}`} key={format}>{label}</a>)}</div>}
    {entry?.status==='source_checked_structure'&&<TableBindingEditor candidateId={candidateId} entry={entry}/>} 
  </section>;
}

const slug=(value:string)=>value.trim().toLowerCase().replace(/[^a-z0-9]+/g,'_').replace(/^_+|_+$/g,'')||'value';
const defaultColumns=(entry:ManualEntry):ColumnBinding[]=>entry.columns.map((column,index)=>{
  const label=column.label.toLowerCase();
  const role:BindingRole=/(sample|specimen|alloy|grade|material|identifier)/.test(label)?'sample_label':/(temperature|time|aging|ageing|anneal|solution|pressure|atmosphere|condition|rate|speed|treatment|duration)/.test(label)?'condition':'quantity';
  return {column_index:index,role,quantity:role==='quantity'?slug(column.label):'',field_path:null,condition_name:role==='condition'?slug(column.label):'',unit:null};
});
const defaultRows=(entry:ManualEntry):RowBinding[]=>entry.rows.map((_,index)=>({row_index:index,sample_label:`Sample ${index+1}`,sample_id:'',conditions:{}}));

export function TableBindingEditor({candidateId,entry}:{candidateId:string;entry:ManualEntry}){
  const [columns,setColumns]=useState<ColumnBinding[]>(()=>defaultColumns(entry));
  const [rows,setRows]=useState<RowBinding[]>(()=>defaultRows(entry));
  const [status,setStatus]=useState<'draft'|'source_checked_values'>('source_checked_values');
  const [note,setNote]=useState('');
  const [binding,setBinding]=useState<TableBinding|null>(null);
  const [loading,setLoading]=useState(true);
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState('');
  const [error,setError]=useState('');
  const [records,setRecords]=useState<BoundRecord[]>([]);
  const [profiles,setProfiles]=useState<ProfileSummary[]>([]);
  const [profilesLoading,setProfilesLoading]=useState(true);
  const [profilesError,setProfilesError]=useState('');
  const [profileId,setProfileId]=useState('');
  const [fieldCatalog,setFieldCatalog]=useState<ProfileFieldCatalog|null>(null);
  const [catalogLoading,setCatalogLoading]=useState(false);
  const [catalogError,setCatalogError]=useState('');
  const sampleColumn=columns.find(column=>column.role==='sample_label')?.column_index??null;
  const quantityCount=columns.filter(column=>column.role==='quantity').length;
  const recordCount=quantityCount*rows.length;
  const selectedProfile=profiles.find(profile=>profile.id===profileId)||null;
  const quantityListId=`profile-quantities-${candidateId.replace(/[^a-zA-Z0-9_-]/g,'-')}`;
  const pathListId=`profile-paths-${candidateId.replace(/[^a-zA-Z0-9_-]/g,'-')}`;

  useEffect(()=>{
    let active=true;setLoading(true);setBinding(null);setRecords([]);setColumns(defaultColumns(entry));setRows(defaultRows(entry));setStatus('source_checked_values');setError('');setMessage('');setProfileId('');setProfiles([]);setProfilesError('');setFieldCatalog(null);setCatalogError('');
    void requestJson<{binding:TableBinding|null}>(`/api/core/tables/${encodeURIComponent(candidateId)}/binding`).then(data=>{
      if(!active)return;
      if(data.binding){
        setBinding(data.binding);setColumns(data.binding.columns);setRows(data.binding.rows);setStatus(data.binding.status);if(data.binding.profile_id)setProfileId(data.binding.profile_id);
        if(data.binding.status==='source_checked_values')void requestJson<{records:BoundRecord[]}>(`/api/core/tables/${encodeURIComponent(candidateId)}`).then(bundle=>{if(active)setRecords(bundle.records);}).catch(cause=>{if(active)setError((cause as Error).message);});
      }
    }).catch(cause=>{if(active)setError((cause as Error).message);}).finally(()=>{if(active)setLoading(false);});
    setProfilesLoading(true);
    void requestJson<{items:ProfileSummary[]}>(`/api/core/profiles`).then(data=>{
      if(!active)return;
      const available=data.items.filter(profile=>profile.status!=='disabled');
      setProfiles(available);
      setProfileId(current=>current||available.find(profile=>profile.status==='active'&&profile.contracts.field_catalog)?.id||'');
    }).catch(cause=>{if(active)setProfilesError((cause as Error).message);}).finally(()=>{if(active)setProfilesLoading(false);});
    return ()=>{active=false;};
  },[candidateId,entry.draft_hash]);

  useEffect(()=>{
    let active=true;
    setFieldCatalog(null);setCatalogError('');
    if(!profileId){setCatalogLoading(false);return ()=>{active=false;};}
    setCatalogLoading(true);
    void requestJson<ProfileFieldCatalog>(`/api/core/profiles/${encodeURIComponent(profileId)}/fields`).then(data=>{
      if(active)setFieldCatalog(data);
    }).catch(cause=>{if(active)setCatalogError((cause as Error).message);}).finally(()=>{if(active)setCatalogLoading(false);});
    return ()=>{active=false;};
  },[profileId]);

  useEffect(()=>{
    if(!fieldCatalog)return;
    setColumns(current=>{
      let changed=false;
      const next=current.map(column=>{
        if(column.role!=='quantity'||column.field_path)return column;
        const field=profileFieldForQuantity(fieldCatalog,column.quantity);
        if(!field)return column;
        changed=true;
        return {...column,field_path:field.semantic_path};
      });
      return changed?next:current;
    });
  },[fieldCatalog]);

  function setRole(index:number,role:BindingRole){
    setColumns(current=>current.map(column=>{
      if(column.column_index===index){const quantity=role==='quantity'?column.quantity||slug(entry.columns[index].label):column.quantity;const field=role==='quantity'?profileFieldForQuantity(fieldCatalog,quantity):null;return {...column,role,condition_name:role==='condition'?column.condition_name||slug(entry.columns[index].label):column.condition_name,quantity,field_path:role==='quantity'?column.field_path||field?.semantic_path||null:column.field_path};}
      if(role==='sample_label'&&column.role==='sample_label')return {...column,role:'ignore'};
      return column;
    }));
  }
  function setColumnValue(index:number,key:'quantity'|'field_path'|'condition_name',value:string){
    setColumns(current=>current.map(column=>column.column_index===index?{...column,[key]:value}:column));
  }
  function setQuantity(index:number,value:string){
    const nextField=profileFieldForQuantity(fieldCatalog,value);
    setColumns(current=>current.map(column=>{
      if(column.column_index!==index)return column;
      const previousField=profileFieldForQuantity(fieldCatalog,column.quantity);
      const pathWasSuggested=!column.field_path||column.field_path===previousField?.semantic_path;
      return {...column,quantity:value,field_path:pathWasSuggested?(nextField?.semantic_path||null):column.field_path};
    }));
  }
  function setRowLabel(index:number,value:string){
    setRows(current=>current.map(row=>row.row_index===index?{...row,sample_label:value}:row));
  }
  async function save(){
    if(note.trim().length<3)return;
    setBusy(true);setError('');setMessage('');
    try{
      const data=await requestJson<{binding:TableBinding;record_count:number}>(`/api/core/tables/${encodeURIComponent(candidateId)}/binding`,{method:'POST',body:JSON.stringify({expected_comparison_hash:entry.candidate_comparison_hash,expected_draft_hash:entry.draft_hash,expected_binding_hash:binding?.binding_hash||null,status,sample_column_index:sampleColumn,profile_id:profileId||null,columns,rows,note:note.trim()})});
      setBinding(data.binding);setColumns(data.binding.columns);setRows(data.binding.rows);setStatus(data.binding.status);setProfileId(data.binding.profile_id||'');setNote('');setMessage(`Binding revision ${data.binding.revision} saved with ${data.record_count} records.`);
      if(data.binding.status==='source_checked_values'){const profileQuery=data.binding.profile_id?`?profile=${encodeURIComponent(data.binding.profile_id)}`:'';const bundle=await requestJson<{records:BoundRecord[]}>(`/api/core/tables/${encodeURIComponent(candidateId)}${profileQuery}`);setRecords(bundle.records);}
    }catch(cause){setError((cause as Error).message);}finally{setBusy(false);}
  }

  return <details className="table-binding-editor" open={!!binding}>
    <summary><span>RECORD BINDING</span><strong>{binding?`Revision ${binding.revision} · ${binding.status.replaceAll('_',' ')}`:`${recordCount} quantity cells`}</strong></summary>
    <p className="muted">This maps reviewed cells to sample labels and conditions. It records source, unit and row/column evidence; statistical meaning and scientific validity remain unverified.</p>
    <div className="binding-profile">
      <label>Material profile<select aria-label="Material profile" value={profileId} disabled={busy||profilesLoading} onChange={event=>setProfileId(event.target.value)}><option value="">No profile</option>{profiles.map(profile=><option value={profile.id} key={profile.id} disabled={profile.status==='planned'&&!profile.contracts.field_catalog&&profile.id!==profileId}>{profile.display_name} · {profile.status}{profile.contracts.field_catalog?'':' · no field catalog'}</option>)}</select></label>
      <div className="binding-profile-summary">{profilesLoading?<span>Loading profile registry…</span>:selectedProfile?<><strong>{selectedProfile.display_name}</strong><span>{selectedProfile.material_family} · v{selectedProfile.version} · {catalogLoading?'loading field catalog…':fieldCatalog?`${fieldCatalog.fields.length} catalog fields`:'no field catalog'}</span></>:<><strong>No material profile</strong><span>Arbitrary quantity codes and field paths remain available.</span></>}</div>
    </div>
    <p className="binding-profile-note">Profile matches are mapping hints only. They do not approve the statistical definition, sampling method, or scientific correctness of a reported value.</p>
    {profilesError&&<p className="batch-warning" role="alert">Profiles unavailable: {profilesError}</p>}{catalogError&&<p className="batch-warning" role="alert">Field catalog unavailable: {catalogError}</p>}
    {error&&<p className="batch-warning" role="alert">{error}</p>}{message&&<p className="manual-message" role="status">{message}</p>}
    {loading?<p className="muted">Loading binding…</p>:<>
      {fieldCatalog&&<><datalist id={quantityListId}>{fieldCatalog.fields.map(field=><option value={field.code} key={field.code}>{field.label} · {field.aliases.join(' / ')}</option>)}</datalist><datalist id={pathListId}>{fieldCatalog.fields.map(field=><option value={field.semantic_path} key={field.semantic_path}>{field.label} · {field.canonical_unit}</option>)}</datalist></>}
      <div className="binding-columns-wrap"><table className="binding-columns"><thead><tr><th>Source column</th><th>Role</th><th>Quantity / condition</th><th>Field path</th></tr></thead><tbody>{columns.map(column=>{const source=entry.columns[column.column_index];const sourceUnit=column.unit??source.unit;const validation=column.role==='quantity'&&fieldCatalog?validateProfileField(fieldCatalog,column.quantity,sourceUnit):null;return <tr key={column.column_index}><td><strong>{source.label}</strong><span>{source.unit||'no unit'}</span>{column.unit!==null&&column.unit!==source.unit&&<span>Binding unit: {column.unit||'not reported'}</span>}</td><td><select aria-label={`Column ${column.column_index+1} role`} value={column.role} onChange={event=>setRole(column.column_index,event.target.value as BindingRole)}><option value="quantity">Quantity</option><option value="sample_label">Sample label</option><option value="condition">Condition</option><option value="ignore">Ignore</option></select></td><td>{column.role==='quantity'?<><input aria-label={`Column ${column.column_index+1} quantity`} list={fieldCatalog?quantityListId:undefined} value={column.quantity} placeholder="quantity_code" onChange={event=>setQuantity(column.column_index,event.target.value)}/>{validation&&<div className="profile-validation-row"><span className={`profile-validation quantity-${validation.quantityStatus}`}>quantity: {validation.quantityStatus.replaceAll('_',' ')}</span><span className={`profile-validation unit-${validation.unitStatus}`}>unit: {validation.unitStatus.replaceAll('_',' ')}</span></div>}{validation&&<small className={validation.unitStatus==='incompatible'?'profile-validation-message incompatible':''}>{validation.message}</small>}</>:column.role==='condition'?<input aria-label={`Column ${column.column_index+1} condition`} value={column.condition_name} placeholder="condition_name" onChange={event=>setColumnValue(column.column_index,'condition_name',event.target.value)}/>:<span className="muted">—</span>}</td><td>{column.role==='quantity'?<><input aria-label={`Column ${column.column_index+1} field path`} list={fieldCatalog?pathListId:undefined} value={column.field_path||''} placeholder="profile.path or custom.path" onChange={event=>setColumnValue(column.column_index,'field_path',event.target.value)}/>{validation?.field&&<small>Suggested: {validation.field.semantic_path}<br/>Accepted units: {validation.field.accepted_units.join(', ')}</small>}{validation&&!validation.field&&<small>Custom path allowed; this quantity remains pending catalog mapping.</small>}</>:<span className="muted">—</span>}</td></tr>;})}</tbody></table></div>
      {sampleColumn===null?<div className="binding-samples"><div className="section-row"><div><span className="eyebrow">ROW BINDING</span><h5>{rows.length} samples</h5></div><span className="candidate-action">{quantityCount} quantities</span></div>{rows.map(row=><label key={row.row_index}><span>Row {row.row_index+1}</span><input aria-label={`Row ${row.row_index+1} sample label`} value={row.sample_label} onChange={event=>setRowLabel(row.row_index,event.target.value)}/></label>)}</div>:<p className="binding-sample-column">Sample labels come from column {sampleColumn+1}: {rows.map(row=>entry.rows[row.row_index][sampleColumn]).join(', ')}</p>}
      <div className="binding-form"><label>Binding status<select value={status} onChange={event=>setStatus(event.target.value as 'draft'|'source_checked_values')}><option value="draft">Draft</option><option value="source_checked_values">Source-checked values</option></select></label><label>Binding note<textarea rows={3} value={note} placeholder="State what source, samples and conditions were checked." onChange={event=>setNote(event.target.value)}/></label><button className="primary" disabled={busy||note.trim().length<3} onClick={()=>void save()}>{busy?'Saving…':'Save record binding'}</button></div>
      {binding?.status==='source_checked_values'&&<div className="manual-exports" aria-label="Record exports"><span>Bound records</span>{[['json','JSON'],['csv','CSV'],['md','Markdown'],['txt','TXT']].map(([format,label])=><a className="manual-export-link" download={`${binding.table_candidate_id}-records.${format}`} href={`/api/core/tables/${encodeURIComponent(binding.table_candidate_id)}/records/export/${format}`} key={format}>{label}</a>)}</div>}
      {binding?.status==='source_checked_values'&&records.length>0&&<details className="binding-records"><summary><span>Record evidence</span><strong>{records.length} records · {records.filter(record=>record.evidence[0]?.bbox_scope==='cell').length} exact cell boxes</strong></summary><div className="binding-records-wrap"><table><thead><tr><th>Row / col</th><th>Sample</th><th>Quantity</th><th>Value</th><th>Evidence</th></tr></thead><tbody>{records.slice(0,200).map(record=>{const evidence=record.evidence[0];const scope=evidence?.bbox_scope||'none';return <tr key={record.record_id}><td>{record.row_index+1} / {record.column_index+1}</td><td>{record.sample_labels.join(', ')||'—'}</td><td>{record.quantity}</td><td>{record.raw_value} {record.unit}</td><td><span className={`evidence-scope scope-${scope}`}>{scope}</span>{evidence?.page_image_url&&<a href={evidence.page_image_url} target="_blank" rel="noreferrer">{scope==='cell'?'Open cell':scope==='table'?'Open table':'Open page'}</a>}</td></tr>;})}</tbody></table></div>{records.length>200&&<p className="muted">Showing the first 200 of {records.length} records. Use an export for the complete set.</p>}</details>}
    </>}
  </details>;
}
