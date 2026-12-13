// Safety layer for lab runs that load pages from production mielenosoitukset.fi.
//
// What may be requested, when, and how much comes from the production-testing
// protocol's limits, which are private. This file only enforces them and fails
// closed: without the protocol's inputs, named below, no production request is
// made. Each chunk appends a start and an end record to the protocol's
// test-window record, so the site's operators can match the traffic to a test.
//
// Inputs, all from the environment: the gate file (MOSO_PROD_GATE), the
// test-window record (MOSO_PROD_WINDOWS), the owner session (MOSO_OWNER_SESSION)
// and the limits file (MOSO_PROD_LIMITS).
import { appendFileSync, existsSync, readFileSync } from 'node:fs';

export const ZONE = 'mielenosoitukset.fi';
export const LANE = 'velocity-competitors';
export const MARKER = `moso-velocity-lab/${LANE}`;

/** The protocol's limits (private file); null when absent or unreadable, which keeps production closed. */
function readLimits() {
  try { return JSON.parse(readFileSync(process.env.MOSO_PROD_LIMITS, 'utf8')); } catch { return null; }
}
const limits = readLimits();
export const PLANNED_CHUNK_MS = limits?.planned_chunk_ms ?? 0;
export const RUN_OVER_MS = limits?.run_over_ms ?? 0;

