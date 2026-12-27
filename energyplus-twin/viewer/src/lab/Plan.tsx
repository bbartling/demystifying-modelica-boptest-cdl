import { useState } from 'react';
import policy from '../../../data/calibration_policy.json';

const stages = ['Bills','Intervals','Telemetry'];
type Note = { evidence: string; bounds: string };
export default function Plan() {
  const [stage, setStage] = useState(0);
  const [notes, setNotes] = useState<Record<string, Note>>({});
  const eligible = policy.parameters.filter(p => stages.indexOf(p.stage) <= stage);
  const proposals = eligible.flatMap(p => {
    const n = notes[p.id];
    return n?.evidence.trim() && n.bounds.trim() ? [{...p,proposal:n}] : [];
  });
  const both = ['lights_w_m2','plugs_w_m2'].every(k => proposals.some(p=>p.id===k));
  function download(){
    const blob = new Blob([JSON.stringify({...policy, stage:stages[stage], proposals,
      review:both ? ['Check independent evidence for lighting and plug loads before fitting both.'] : []
    },null,2)], {type:'application/json'});
    const href = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = href; link.download = 'fit-plan.json'; link.click();
    setTimeout(() => URL.revokeObjectURL(href),1000);
  }
  return <main className="workbench">
    <div className="kicker">FIELD MODEL &nbsp; / &nbsp; AGENT HANDOFF</div>
    <h1>Choose what to fit</h1>
    <p>Choose the best data available. Each suggested parameter needs site evidence and defensible bounds. Leave known values fixed.</p>
    <section>
      <div className="buttons">
        <div>{stages.map((s,i)=><button key={s} aria-pressed={i===stage} className="stage" onClick={()=>setStage(i)}>{['Monthly bills','Interval meters','HVAC telemetry'][i]}</button>)}</div>
        <button onClick={download}>Download plan · {proposals.length} proposed</button>
      </div>
      <p>Open a row to record evidence and bounds. Only complete entries in the current list become proposals. All parameters stay locked for engineering review. This creates a local JSON file and never applies changes.</p>
      {both && <p style={{color:'#f6bb62'}}>Review lighting and plug loads together. With similar schedules, use separate measurements or fix one density.</p>}
      {eligible.map(p=>{
        const n = notes[p.id] ?? {evidence:'',bounds:''};
        return <details className="plan-row" key={p.id}>
          <summary>{p.label} · {p.unit}<span>{proposals.some(q=>q.id===p.id)?'Proposed':p.stage}</span></summary>
          <p>{p.evidence}</p><p>Check for competing explanations — {p.confounds.toLowerCase()}.</p>
          <p>{p.object} · {p.house_example?'Available in the house example':'Requires site-specific mapping'}</p>
          <label>Evidence for {p.label.toLowerCase()}<input value={n.evidence} placeholder="Record source and observation" onChange={e=>setNotes({...notes,[p.id]:{...n,evidence:e.target.value}})}/></label>
          <label>Allowed range or schedule alternatives<input value={n.bounds} placeholder="Include units and starting value" onChange={e=>setNotes({...notes,[p.id]:{...n,bounds:e.target.value}})}/></label>
        </details>;
      })}
    </section>
    <section><h2>Review before fitting</h2><ol>{policy.rules.map(r=><li key={r}>{r}</li>)}</ol></section>
  </main>;
}
