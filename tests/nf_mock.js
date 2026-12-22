// Local test double of the Normal Framework app/hook/point API used by Lesson 10 (not Normal Framework itself).
// Runs the real boptest-twin hook in this Node process and stores its virtual point writes in memory.
// Every answer carries X-Test-Double, so that reports can not present this as a live Normal Framework.
//
//   node nf_mock.js <port> [token]     with a token, requests need "Authorization: Bearer <token>"
'use strict';
const http = require('http');
const fs = require('fs');
const path = require('path');
const hookPath = path.resolve(__dirname, '..', 'labs', 'tutorial10', 'nf_app', 'hooks', 'boptest_twin.js');
const hook = require(hookPath);
const manifest = require('../labs/tutorial10/nf_app/app.json');
const port = Number(process.argv[2] || 18090);
const token = process.argv[3] || '';
const packaged = path.resolve(__dirname, '..', 'labs', 'tutorial10', 'results', 'nf_app', 'static') + path.sep;
const labels = new Set(manifest.hooks[0].points.globalVariables.map((g) => g.label));
const points = new Map();
const runs = [];
let pid = 0;
const files = new Map();

const store = (label, real, ts) => points.set(label, { real, ts });
const gv = { byLabel: (label) => (labels.has(label)
  ? { uuid: 'uuid-' + label, write: async ({ real }) => store(label, real, new Date().toISOString()) } : undefined) };
const sdk = { http: { post: async (p, body) => {
  if (p !== '/api/v1/point/data') throw new Error('unexpected ' + p);
  store(body.uuid.replace('uuid-', ''), body.values[0].real, body.values[0].ts);
  return { data: { success: true } };
} } };

function send(res, code, body, type = 'application/json') {
  const raw = typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body);
  res.writeHead(code, { 'Content-Type': type, 'X-Test-Double': 'nf_mock' });
  res.end(raw);
}

http.createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  let data = '';
  req.on('data', (c) => { data += c; });
  req.on('end', async () => {
    const p = url.pathname;
    const offset = Number(url.searchParams.get('page_offset') || 0);
    const size = Number(url.searchParams.get('page_size') || 100);
    if (token && req.headers.authorization !== 'Bearer ' + token) return send(res, 401, { error: 'unauthorized' });
    if (p === '/api/v1/apps' && req.method === 'GET') return send(res, 200, { applications: [{ id: 'boptest-twin', status: 'STATUS_INSTALLED' }] });
    if (p.startsWith('/api/v1/apps/boptest-twin/files/') && req.method === 'POST') {
      files.set(p, data.length);
      return send(res, 200, {});
    }
    if (p === '/api/v1/apps/boptest-twin/hooks/boptest-twin' && req.method === 'POST') {
      const args = data ? JSON.parse(data) : {};
      const run = { pid: String(++pid), state: 'STATE_RUNNING' };
      runs.unshift(run);
      hook({ sdk, globalVariables: gv, args }).then(
        (results) => Object.assign(run, { state: 'STATE_SUCCESS', results }),
        (e) => Object.assign(run, { state: 'STATE_FAILED', results: String(e.message || e) }));
      return send(res, 200, { pid: run.pid });
    }
    if (p === '/api/v1/apps/boptest-twin/hooks/boptest-twin/runs') return send(res, 200, { runs: runs.slice(offset, offset + size) });
    if (p === '/api/v1/point/points') {
      const all = [...points.entries()].map(([name, v]) => ({ name, uuid: 'uuid-' + name, latestValue: v }));
      return send(res, 200, { points: all.slice(offset, offset + size) });
    }
    if (p.startsWith('/api/v1/apps/static/boptest-twin/')) {
      // The packaged viewer, when deploy_nf.py --package-only has built it: open this URL in a browser.
      const file = path.join(packaged, path.normalize(p.slice('/api/v1/apps/static/boptest-twin/'.length)));
      if (!file.startsWith(packaged) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return send(res, 404, 'not packaged', 'text/plain');
      const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.wasm': 'application/wasm' };
      return send(res, 200, fs.readFileSync(file), types[path.extname(file)] || 'application/octet-stream');
    }
    return send(res, 404, { error: 'not found ' + p });
  });
}).listen(port, '127.0.0.1', () => console.log('nf mock on ' + port));
