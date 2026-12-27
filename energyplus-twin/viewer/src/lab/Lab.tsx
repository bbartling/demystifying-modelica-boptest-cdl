import { useState } from 'react';
import '@fontsource/outfit/latin-400.css';
import '@fontsource/outfit/latin-600.css';
import VavReplay from '../components/vav/VavReplay';
import day from '../../../examples/two_zone/sample_day.json';
import data from './house.json';
import { bestCase, score, sum } from './experiment';
import './lab.css';
import Plan from './Plan';

const names = ['Infiltration', 'Lighting density', 'Plug load density'];
const labels = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const tips = ['Effective outdoor leakage at operating conditions. Separate mechanical ventilation.',
  'Use fixture counts, control schedules and lighting audits.', 'Measure overnight demand before unlocking this load.'];
const number = (v:number) => v.toLocaleString('en-US',{maximumFractionDigits:0});
const pages = { calibration: 'Bill fit', plan: 'Fit plan', physics: 'Heat balance', vav: 'Two-zone VAV' };
type Page = keyof typeof pages;
const initial = data.axes.map(axis => axis[1]);

function Chart({ months }: { months: number[] }) {
  const peak = Math.max(...data.bills,...months);
  return <div className="bars">{labels.map((month,i) =>
    <div className="pair" key={month} tabIndex={0} aria-label={month+' bill '+data.bills[i]+' modeled '+months[i]+' kWh'}>
      <div><i style={{height: data.bills[i]/peak*100+'%'}} /><i style={{height:months[i]/peak*100+'%'}} /></div>
      <span>{month}</span><small>{month} · kWh<br/>Bill {number(data.bills[i])}<br/>Model {number(months[i])}</small>
    </div>)}</div>;
}

function Calibration() {
  const [inputs,set] = useState(initial);
  const [locked,lock] = useState([false,false,true]);
  const row = data.grid.find(r => r.inputs.every((x,i) => x===inputs[i]))!;
  const metrics = score(row.months);
  const matches = data.grid.filter(r => r.inputs.every((x,i) => !locked[i] || x===inputs[i])).length;
  const best = bestCase(inputs, locked);
  return <main className="workbench">
    <div className="kicker">STEP 0 &nbsp; / &nbsp; SYNTHETIC ELECTRICITY BILLS</div><h1>Calibrate the house</h1>
    <p>Explore 27 annual EnergyPlus runs. Each slider selects a simulated case. Locks constrain the search.</p>
    <div className="cal-grid"><section>
      <h2>Model inputs</h2>
      {names.map((name,i) => <div key={name} className="parameter">
        <div><label htmlFor={'axis'+i}>{name}</label><strong>{inputs[i]} {i ? 'W/m²':'ACH'}</strong></div>
        <input type="range" id={'axis'+i} min={0} max={2} value={data.axes[i].indexOf(inputs[i])} disabled={locked[i]}
          aria-valuetext={inputs[i]+(i?' W/m²':' ACH')} onChange={e => set(inputs.map((v,j) => i===j ? data.axes[i][+e.target.value] : v))}/>
        <div className="ticks">{data.axes[i].map(v => <span key={v}>{v}</span>)}</div>
        <p>{tips[i]}</p><label><input type="checkbox" checked={locked[i]} onChange={() => lock(locked.map((v,j) => i===j ? !v : v))}/> Lock {name.toLowerCase()}</label>
      </div>)}
      <div className="buttons"><button disabled={matches===1} onClick={() => set(best.inputs)}>Find lowest error · {matches} cases</button>
        <button onClick={() => {set(initial);lock([false,false,true]);}}>Reset</button></div>
    </section>
    <div className="result"><section>
      <div className="stats" aria-live="polite">
        <div>Modeled energy<b>{number(sum(row.months))} kWh</b></div>
        <div>Monthly NMBE<b>{metrics.bias.toFixed(2)}%</b></div>
        <div>CV(RMSE)<b>{metrics.cv.toFixed(2)}%</b></div>
      </div>
      <h2>Monthly electricity <span>kWh</span></h2>
      <div className="key"><span>● Synthetic bill</span> <span>● Selected model</span></div>
      <Chart months={row.months}/>
      <p>{number(sum(data.bills))} kWh billed · 12 training months · p = 1 per Tutorial 0. Positive bias means the model underpredicts.</p>
      <details><summary>View monthly values</summary><table><thead><tr><th>Month</th><th>Bill</th><th>Model</th><th>Bill − model</th></tr></thead>
        <tbody>{labels.map((m,i)=><tr key={m}><td>{m}</td><td>{data.bills[i]}</td><td>{row.months[i]}</td><td>{(data.bills[i]-row.months[i]).toFixed(2)}</td></tr>)}</tbody></table></details>
    </section>
    <section><h2>Can the meter tell these loads apart?</h2>
      <p>Both loads run all day in this house. At 0.39 ACH, swapping 8 W/m² between lighting and plugs changes annual electricity by only 34 kWh. These inputs need separate evidence.</p>
      <button onClick={()=>{set([0.39,4,10]);lock([true,false,false]);}}>4 lighting + 10 plugs</button>{' '}
      <button onClick={()=>{set([0.39,12,2]);lock([true,false,false]);}}>12 lighting + 2 plugs</button>
      <p>These presets reset locks. This experiment uses 15-minute steps and Chicago TMY3. It never writes to a live twin. For real bills, use the offline SciPy workflow with matched weather and unseen validation periods.</p>
    </section></div></div>
  </main>;
}

