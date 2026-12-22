// Local test double of the Normal Framework app/hook/point API used by Lesson 10 (not Normal Framework itself).
// Runs the real boptest-twin hook in this Node process and stores its virtual point writes in memory.
'use strict';
const http = require('http');
const path = require('path');
const hookPath = path.resolve(__dirname, '..', 'labs', 'tutorial10', 'nf_app', 'hooks', 'boptest_twin.js');
const hook = require(hookPath);
const port = Number(process.argv[2] || 18090);
const points = new Map();
const runs = [];
let pid = 0;
const files = new Map();

const gv = { byLabel: (label) => ({ uuid: 'uuid-' + label, write: async ({ real }) => points.set(label, real) }) };
const sdk = { http: { post: async (p, body) => {
  if (p !== '/api/v1/point/data') throw new Error('unexpected ' + p);
  points.set(body.uuid.replace('uuid-', ''), body.values[0].real);
  return { data: { success: true } };
} } };

function send(res, code, body, type = 'application/json') {
  const raw = typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body);
  res.writeHead(code, { 'Content-Type': type });
  res.end(raw);
}

http.createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  let data = '';
  req.on('data', (c) => { data += c; });
  req.on('end', async () => {
    const p = url.pathname;
    if (p === '/api/v1/apps' && req.method === 'GET') return send(res, 200, { applications: [{ id: 'boptest-twin', status: 'STATUS_INSTALLED' }] });
    if (p.startsWith('/api/v1/apps/boptest-twin/files/') && req.method === 'POST') {
      files.set(p, data.length);
      return send(res, 200, {});
    }
    if (p === '/api/v1/apps/boptest-twin/hooks/boptest-twin' && req.method === 'POST') {
      const args = data ? JSON.parse(data) : {};
      const id = String(++pid);
      try {
        const result = await hook({ sdk, globalVariables: gv, args });
        runs.unshift({ pid: id, state: 'STATE_SUCCESS', results: result });
      } catch (e) {
        runs.unshift({ pid: id, state: 'STATE_FAILED', results: String(e.message || e) });
      }
      return send(res, 200, { pid: id });
    }
    if (p === '/api/v1/apps/boptest-twin/hooks/boptest-twin/runs') return send(res, 200, { runs: runs.slice(0, 5) });
    if (p === '/api/v1/point/points') {
      const offset = Number(url.searchParams.get('page_offset') || 0);
      const all = [...points.entries()].map(([name, v]) => ({ name, uuid: 'uuid-' + name, latestValue: { real: v } }));
      return send(res, 200, { points: all.slice(offset, offset + 200) });
    }
    if (p.startsWith('/api/v1/apps/static/boptest-twin/')) return send(res, 200, 'static', 'text/plain');
    return send(res, 404, { error: 'not found ' + p });
  });
}).listen(port, '127.0.0.1', () => console.log('nf mock on ' + port));
