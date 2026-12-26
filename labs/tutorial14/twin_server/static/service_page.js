/** JSON helper for the twin service page: object responses get _http; arrays stay arrays. */
function twinJsonEnvelope(body, httpStatus) {
  if (Array.isArray(body)) return body;
  if (body !== null && typeof body === 'object') return { ...body, _http: httpStatus };
  return body;
}

async function twinFetch(path, { method = 'GET', body = null, allowBad = false } = {}) {
  const r = await fetch(path, {
    method: body ? 'POST' : method,
    headers: body ? { 'Content-Type': 'application/json', 'Idempotency-Key': String(Date.now()) } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok && !allowBad) throw new Error(j.detail || j.error || r.statusText);
  return twinJsonEnvelope(j, r.status);
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { twinJsonEnvelope, twinFetch };
}