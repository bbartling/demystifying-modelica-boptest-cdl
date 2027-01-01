import { useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { loadBuildings, loadModel, type Model, plain } from './data';
import Details from './Details';
import Duo from './Duo';
import Xray from './Xray';
import { assumedOf, type Calibration, get, LIMIT_C, type Minute, miss, type Pair, type Project, send, trend, verdict, zoneOf } from './link';
import './office.css';

type Lamp = 'green' | 'amber' | 'red' | 'grey';
const STEPS = ['Model', 'Calibrate', 'Link', 'Live'] as const;
type Step = 0 | 1 | 2 | 3;
const MONTHS = 'JFMAMJJASOND';
const f = (n: number, digits = 1) => n.toFixed(digits).replace('-', '−');

function Months({ c }: { c: Calibration }) {
  const [on, setOn] = useState<number | null>(null);
  const top = Math.max(...(c.bills ?? []), ...(c.model ?? [])) * 1.08;
  return (
    <div className="months" onPointerLeave={() => setOn(null)}>
      {c.model!.map((m, i) => (
        <div key={i} className="month" tabIndex={0} onPointerEnter={() => setOn(i)} onFocus={() => setOn(i)} onBlur={() => setOn(null)}>
          <div className="bars">
            {c.bills && <i className="bill" style={{ height: `${(c.bills[i] / top) * 100}%` }} />}
            <i className="made" style={{ height: `${(m / top) * 100}%` }} />
          </div>
          <span>{MONTHS[i]}</span>
          {on === i && <div className="says">{c.bills && <p><i className="bill" />Bill <b>{Math.round(c.bills[i]).toLocaleString('en-US')}</b></p>}<p><i className="made" />Model <b>{Math.round(m).toLocaleString('en-US')}</b> kWh</p></div>}
        </div>
      ))}
    </div>
  );
}

/** One number of Guideline 14 on its scale. The shaded part is what is allowed. */
function Gauge({ name, value, limit, signed }: { name: string; value: number; limit: number; signed?: boolean }) {
  const far = limit * 2, x = (v: number) => (signed ? 50 + (v / far) * 50 : (v / far) * 100), ok = Math.abs(value) <= limit;
  return (
    <div className="gauge">
      <div className="row"><span>{name}</span><b>{f(value)}%</b></div>
      <div className="track"><i style={{ left: `${signed ? x(-limit) : 0}%`, right: `${100 - x(limit)}%` }} /><em data-ok={ok || undefined} style={{ left: `${Math.min(100, Math.max(0, x(value)))}%` }} /></div>
      <small>{signed ? `within ±${limit}%` : `up to ${limit}%`}</small>
    </div>
  );
}

function Bills({ id, onDone, onClose, had }: { id: string; onDone: () => void; onClose?: () => void; had: boolean }) {
  const [text, setText] = useState<string[]>(Array(12).fill('')), [error, setError] = useState('');
  const put = (i: number, v: string) => {
    const many = v.trim().split(/[\s;]+|,(?!\d{3}\b)/).filter(Boolean); // a pasted row or column from a spreadsheet fills the rest
    setText((old) => (many.length > 1 ? old.map((o, k) => (k >= i && k - i < many.length ? many[k - i] : o)) : old.map((o, k) => (k === i ? v : o))));
  };
  const save = (body: number[] | null) => send(`${id}/bills`, body).then(onDone, (e) => setError(e.message));
  const values = text.map((x) => Number(x.replace(/,/g, '')));
  return (
    <form className="bills" onSubmit={(e) => { e.preventDefault(); save(values); }}>
      <h3>Electricity bills, kWh</h3>
      <div>{text.map((v, i) => <label key={i}>{'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ')[i]}<input inputMode="decimal" value={v} onChange={(e) => put(i, e.target.value)} onPaste={(e) => { e.preventDefault(); put(i, e.clipboardData.getData('text')); }} /></label>)}</div>
      {error && <p className="error">{error}</p>}
      <button className="main" disabled={text.some((x) => !x.trim()) || values.some((x) => !(x >= 0))}>Compare</button>
      {had && <button type="button" onClick={() => save(null)}>Remove mine</button>}
      {onClose && <button type="button" onClick={onClose}>Cancel</button>}
    </form>
  );
}

