// Rules for loading the live site, following the VELOCITY production testing
// protocol:
// - a gate file that the coordinator opens and closes;
// - a request budget, counted from the browser's own network events over a
//   rolling minute;
// - a run ledger with a start record before the first request and an end
//   record after the last;
// - stop conditions.
// The budget, the night window and the ledger location all come from the gate
// file, so this repository holds no private values.
import { appendFileSync, readFileSync } from 'node:fs';
import { isIP } from 'node:net';
import { dirname, isAbsolute, join } from 'node:path';

export const STOP_CONDITIONS = [
  'cf-mitigated on any response from the site',
  'HTTP 403, 429 or 5xx on any response from the site',
  'HTML TTFB over the limit',
  'gate closed or unreadable',
  'source address changed or unknown',
  'planned end reached',
  'night window (Helsinki time, from the gate file)',
];

export const isStopStatus = status => status === 403 || status === 429 || status >= 500;

/** True for URLs on one of the domains or a subdomain of one. */
export function domainMatcher(domains) {
  return url => {
    let host;
    try { host = new URL(url).hostname; } catch { return false; }
    return domains.some(domain => host === domain || host.endsWith(`.${domain}`));
  };
}

/** The gate file, with `open` strictly true or false and the ledger path made absolute. */
export function readGate(file) {
  const gate = JSON.parse(readFileSync(file, 'utf8'));
  const ledger = typeof gate.ledger === 'string' && gate.ledger
    ? (isAbsolute(gate.ledger) ? gate.ledger : join(dirname(file), gate.ledger)) : null;
  return { ...gate, open: gate.open === true, ledger };
}

/** True when `now` is inside the "HH:MM-HH:MM" window in Helsinki time; the window may wrap midnight. */
export function insideWindow(window, now = new Date()) {
  const match = /^(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})$/.exec(window ?? '');
  if (!match) throw new Error(`Bad time window "${window}"`);
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Helsinki', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
    .formatToParts(now);
  const minutes = Number(parts.find(part => part.type === 'hour').value) * 60 + Number(parts.find(part => part.type === 'minute').value);
  const from = Number(match[1]) * 60 + Number(match[2]);
  const to = Number(match[3]) * 60 + Number(match[4]);
  return from <= to ? minutes >= from && minutes < to : minutes >= from || minutes < to;
}

/**
 * Requests in a rolling window. A request is counted when it starts and taken
 * back when the browser serves it from cache or blocks it, so the count is the
 * requests that reached the network. `max` is the most seen in one window,
 * read at request start, so it is an upper bound.
 */
export function requestBudget(cap, windowMs = 60000, clock = Date.now) {
  const live = new Map();
  let total = 0;
  let max = 0;
  const prune = now => { for (const [key, at] of live) if (at <= now - windowMs) live.delete(key); };
  return {
    cap,
    record(key) {
      const now = clock();
      prune(now);
      live.set(key, now);
      total++;
      max = Math.max(max, live.size);
    },
    forget(key) { if (live.delete(key)) total--; },
    inWindow() { prune(clock()); return live.size; },
    get total() { return total; },
    get max() { return max; },
    /** Milliseconds until `reserve` more requests fit under the cap; 0 when they fit now. */
    waitMs(reserve) {
      const now = clock();
      prune(now);
      let need = live.size + reserve - this.cap;
      if (need <= 0) return 0;
      need = Math.min(need, live.size);
      const times = [...live.values()].sort((a, b) => a - b);
      return Math.max(1, times[need - 1] + windowMs - now + 1);
    },
  };
}

/**
 * The address in a cdn-cgi/trace body, rebuilt from its four numbers. The
 * trace is fetched from 1.1.1.1 over IPv4, so only an IPv4 address passes, and
 * none of the response's own text reaches the ledger.
 */
export function addressFromTrace(body) {
  const text = /^ip=(.+)$/m.exec(body)?.[1]?.trim();
  if (!text) throw new Error('the trace gave no ip= line');
  if (isIP(text) !== 4) throw new Error('the trace ip= line is not an IPv4 address');
  return text.split('.').map(octet => Number.parseInt(octet, 10)).join('.');
}

