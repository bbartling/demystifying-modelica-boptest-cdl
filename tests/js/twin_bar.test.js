// Lesson 10 browser trigger: accept only the run that this click started.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { runHookOnce } = require(path.resolve(__dirname, '../../labs/tutorial10/nf_app/static/twin_bar.js'));

function server(runs, { pid, fail } = {}) {
  const seen = { posts: 0, id: null };
  return { seen, io: {
    tries: 3, wait: async () => {},
    post: async (url, body) => { seen.posts += 1; seen.id = body.request_id; if (fail) throw fail; return pid ? { pid } : {}; },
    getJson: async (url) => {
      const q = new URL(url, 'http://x').searchParams;
      const from = Number(q.get('page_offset'));
      return { runs: (typeof runs === 'function' ? runs(seen) : runs).slice(from, from + Number(q.get('page_size'))) };
    },
  } };
}
const old = { pid: '1', state: 'STATE_SUCCESS', results: { status: 'running' } };

test('an older success is not accepted when the trigger returns no pid', async () => {
  const { io, seen } = server([old]);
  const out = await runHookOnce({ action: 'step' }, io);
  assert.deepEqual([out.ok, out.state, seen.posts], [false, 'outcome unknown', 1]);
});

test('without a pid the request id identifies the run', async () => {
  const { io } = server((s) => [old, { pid: '9', state: 'STATE_SUCCESS', results: { request_id: s.id, status: 'ok' } }]);
  assert.equal((await runHookOnce({ action: 'step' }, io)).ok, true);
});

test('the run is found on the second page', async () => {
  const newer = Array.from({ length: 30 }, (_, i) => ({ pid: 'n' + i, state: 'STATE_SUCCESS', results: {} }));
  const { io } = server([...newer, { pid: '42', state: 'STATE_FAILED', results: 'boom' }], { pid: '42' });
  const out = await runHookOnce({ action: 'step' }, io);
  assert.deepEqual([out.ok, out.state, out.result], [false, 'STATE_FAILED', 'boom']);
});

test('a refused trigger is reported and not repeated', async () => {
  const { io, seen } = server([old], { fail: Object.assign(new Error('hook HTTP 403'), { refused: true }) });
  const out = await runHookOnce({ action: 'step' }, io);
  assert.deepEqual([out.ok, out.state, seen.posts], [false, 'trigger refused', 1]);
});