/** The file that takes the building from the office to the site. */
function Package({ id, c }: { id: string; c: Calibration }) {
  return <><a className="main" href={`data/${id}/package`} download>Download building package</a><p className="note">{c.pass ? `Load it in the site app. ${c.practice ? 'It passed with practice bills, so its numbers are for a demonstration.' : `Checked with: ${c.basis?.toLowerCase()}.`}` : 'Not calibrated yet. The site app can show it, but do not trust its numbers.'}</p></>;
}

function Office() {
  const [list, setList] = useState<{ id: string; name: string }[]>([]), [id, setId] = useState(location.hash.slice(1));
  const [p, setP] = useState<Project | null>(null), [model, setModel] = useState<Model | null>(null), [rows, setRows] = useState<Minute[]>([]), [rooms, setRooms] = useState<Pair[]>([]), [picked, setPicked] = useState<string>();
  const [step, setStep] = useState<Step | null>(null), [edit, setEdit] = useState(false), [error, setError] = useState(''), [refused, setRefused] = useState(''), [busy, setBusy] = useState(false); // refused: what was asked for and not done. The next look at the link does not wipe it away
  useEffect(() => { if (!refused) return; const timer = setTimeout(() => setRefused(''), 20000); return () => clearTimeout(timer); }, [refused]);
  const asking = useRef(0), drawn = useRef(0);
  const read = useCallback(() => { // a late answer changes nothing
    if (!id) return Promise.resolve();
    const mine = ++asking.current;
    return get<Project>(`${id}/project`).then((x) => { if (mine > drawn.current) { drawn.current = mine; setP(x); setError(''); } }, (e) => setError(e.message));
  }, [id]);
  useEffect(() => { loadBuildings().then((b) => { setList(b); setId((i) => (b.some((x) => x.id === i) ? i : b[0].id)); }, (e) => setError(e.message)); }, []);
  useEffect(() => {
    if (!id) return;
    let alive = true;
    history.replaceState(null, '', `#${id}`);
    setP(null); setModel(null); setRows([]); setRooms([]); setPicked(undefined); setStep(null); setEdit(false); setRefused('');
    read();
    loadModel(id).then((m) => alive && setModel(m), (e) => alive && setError(e.message));
    const timer = setInterval(read, 5000);
    return () => { alive = false; clearInterval(timer); };
  }, [id, read]);
  const now = p?.id === id ? p : null, sensor = picked && rooms.some((r) => r.point === picked) ? picked : undefined, state = now?.live.state, session = now?.live.raw.session ?? null;
  const linked = !!session && state !== 'off';
  useEffect(() => {
    setRooms([]); setPicked(undefined); // the rooms of one link never stand beside the state of another one
    if (!id || !linked) return;
    let alive = true, asked = 0, last = 0;
    const load = () => { const mine = ++asked; return get<{ session: string | null; rooms: Pair[] }>(`${id}/now`).then((r) => {
      if (!alive || mine < last || r.session !== session) return;
      last = mine;
      setRooms(r.rooms);
      const worst = [...r.rooms].sort((a, b) => Math.abs(b.sensor - b.model) - Math.abs(a.sensor - a.model))[0]; // the curve is that of the room that is furthest off, and stays with it
      setPicked((old) => (r.rooms.some((x) => x.point === old) ? old : worst?.point));
    }, () => undefined); }; // what is there gets old by itself
    load();
    const timer = setInterval(load, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, [id, linked, session]);
  useEffect(() => {
    setRows([]); // the curve of another room, or of a link before, is not that of this one
    if (!sensor || !linked) return;
    let alive = true;
    const load = () => trend(id, sensor).then((r) => alive && setRows(r), () => undefined);
    load();
    const timer = setInterval(load, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, [id, sensor, linked, session]);

  const c = now?.calibration, live = now?.live, off = miss(rows), all = live && live.state !== 'off' ? verdict(live, rooms, Date.now()) : null;
  const assumed = assumedOf(live ?? null);
  const shown = rooms.find((r) => r.point === sensor), zone = shown && model ? model.zones[zoneOf(model.zones, shown.twin)] : undefined, name = zone ? plain(zone.name) : shown?.point ?? '';
  const odd = now?.comfort[0];
  const lamps: [Lamp, string][] = !now ? STEPS.map(() => ['grey', '']) : [
    odd ? ['amber', `${odd.count === odd.rooms ? (odd.rooms > 1 ? 'All rooms' : 'Room') : `${odd.count} of ${odd.rooms} rooms`} too ${odd.what} in ${odd.season}`] : ['green', 'Ready'],
    c!.pass ? ['green', c!.practice ? 'Passes · practice bills' : 'Passes · monthly'] : c!.pass === false ? ['red', 'Not there yet'] : ['amber', c!.working ? 'Simulating a year' : 'Needs bills'],
    live!.state === 'off' ? ['grey', 'Not linked'] : live!.state === 'silent' ? ['red', 'Went silent'] : ['green', live!.practice ? 'Practice link' : 'Linked'],
    live!.state === 'off' || live!.state === 'silent' ? ['grey', 'Waiting'] : [all!.lamp, all!.text],
  ];
  const last = (key: 'measured' | 'simulated') => { const v = [...rows].reverse().find((r) => r[key] !== null)?.[key]; return v == null ? '–' : `${f(v * 1.8 + 32)}°F`; };
  const next = lamps.findIndex(([l]) => l !== 'green'), open = (step ?? (next < 0 ? 3 : next)) as Step;
  const act = (work: Promise<unknown>) => { setBusy(true); setRefused(''); work.catch((e) => setRefused(e.message)).then(read).finally(() => setBusy(false)); };

  return (
    <main>
      <header>
        <h1>Model desk</h1>
        <div className="tabs">{list.map((b) => <button key={b.id} aria-pressed={b.id === id} onClick={() => setId(b.id)}>{b.name}</button>)}</div>
        {now?.advanced && <a href={now.advanced} target="_blank" rel="noreferrer">Advanced</a>}
      </header>
      <ol>
        {STEPS.map((name, i) => (
          <li key={name} data-lamp={lamps[i][0]} data-open={open === i || undefined}>
            <button onClick={() => { setStep(i as Step); setEdit(false); }} aria-current={open === i ? 'step' : undefined}><i /><b>{name}</b><span>{lamps[i][1]}</span></button>
          </li>
        ))}
        <li className="edge" aria-hidden="true"><span>Office</span><span>On site</span></li>
      </ol>
      {(refused || error) && <p className="error">{refused || error}</p>}
      {now && c && live && (
        <section key={`${id}${open}`}>
          {open === 0 && (model ? <Xray key={id} model={model} /> : <div className="wait"><i />Opening the model</div>)}
          {open === 1 && (
            <>
              <div className="wide">{c.model ? <><p className="key">{c.bills && <><i className="bill" />Bills</>}<i className="made" />Model</p><Months c={c} /></> : <div className="wait"><i />{c.error ?? 'Simulating a year'}</div>}</div>
              <div className="side">
                {edit || (!c.bills && c.model) ? <Bills id={id} had={Boolean(c.bills) && !c.practice} onDone={() => { setEdit(false); read(); }} onClose={c.bills ? () => setEdit(false) : undefined} /> : c.pass !== undefined && (
                  <>
                    <h2 data-tone={c.pass ? 'green' : 'red'}>{c.pass ? 'Passes' : c.nmbe! > 5 ? 'Model uses too little' : c.nmbe! < -5 ? 'Model uses too much' : 'Months are uneven'}</h2>
                    <Gauge name="Year (NMBE)" value={c.nmbe!} limit={5} signed />
                    <Gauge name="Month by month (CV)" value={c.cvrmse!} limit={15} />
                    <p className="note">Guideline 14 limits. {c.practice ? 'Practice bills, not a real building' : `${c.basis}: it says nothing about gas or single rooms`}</p>
                    {c.pass ? <button className="main" onClick={() => setStep(2)}>Link the building</button> : now.advanced && <a className="main" href={now.advanced} target="_blank" rel="noreferrer">Adjust the model</a>}
                    <button onClick={() => setEdit(true)}>Use my bills</button>
                  </>
                )}
              </div>
            </>
          )}
          {open === 2 && (
            <div className="cable" data-on={live.state !== 'off' || undefined} data-lost={live.state === 'silent' || undefined}>
              <div><b>EnergyPlus</b><span>Office</span></div><svg viewBox="0 0 300 40" preserveAspectRatio="none"><path d="M0 20H300" vectorEffect="non-scaling-stroke" /></svg><div><b>{live.practice ? 'Practice' : 'Edge'}</b><span>{live.practice ? 'Made readings' : 'Normal Framework'}</span></div>
              <footer>
                {live.state === 'off' ? <>{<Package id={id} c={c} />}<div className="ways"><a href={`data/${id}/points`} download>Point list</a><button disabled={busy} onClick={() => act(send(`${id}/link`, true))}>Wait for readings</button>{live.can_practice ? <button disabled={busy} onClick={() => act(send(`${id}/practice`, true))}>Try a practice link</button> : null}</div></>
                  : <><h2 data-tone={live.state === 'silent' ? 'red' : 'green'}>{live.state === 'silent' ? 'No readings arrive' : 'Linked'}</h2>{now.site && <a className="main" href={now.site} target="_blank" rel="noreferrer">Open the site app</a>}<button disabled={busy} onClick={() => act(send(`${id}/${live.practice ? 'practice' : 'link'}`, { on: false, session }))}>Unlink</button></>}
              </footer>
            </div>
          )}
          {open === 3 && (live.state === 'off' ? <div className="empty"><h2>Not linked</h2><button className="main" onClick={() => setStep(2)}>Go to Link</button></div> : (
            <>
              <div className="wide">{off ? <><p className="key"><b>{name}</b><i className="sensor" />Sensor <b>{last('measured')}</b><i className="model" />Model <b>{last('simulated')}</b></p><Duo rows={rows} height={240} /></> : <div className="wait"><i />The model is warming up. This takes a few minutes.</div>}</div>
              <div className="side">{off && <><h2 data-tone={all!.lamp}>{all!.text}</h2><p className="huge">{f(off.size * 1.8)}<small>°F apart</small></p><p className="note">This room: {name}, {off.count} minutes. Limit {f(LIMIT_C * 1.8, 0)} °F{live.practice ? '. Practice readings' : ''}</p><p className="note">{all!.fresh} of {all!.sensors} {all!.sensors === 1 ? 'room sensor reports' : 'room sensors report'}{all!.far > 0 ? `, ${all!.far} off` : ''}. Enough history: {all!.known} of {all!.sensors}</p>{assumed.length > 0 && <p className="note">Nobody sends all of the weather. EnergyPlus assumes {assumed.join(', ')}.</p>}{all!.lamp !== 'green' && live.state !== 'warming' && now.site && <a className="main" href={now.site} target="_blank" rel="noreferrer">Investigate difference</a>}{all!.lamp !== 'green' && live.state !== 'warming' && <p className="note">Look at sensor, schedule and equipment before the model.</p>}</>}</div>
            </>
          ))}
        </section>
      )}
      {id && now && <Details key={`d${id}`} id={id} />}
    </main>
  );
}
createRoot(document.getElementById('root')!).render(<Office />);