/** The address Cloudflare sees for this machine, from 1.1.1.1/cdn-cgi/trace. */
export async function sourceAddress(timeoutMs = 10000) {
  const response = await fetch('https://1.1.1.1/cdn-cgi/trace', { signal: AbortSignal.timeout(timeoutMs) });
  return addressFromTrace(await response.text());
}

const sleep = ms => new Promise(done => setTimeout(done, ms));
const shortUrl = url => { try { const parsed = new URL(url); return `${parsed.host}${parsed.pathname}`; } catch { return url; } };
const header = (headers, name) => Object.entries(headers ?? {}).find(([key]) => key.toLowerCase() === name)?.[1] ?? null;

/**
 * One guarded run. Call start() before the first request to the site, check()
 * and checkAddress() before each chunk, waitForBudget() before each load,
 * afterLoad() after it, and end() once at the end. The network observer
 * methods (onRequest, onUncounted, onResponse) go to newMeasuredContext.
 * After any stop condition, stopReason is set and stays set; onStop is called
 * once so the caller can abandon the load in progress.
 *
 * The gate and the ledger are the files named by gateFile, unless the caller
 * gives gateSource (returns the gate, with received_at when it is a copy) and
 * appendLedger (writes one record and resolves once it is stored), as a run
 * controlled from another machine does. A gate copy older than maxGateAgeMs
 * counts as closed.
 */
/** The longest stop reason kept, in characters. */
export const STOP_REASON_MAX = 300;

