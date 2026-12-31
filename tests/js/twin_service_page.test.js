/** Regression: service page JSON envelope must not break array API responses (/api/runs, /api/models). */
const { strict: assert } = require('node:assert');
const { test } = require('node:test');
const path = require('node:path');

test('service page displays the active IDF and keeps reference scores off imports', async () => {
  const html = require('node:fs').readFileSync(path.join(__dirname, '../../energyplus-twin/twin_server/static/index.html'), 'utf8');
  const elements = {}, requests = [];
  const health = { ok: true, model_sha256: 'first', weather: { location: 'A & B' } };
  const responses = {
    health, 'api/demo': { models: [{ model_id: 'sample' }] },
    'api/calibration/guideline14': { monthly: { nmbe_pct: 0, cvrmse_pct: 0, pass: true }, same_model_as_live_twin: false },
    'api/runs?active=true': [],
  };
  let refresh;
  require('node:vm').runInNewContext(html.split('<script>')[1].split('</script>')[0], {
    document: { getElementById: id => elements[id] ??= {} },
    setInterval: fn => { refresh = fn; },
    twinFetch: async url => responses[url],
    fetch: async url => {
      requests.push(url);
      return { ok: true, text: async () => 'Building,' + health.model_sha256 + ';' };
    },
  });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(elements.idf.textContent, 'Building,first;');
  assert.equal(elements['model-summary'].hidden, true);
  assert.match(elements.gl14.textContent, /unavailable/);
  assert.match(elements.facts.innerHTML, /A &amp; B/);
  await refresh();
  health.model_sha256 = 'second';
  await refresh();
  assert.equal(elements.idf.textContent, 'Building,second;');
  assert.deepEqual(requests, ['api/model/idf', 'api/model/idf']);
});

const { twinJsonEnvelope, twinFetch } = require(path.join(
  __dirname,
  '../../energyplus-twin/twin_server/static/service_page.js',
));

test('twinJsonEnvelope keeps arrays iterable', () => {
  const runs = [{ run_id: 'abc', status: 'running' }];
  const out = twinJsonEnvelope(runs, 200);
  assert.equal(Array.isArray(out), true);
  assert.deepEqual(out, runs);
  assert.equal([...out].length, 1);
});

test('twinJsonEnvelope adds _http to objects only', () => {
  assert.deepEqual(twinJsonEnvelope({ ok: true, detail: 'fine' }, 503), { ok: true, detail: 'fine', _http: 503 });
});

test('twinFetch maps array JSON without wrapping', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => ({
    ok: true,
    status: 200,
    json: async () => [{ run_id: 'r1' }],
  });
  try {
    const runs = await twinFetch('/api/runs?active=true');
    assert.deepEqual(runs, [{ run_id: 'r1' }]);
    assert.equal(Array.isArray(runs), true);
  } finally {
    globalThis.fetch = original;
  }
});

test('twinFetch maps object JSON with _http', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ stopped: [] }),
  });
  try {
    const out = await twinFetch('/api/runs/reset', { body: {} });
    assert.deepEqual(out, { stopped: [], _http: 200 });
  } finally {
    globalThis.fetch = original;
  }
});
