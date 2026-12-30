import { useEffect, useState } from 'react';
import type { Guideline14 as Doc, TwinServer } from '../lib/twinServer';
import type { Contract } from '../lib/contract';
import { FitsAndHoldouts, FreshYear } from './FreshYear';
import { RepeatYear } from './RepeatYear';
import { ScoreBadge } from './ScoreBadge';
import type { Score as Judged } from '../lib/identity';
import { useDoc } from './workbench/parts';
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
  const active = doc.score_of_active;
  const another = !!active && !active.text_matches_reference; // then the stored score is that of the bundled house
  return (
    <main className="gl14" data-testid="gl14">
      <header className="gl14-intro">
        <small>Calibration · ASHRAE Guideline 14</small>
        <h1>Annual energy calibration</h1>
        {!another && <p>{doc.target.kind === 'synthetic' ? 'Synthetic reference bills' : 'Calibration target'} · {doc.simulated_days} simulated days. {doc.target.note}</p>}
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
      {another && <OwnScore server={server} score={active} limits={m.limits} />}
      <Box closed={another}>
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
      </Box>
      <section><h2>2. A fresh year</h2><FreshYear server={server} contract={contract} where={where} />
        <h3>The calibrated year of an import, again</h3><RepeatYear server={server} contract={contract} where={where} /></section>
      <section><h2>3 and 4. Fit and holdout</h2><FitsAndHoldouts server={server} contract={contract} where={where} onOperator={onOperator} /></section>
    </main>
  );
}

/** The stored score of the bundled house. With another model active it is folded, so nobody takes its numbers for those of that model. */
export function Box({ closed, children }: { closed: boolean; children: React.ReactNode }) {
  return closed ? <details className="gl14-example" data-testid="gl14-example"><summary>Example: the stored score of the bundled house. It says nothing about the active model.</summary>{children}</details> : <>{children}</>;
}

/** What this server found when it repeated the year of a model that was brought in. */
export function OwnScore({ server, score, limits: usual }: { server: TwinServer; score: Judged; limits: { nmbe_pct: number; cvrmse_pct: number } }) {
  const v = score.evidence?.verified;
  const { doc } = useDoc<{ calibration: { verified: null | { checked_at: string; fuel: string; measured_kwh?: number[]; modeled_kwh?: number[] } } }>(server, v && score.evidence?.import_id ? `/api/model/imports/${score.evidence.import_id}` : null);
  const last = doc?.calibration.verified;
  const months = v && last?.measured_kwh && last.modeled_kwh && last.checked_at === v.checked_at && last.fuel === v.fuel ? { bills: last.measured_kwh, model: last.modeled_kwh } : null; // only of the check that is shown
  if (!v) return <p data-testid="gl14-own">No year of this model has been compared with bills here.</p>;
  const limits = v.limits ?? usual; // a check of an older version has none of its own
  const sum = (x: number[]) => x.reduce((a, b) => a + b, 0);
  return (
    <div data-testid="gl14-own">
      <div className="scores">
        <Score name="NMBE" value={`${signed(v.nmbe_pct, 2)} %`} limit={`limit ±${limits.nmbe_pct} %`} pass={Math.abs(v.nmbe_pct) <= limits.nmbe_pct} />
        <Score name="CV(RMSE)" value={`${v.cvrmse_pct.toFixed(2)} %`} limit={`limit ${limits.cvrmse_pct} %`} pass={v.cvrmse_pct <= limits.cvrmse_pct} />
        {months && <Score name="Year" value={`${n0(sum(months.model))} kWh`} limit={`bills ${n0(sum(months.bills))} kWh`} />}
      </div>
      {months && (
        <table><caption>{v.fuel}, repeated here on {v.checked_at.slice(0, 10)}</caption><thead><tr><th>kWh</th><th>Bill</th><th>Model</th><th>Error</th></tr></thead>
          <tbody>{months.bills.map((bill, i) => <tr key={MONTHS[i]}><th>{MONTHS[i]}</th><td>{n0(bill)}</td><td>{n0(months.model[i])}</td><td>{bill ? `${signed(100 * (months.model[i] / bill - 1))} %` : '—'}</td></tr>)}</tbody></table>
      )}
      {v.caveats?.map((c) => <p key={c}>{c}</p>)}
      {score.applies !== true && <p role="status">These numbers belong to other inputs than the active ones: {score.reason}.</p>}
    </div>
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
