import React,{useState} from 'react';
import {TableBatches} from './TableBatches';
import {TableCandidates} from './TableCandidates';

type TableView='candidates'|'batches';

export function TableReview({onOpen}:{onOpen:(id:string)=>Promise<void>}){
  const [view,setView]=useState<TableView>('candidates');
  return <section className="task-page" aria-labelledby="table-review-title">
    <header className="task-page-head">
      <div><span className="eyebrow">TABLE QUALITY CONTROL</span><h1 id="table-review-title">Table review</h1><p className="muted">Inspect parser structure or import mapped table values. Decisions remain pending until a reviewer records them.</p></div>
      <div className="segmented task-switch" aria-label="Table review view">
        <button className={view==='candidates'?'chosen':''} onClick={()=>setView('candidates')}>Candidates</button>
        <button className={view==='batches'?'chosen':''} onClick={()=>setView('batches')}>Mapped batches</button>
      </div>
    </header>
    <div className="task-page-body">
      {view==='candidates'?<TableCandidates embedded/>:<TableBatches embedded onOpen={onOpen}/>}
    </div>
  </section>;
}
