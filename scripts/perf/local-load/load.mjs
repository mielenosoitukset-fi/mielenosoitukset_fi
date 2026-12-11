// Open-loop load generator: requests start on a fixed schedule whatever the
// answers do, and latency counts from the scheduled start (no coordinated omission).
import { Agent, request } from 'node:http';
import { readFileSync, writeFileSync } from 'node:fs';

const [, , name, base, rate, seconds, mixFile, outFile, burst] = process.argv;
// Load tests never run against production: only loopback targets are accepted.
if (!/^http:\/\/(127\.0\.0\.1|localhost|\[::1\]):\d+$/.test(base)) {
  console.error('load.mjs: target must be http://127.0.0.1:<port> (local stack only)');
  process.exit(2);
}
const agent = new Agent({ keepAlive: true, maxSockets: Number(process.env.MAX_SOCKETS || 1024) });
const get = (url) => new Promise((resolve, reject) => {
  const req = request(url, { agent, headers: { accept: 'text/html,application/json' } }, (response) => {
    const headersAt = performance.now();
    response.on('data', () => {});
    response.on('end', () => resolve({ status: response.statusCode, headersAt, timing: response.headers['server-timing'] }));
    response.on('error', reject);
  });
  req.setTimeout(30_000, () => req.destroy(new Error('timeout')));
  req.on('error', reject);
  req.end();
});
const mix = JSON.parse(readFileSync(mixFile, 'utf8'));
const weights = mix.reduce((sum, item) => sum + item.weight, 0);
let seed = 12345;
const random = () => ((seed = (seed * 1103515245 + 12345) % 2 ** 31) / 2 ** 31);
const pick = () => {
  let x = random() * weights;
  for (const item of mix) { if ((x -= item.weight) < 0) return item; }
  return mix.at(-1);
};
const path = (item) => item.paths[Math.floor(random() * item.paths.length)];

const total = burst ? Number(burst) : Math.round(Number(rate) * Number(seconds));
const interval = burst ? 0 : 1000 / Number(rate);
const results = [];
const failures = [];
const started = performance.now();
await new Promise((resolve) => {
  let sent = 0, done = 0;
  const fire = (index) => {
    const item = pick();
    const scheduled = started + index * interval;
    const sentAt = performance.now();
    const target = path(item);
    get(base + target)
      .then(({ status, headersAt, timing }) => {
        if (status >= 500) failures.push({ target, status, timing, ttfb: +(headersAt - scheduled).toFixed(1) });
        results.push({ family: item.family, status, ttfb: headersAt - scheduled, queue: sentAt - scheduled, total: performance.now() - scheduled });
      })
      .catch((error) => results.push({ family: item.family, status: 0, error: String(error.code || error.message), ttfb: performance.now() - scheduled }))
      .finally(() => { if (++done === total) resolve(); });
  };
  const tick = () => {
    const now = performance.now();
    while (sent < total && started + sent * interval <= now) fire(sent++);
    if (sent < total) setTimeout(tick, Math.max(0, Math.min(5, started + sent * interval - now)));
  };
  tick();
});
const elapsed = (performance.now() - started) / 1000;
const pct = (xs, p) => { if (!xs.length) return null; const s = [...xs].sort((a, b) => a - b); const k = (s.length - 1) * p; const f = Math.floor(k); const c = Math.min(f + 1, s.length - 1); return +(s[f] + (s[c] - s[f]) * (k - f)).toFixed(1); };
const boot = (xs, p) => { let r = 99; const rnd = () => ((r = (r * 1103515245 + 12345) % 2 ** 31) / 2 ** 31); const est = []; for (let i = 0; i < 2000; i++) { const sample = Array.from(xs, () => xs[Math.floor(rnd() * xs.length)]); est.push(pct(sample, p)); } est.sort((a, b) => a - b); return [est[50], est[1949]]; };
const ok = results.filter((r) => r.status >= 200 && r.status < 400);
const ttfb = ok.map((r) => r.ttfb);
const statuses = {};
for (const r of results) { const key = r.status || r.error; statuses[key] = (statuses[key] || 0) + 1; }
const families = {};
for (const r of ok) (families[r.family] ||= []).push(r.ttfb);
const summary = {
  profile: name, target: burst ? `${burst} at once` : `${rate}/s for ${seconds} s`, n: results.length, ok: ok.length,
  error_rate: +((results.length - ok.length) / results.length).toFixed(4), statuses,
  achieved_per_s: +(results.length / elapsed).toFixed(1), elapsed_s: +elapsed.toFixed(2),
  ttfb_ms: { p50: pct(ttfb, 0.5), p75: pct(ttfb, 0.75), p95: pct(ttfb, 0.95), p99: pct(ttfb, 0.99), max: pct(ttfb, 1),
    p50_ci95: boot(ttfb, 0.5), p95_ci95: boot(ttfb, 0.95) },
  by_family_p50_p95: Object.fromEntries(Object.entries(families).map(([k, v]) => [k, [pct(v, 0.5), pct(v, 0.95), v.length]])),
};
summary.failures = failures.slice(0, 50);
writeFileSync(outFile, JSON.stringify(summary, null, 1));
console.log(JSON.stringify({ profile: name, n: summary.n, ok: summary.ok, achieved: summary.achieved_per_s, ttfb: summary.ttfb_ms, statuses }));
