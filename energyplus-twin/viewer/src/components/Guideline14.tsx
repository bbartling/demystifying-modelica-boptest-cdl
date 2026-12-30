import { useEffect, useState } from 'react';
import type { Guideline14 as Doc, TwinServer } from '../lib/twinServer';
import type { Contract } from '../lib/contract';
import { FitsAndHoldouts, FreshYear } from './FreshYear';
import { ScoreBadge } from './ScoreBadge';
import { signed } from '../lib/twinView';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const n0 = (x: number) => Math.round(x).toLocaleString('en-US');

export default function Guideline14({ server, contract, where, onOperator }: { server: TwinServer; contract: Contract; where: string; onOperator?: () => void }) {
  const [doc, setDoc] = useState<Doc | null>(null);
  const [error, setError] = useState('');
  useEffect(() => void server.guideline14().then(setDoc).catch((e) => setError(String(e.message))), [server]);
  if (!doc) return <main className="gl14">{error || 'Loading…'}</main>;
  const m = doc.monthly;
  const h = doc.hourly;
  return (
    <main className="gl14" data-testid="gl14">
      <header className="gl14-intro">
        <small>Calibration · ASHRAE Guideline 14</small>
        <h1>Annual energy calibration</h1>
        <p>{doc.target.kind === 'synthetic' ? 'Synthetic reference bills' : 'Calibration target'} · {doc.simulated_days} simulated days. {doc.target.note}</p>
        <div className="gl14-links">
          <a href="?lab=calibration">Explore calibration &amp; sensitivity →</a>
          <a href="?lab=physics">Explore heat balance →</a>
        </div>
        <ol className="gl14-parts">
          <li><b>Stored score</b> A file with the result of one earlier year. Opening this page simulates nothing.</li>
          <li><b>A fresh year</b> EnergyPlus runs 365 days now. No parameter is changed.</li>
          <li><b>Fit</b> Changes parameters until the simulated energy meets the bills used for it.</li>
          <li><b>Holdout</b> Compares the fitted model with bills that the fit has never seen.</li>
        </ol>
        <h2>1. Stored score</h2>
        <p>Monthly limits shown below assess aggregate energy agreement. Hourly performance requires hourly observations. A monthly pass does not establish minute-level temperature accuracy.</p>
      </header>
      {doc.score_of_active ? <div role="status"><h2>What this means for the active model</h2><ScoreBadge score={doc.score_of_active} detail /></div>
        : !doc.same_model_as_live_twin && <p role="status">The working model has changed. These scores apply only to the calibrated version.</p>}
      <div className="scores">
        <Score name="NMBE" value={`${signed(m.nmbe_pct, 2)} %`} limit={`limit ±${m.limits.nmbe_pct} %`} pass={Math.abs(m.nmbe_pct) <= m.limits.nmbe_pct} />
        <Score name="CV(RMSE)" value={`${m.cvrmse_pct.toFixed(2)} %`} limit={`limit ${m.limits.cvrmse_pct} %`} pass={m.cvrmse_pct <= m.limits.cvrmse_pct} />
        <Score name="Year" value={`${n0(doc.annual.model_kwh)} kWh`} limit={`bills ${n0(doc.annual.bill_kwh)} kWh`} />
        <Score name="Before calibration" value={`${signed(doc.baseline.nmbe_pct, 0)} % / ${doc.baseline.cvrmse_pct.toFixed(0)} %`} limit="NMBE / CV(RMSE)" pass={doc.baseline.pass} />
      </div>
      <Bars doc={doc} />
      <div className="tables">
        <table data-testid="gl14-months">
          <thead><tr><th>kWh</th><th>Bill</th><th>Model</th><th>Error</th><th>Heating</th><th>Cooling</th><th>Fan</th></tr></thead>
          <tbody>
            {doc.months.map((r) => (
              <tr key={r.month}><th>{MONTHS[r.month - 1]}</th><td>{n0(r.bill_kwh)}</td><td>{n0(r.model_kwh)}</td><td>{signed(r.error_pct)} %</td><td>{n0(r.heating_kwh)}</td><td>{n0(r.cooling_kwh)}</td><td>{n0(r.fans_kwh)}</td></tr>
            ))}
          </tbody>
        </table>
        <div>
          <table>
            <thead><tr><th>Guideline 14</th><th>NMBE</th><th>CV(RMSE)</th><th>Result</th></tr></thead>
            <tbody>
              <tr><th>Monthly</th><td>±{m.limits.nmbe_pct} %</td><td>{m.limits.cvrmse_pct} %</td><td className={m.pass ? 'good' : 'bad'}>{m.pass ? 'pass' : 'fail'}</td></tr>
              <tr><th>Hourly</th><td>±{h.limits.nmbe_pct} %</td><td>{h.limits.cvrmse_pct} %</td><td>{h.scored ? (h.pass ? 'pass' : 'fail') : 'not scored'}</td></tr>
              <tr><th>Live 60 s model</th><td>{signed(doc.live_step_check.nmbe_pct, 2)} %</td><td>{doc.live_step_check.cvrmse_pct.toFixed(2)} %</td><td className={doc.live_step_check.pass ? 'good' : 'bad'}>{doc.live_step_check.pass ? 'pass' : 'fail'}</td></tr>
              {doc.holdout?.scored && (
                <tr data-testid="gl14-holdout">
                  <th>{doc.holdout.label || 'Monthly subset'}</th>
                  <td>{signed(doc.holdout.nmbe_pct ?? 0, 2)} %</td>
                  <td>{(doc.holdout.cvrmse_pct ?? 0).toFixed(2)} %</td>
                  <td className={doc.holdout.pass ? 'good' : 'bad'}>{doc.holdout.pass ? 'pass' : 'fail'}</td>
                </tr>
              )}
            </tbody>
          </table>
          <p>{doc.simulated_days} days, EnergyPlus {doc.model.engine_version}, all electric. {doc.target.note} {h.note}</p>
          <p>Fitted infiltration {doc.model.inputs.infiltration_ach.toFixed(3)} ACH, lighting {doc.model.inputs.lighting_w_per_m2.toFixed(2)} W/m². <a href={server.artifact(doc.model_id)}>Download calibrated model</a> <code>{doc.model.idf_sha256.slice(0, 12)}</code>.</p>
        </div>
      </div>
      <section><h2>2. A fresh year</h2><FreshYear server={server} contract={contract} where={where} /></section>
      <section><h2>3 and 4. Fit and holdout</h2><FitsAndHoldouts server={server} contract={contract} where={where} onOperator={onOperator} /></section>
    </main>
  );
}