export function createLiveGuard({ gateFile, gateSource = null, appendLedger = null, maxGateAgeMs = 30000,
  lane, ownerSession, plannedMinutes, targetHost, paths, domains, stopTtfbMs, clock = Date.now, trace = sourceAddress }) {
  const matches = domainMatcher(domains);
  const loadGate = gateSource ?? (() => readGate(gateFile));
  let gate = loadGate();
  // A whole number above 0: not a string, not Infinity.
  const budgetOk = value => Number.isSafeInteger(value) && value > 0;
  if (!budgetOk(gate.budget_rpm)) throw new Error('The gate gives no budget_rpm (a whole number above 0)');
  if (!appendLedger && !gate.ledger) throw new Error('The gate file names no ledger');
  const writeLedger = appendLedger ?? (async record => appendFileSync(gate.ledger, `${JSON.stringify(record)}\n`));
  const budget = requestBudget(gate.budget_rpm, 60000, clock);
  const runId = `${lane}-${new Date(clock()).toISOString().replace(/[-:]/g, '').slice(0, 15)}Z-${process.pid}`;
  const uaMarker = `moso-velocity-lab/${lane}`;
  let address = null;
  let stopReason = null;
  let stopKind = null;
  let startedAt = null;
  let plannedEnd = null;
  let ledgerOpen = false;
  const endRecord = result => ({ kind: 'end', run_id: runId, end: new Date(clock()).toISOString(),
    requests: budget.total, max_rpm: budget.max, result });
  const guard = {
    runId, uaMarker, matches, budget, onStop: null,
    get stopReason() { return stopReason; },
    get stopKind() { return stopKind; },
    stop(kind, reason) {
      if (stopReason) return stopReason;
      // The reason can carry response text (a header value, a URL path): it is
      // cut to a bounded length before it reaches the ledger and the results.
      const text = String(reason);
      stopReason = text.length > STOP_REASON_MAX ? `${text.slice(0, STOP_REASON_MAX - 1)}…` : text;
      stopKind = kind;
      try { guard.onStop?.(reason); } catch { /* the caller's abandon hook must not hide the stop */ }
      return stopReason;
    },
    /** Reason to stop now (gate, night, planned end), or null. Reads the gate file again. */
    check() {
      if (stopReason) return stopReason;
      try { gate = loadGate(); } catch (error) { return guard.stop('gate', `gate unreadable: ${error.message}`); }
      if (gate.received_at != null && clock() - gate.received_at > maxGateAgeMs) {
        return guard.stop('gate', `gate copy older than ${Math.round(maxGateAgeMs / 1000)} s`);
      }
      if (!gate.open) return guard.stop('gate', `gate closed${gate.reason ? ` (${gate.reason})` : ''}`);
      if (!budgetOk(gate.budget_rpm)) return guard.stop('gate', 'gate budget_rpm is not a whole number above 0');
      budget.cap = Math.min(budget.cap, gate.budget_rpm);
      if (insideWindow(gate.night_closed_helsinki ?? '22:00-10:00', new Date(clock()))) {
        return guard.stop('night', `night window ${gate.night_closed_helsinki ?? '22:00-10:00'} Helsinki time`);
      }
      if (plannedEnd != null && clock() >= plannedEnd) return guard.stop('planned-end', 'planned end reached');
      return null;
    },
    async start() {
      if (guard.check()) throw new Error(`Not starting a live-site run: ${stopReason}`);
      address = await trace();
      startedAt = new Date(clock());
      plannedEnd = startedAt.getTime() + plannedMinutes * 60000;
      await writeLedger({ kind: 'start', run_id: runId, lane, owner_session: ownerSession,
        source_ip: address, target_host: targetHost, targets: paths, start: startedAt.toISOString(),
        planned_end: new Date(plannedEnd).toISOString(), rate_cap_rpm: budget.cap, ua_marker: uaMarker,
        stop_conditions: [...STOP_CONDITIONS.slice(0, 2), `HTML TTFB over ${stopTtfbMs} ms`, ...STOP_CONDITIONS.slice(3)] });
      ledgerOpen = true;
    },
    async checkAddress() {
      if (stopReason) return stopReason;
      let now;
      try { now = await trace(); } catch (error) { return guard.stop('address', `source address unknown: ${error.message}`); }
      return now === address ? null : guard.stop('address', 'source address changed');
    },
    /** Wait until `reserve` more requests fit the budget, checking the stop conditions meanwhile. Returns a stop reason or null. */
    async waitForBudget(reserve) {
      for (;;) {
        if (guard.check()) return stopReason;
        const ms = budget.waitMs(Math.min(reserve, budget.cap));
        if (ms <= 0) return null;
        await sleep(Math.min(ms, 10000));
      }
    },
    onRequest(key, url) { if (matches(url)) budget.record(key); },
    onUncounted(key) { budget.forget(key); },
    onResponse(url, status, headers) {
      if (!matches(url)) return;
      const mitigated = header(headers, 'cf-mitigated');
      if (mitigated) guard.stop('response', `cf-mitigated: ${mitigated} on ${shortUrl(url)}`);
      else if (isStopStatus(status)) guard.stop('response', `HTTP ${status} on ${shortUrl(url)}`);
    },
    afterLoad(sample) {
      if (sample.ttfb != null && sample.ttfb > stopTtfbMs) guard.stop('ttfb', `HTML TTFB ${Math.round(sample.ttfb)} ms, over ${stopTtfbMs} ms`);
    },
    async end(result) {
      if (!ledgerOpen) return;
      ledgerOpen = false;
      await writeLedger(endRecord(result));
    },
    /**
     * The end record, written before this call returns, for exit paths that
     * cannot wait (a second signal, a hung stop, process exit). The default
     * ledger is appended synchronously; a caller's appendLedger is started.
     */
    endNow(result) {
      if (!ledgerOpen) return;
      ledgerOpen = false;
      const record = endRecord(result);
      if (appendLedger) { appendLedger(record).catch(() => {}); return; }
      appendFileSync(gate.ledger, `${JSON.stringify(record)}\n`);
    },
    /** What the public result file may hold: no address, no paths. */
    summary() {
      return { run_id: runId, lane, ua_marker: uaMarker, budget_rpm: budget.cap, requests_counted: budget.total,
        max_requests_in_a_minute: budget.max, started_at: startedAt?.toISOString() ?? null,
        planned_end: plannedEnd == null ? null : new Date(plannedEnd).toISOString(), stop_reason: stopReason, stop_kind: stopKind,
        cap_exceeded: budget.max > budget.cap };
    },
  };
  return guard;
}