function Physics() {
  const reference = data.physics.find(r=>r.name==='Reference' && r.minutes===3)!;
  return <main className="workbench">
    <div className="kicker">STEP 0 &nbsp; / &nbsp; NUMERICAL CHECK</div><h1>Heat balance sensitivity</h1>
    <p>Same calibrated house, same Chicago weather. Each comparison changes one setting from a 3-minute reference. Slider selections in Bill fit do not affect this experiment.</p>
    <section><h2>Annual electricity and largest hourly temperature change</h2>
      <div className="scroll"><table><thead><tr><th>Case</th><th>Step</th><th>kWh</th><th>Δ kWh</th><th>Max |ΔT|</th><th>Warnings</th></tr></thead>
      <tbody>{data.physics.map(r=><tr key={r.name+r.minutes} className={r===reference?'reference':''}><td>{r.name}</td><td>{r.minutes} min</td><td>{number(r.kwh)}</td><td>{(r.kwh-reference.kwh).toFixed(1)}</td><td>{r.maxZoneDelta.toFixed(3)} °C</td><td>{r.warnings}</td></tr>)}</tbody></table></div>
      <p>Reference settings use conduction transfer functions, third-order zone air, TARP inside and DOE-2 outside. Temperature differences compare hourly mean zone air at corresponding hours.</p>
    </section>
    <section><h2>Review the one-minute run</h2><p>EnergyPlus reported an out-of-range psychrometric input in March and a wet-bulb convergence warning in November. The annual total hides these events. Investigate before relying on those minutes for diagnosis.</p>
    <p>Choose physical assumptions from construction and airflow evidence. Keep solver choices fixed while fitting loads, then verify the final model at its operating timestep.</p></section>
  </main>;
}

export default function Lab() {
  const selected = new URLSearchParams(location.search).get('lab');
  const [page, change] = useState<Page>(selected==='physics'||selected==='vav'||selected==='plan'? selected : 'calibration');
  return <div className="twin-lab">
    <nav aria-label="Experiments"><a href="?twin=">← House</a>
      {(Object.keys(pages) as Page[]).map(k => <button key={k} aria-pressed={page===k} onClick={()=>{
        change(k); history.replaceState(null,'','?lab='+k); window.scrollTo(0,0);
      }}>{pages[k]}</button>)}
    </nav>
    <div hidden={page!=='calibration'}><Calibration/></div>
    <div hidden={page!=='plan'}><Plan/></div>
    {page==='physics' && <Physics/>}
    {page==='vav' && <VavReplay {...day}/>}
  </div>;
}