function Score({ name, value, limit, pass }: { name: string; value: string; limit: string; pass?: boolean }) {
  return (
    <div className="score">
      <small>{name}</small><strong>{value}</strong>
      <small>{limit} {pass !== undefined && <b className={pass ? 'good' : 'bad'}>{pass ? '✓ pass' : '✕ fail'}</b>}</small>
    </div>
  );
}

function Bars({ doc }: { doc: Doc }) {
  const W = 960;
  const H = 200;
  const top = Math.max(...doc.months.flatMap((r) => [r.bill_kwh, r.model_kwh])) * 1.08;
  const y = (kwh: number) => (kwh / top) * H;
  const slot = W / 12;
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H + 22}`} role="img" aria-label="Monthly electricity: bill, model before and after calibration">
        {doc.months.map((r, i) => (
          <g key={r.month} transform={`translate(${i * slot} 0)`}>
            <rect className="bill" x={slot * 0.18} width={slot * 0.3} y={H - y(r.bill_kwh)} height={y(r.bill_kwh)} />
            <rect className="model" x={slot * 0.52} width={slot * 0.3} y={H - y(r.model_kwh)} height={y(r.model_kwh)} />
            <path className="before" d={`M${slot * 0.12} ${H - y(r.baseline_kwh)}H${slot * 0.88}`} />
            <text x={slot / 2} y={H + 16} textAnchor="middle">{MONTHS[r.month - 1]}</text>
          </g>
        ))}
      </svg>
      <figcaption><i className="bill" /> Bill <i className="model" /> EnergyPlus <i className="before" /> before calibration</figcaption>
    </figure>
  );
}
