/** Regression: service page JSON envelope must not break array API responses (/api/runs, /api/models). */
const { strict: assert } = require('node:assert');
const { test } = require('node:test');
const path = require('node:path');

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