/** Whether the protocol closes production to lab runs at this time (always true without limits). */
export function outsideAllowedHours(date) {
  if (!limits) return true;
  const hour = Number(new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Helsinki', hour: '2-digit', hourCycle: 'h23' }).format(date));
  return hour >= limits.closed_from_hour || hour < limits.closed_to_hour;
}

/** retry: true means "try the same chunk again later"; false means stop the run. */
export class Paused extends Error {
  constructor(reason, retry) {
    super(`paused: ${reason}`);
    this.reason = reason;
    this.retry = retry;
  }
}

/** The profile's user agent with the harness token replaced by the protocol marker. */
export function markUserAgent(userAgent) {
  return /moso-velocity-\w+\/\S+/.test(userAgent) ? userAgent.replace(/moso-velocity-\w+\/\S+/, MARKER) : `${userAgent} ${MARKER}`;
}

export function isZone(url) {
  try {
    const host = new URL(url).hostname;
    return host === ZONE || host.endsWith(`.${ZONE}`);
  } catch { return false; }
}

const sleep = ms => new Promise(done => setTimeout(done, ms));

/** Test windows of other runs that are open now: a start record with no end record, before its planned end. */
export function otherOpenWindows(recordText, now = Date.now(), lane = LANE) {
  const records = recordText.split('\n').filter(Boolean).map(line => { try { return JSON.parse(line); } catch { return null; } }).filter(Boolean);
  const ended = new Set(records.filter(r => r.kind === 'end' && r.run_id).map(r => r.run_id));
  return records.filter(r => r.kind === 'start' && r.run_id && r.lane !== lane && !ended.has(r.run_id)
    && Number.isFinite(Date.parse(r.planned_end)) && Date.parse(r.planned_end) > now).length;
}

export function createGuard() {
  const gateFile = process.env.MOSO_PROD_GATE;
  const windowsFile = process.env.MOSO_PROD_WINDOWS;
  const owner = process.env.MOSO_OWNER_SESSION;
  let sourceAddress = null;
  let addressCheckedAt = 0;
  let plannedEnd = null;
  const recent = [];
  let total = 0;
  let maxRpm = 0;
  let budget = null;
  let fleetBudget = null;
  let openWindows = 0;
  let tripped = null;
  let window = null;

  const inWindow = () => {
    const now = Date.now();
    while (recent.length && recent[0] <= now - (limits?.window_ms ?? 0)) recent.shift();
    return recent.length;
  };

  const guard = {
    get requests() { return total; },
    get maxRpm() { return maxRpm; },
    get budget() { return budget; },
    get fleetBudget() { return fleetBudget; },
    get otherOpenWindows() { return openWindows; },

    /** Throws Paused(retry) unless the gate is open; reads the budget from it. */
    gate() {
      if (!gateFile || !windowsFile || !owner || !limits) throw new Paused('production-testing protocol inputs not configured', true);
      const now = Date.now();
      if (plannedEnd && now >= plannedEnd) throw new Paused('planned end reached', false);
      if (outsideAllowedHours(new Date(now)) || outsideAllowedHours(new Date((plannedEnd ?? now + PLANNED_CHUNK_MS) + RUN_OVER_MS))) throw new Paused('closed hours (protocol)', true);
      if (!existsSync(gateFile)) throw new Paused('gate file missing', true);
      let state;
      try { state = JSON.parse(readFileSync(gateFile, 'utf8')); } catch { throw new Paused('gate file unreadable', true); }
      if (state.open !== true) throw new Paused(`gate closed${state.reason ? ` (${state.reason})` : ''}`, true);
      const value = Number(state.budget_rpm);
      if (!Number.isFinite(value) || value <= 0) throw new Paused('gate has no budget_rpm', true);
      let others = 0;
      try { others = existsSync(windowsFile) ? otherOpenWindows(readFileSync(windowsFile, 'utf8'), now) : 0; } catch { throw new Paused('test-window record unreadable', true); }
      budget = Math.floor(value / (1 + others));
      fleetBudget = value;
      openWindows = others;
    },

    /** Reads the source address on the first call; afterwards a different address stops the run. */
    async checkAddress() {
      let text;
      try { text = await (await fetch('https://1.1.1.1/cdn-cgi/trace')).text(); } catch {
        if (!sourceAddress) throw new Paused('source address check failed', true);
        throw new Paused('source address re-check failed', false);
      }
      const address = (text.match(/^ip=(.+)$/m) ?? [])[1]?.trim();
      if (!address) throw new Paused('source address not in trace', !sourceAddress);
      if (sourceAddress && address !== sourceAddress) throw new Paused('source IP changed', false);
      sourceAddress = address;
      addressCheckedAt = Date.now();
    },

    /** Count one request if it goes to the production zone. */
    count(url) {
      if (!isZone(url)) return;
      recent.push(Date.now());
      total++;
      maxRpm = Math.max(maxRpm, inWindow());
    },

    /** Record a production response; any sign of trouble stops the run at the next check. */
    response(url, status, headers = {}) {
      if (!isZone(url) || tripped) return;
      const mitigated = headers['cf-mitigated'];
      const stop = limits?.stop_status ?? { exact: [], from: 0 };
      if (mitigated) tripped = `mitigation ${mitigated} on ${new URL(url).pathname}`;
      else if (stop.exact.includes(status) || status >= stop.from) tripped = `HTTP ${status} on ${new URL(url).pathname}`;
    },

    documentTtfb(url, ttfb) {
      if (isZone(url) && Number.isFinite(ttfb) && ttfb > (limits?.ttfb_stop_ms ?? 0) && !tripped) tripped = `document TTFB ${Math.round(ttfb)} ms on ${new URL(url).pathname}`;
    },

    /** Stop the run at the next check, e.g. after a production load that failed or timed out. */
    trip(reason) {
      if (!tripped) tripped = reason;
    },

    assertHealthy() {
      if (tripped) throw new Paused(tripped, false);
    },

    /** Before a production page load: gate open, healthy, and room for `reserve` requests. */
    async beforeLoad(reserve) {
      guard.gate();
      guard.assertHealthy();
      if (Date.now() - addressCheckedAt > (limits?.address_recheck_ms ?? 0)) await guard.checkAddress();
      const room = Math.min(reserve, budget);
      while (inWindow() + room > budget) {
        await sleep(1000);
        guard.gate();
      }
    },

    /** Start record in the test-window record, before the chunk's first production request. */
    open(runId, targets) {
      const start = new Date();
      plannedEnd = start.getTime() + PLANNED_CHUNK_MS;
      window = { run_id: runId };
      appendFileSync(windowsFile, `${JSON.stringify({
        kind: 'start', run_id: runId, lane: LANE, owner_session: owner, source_ip: sourceAddress,
        target_host: ZONE, targets, start: start.toISOString(), planned_end: new Date(plannedEnd).toISOString(),
        rate_cap_rpm: budget, ua_marker: MARKER, stop_conditions: limits?.stop_conditions ?? [],
      })}\n`);
    },

    /** End record in the test-window record. */
    close(result) {
      if (!window) return;
      appendFileSync(windowsFile, `${JSON.stringify({ kind: 'end', run_id: window.run_id, end: new Date().toISOString(), requests: total, max_rpm: maxRpm, result })}\n`);
      window = null;
    },
  };
  return guard;
}
