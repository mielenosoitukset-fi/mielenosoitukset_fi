// Safety rules for lab runs that load pages from production mielenosoitukset.fi,
// following the VELOCITY production testing protocol:
//
// - production requests only while the shared gate file says "open": true, and
//   never between 22:00 and 10:00 Helsinki time;
// - the public source address (as Cloudflare sees it) is read before each chunk
//   and re-checked at least once a minute; a change stops the run;
// - every request to any *.mielenosoitukset.fi host is counted over a rolling
//   60 s window and the run waits before a page load that could exceed this
//   lane's share of the fleet budget given in the gate file: the budget divided
//   by one plus the number of other lanes with an open test window in the
//   ledger (a start record without an end record, before its planned end);
// - any production response with cf-mitigated, 403, 429 or 5xx, a failed
//   production load, a document TTFB above 3 s or reaching the chunk's planned
//   end stops the run;
// - each chunk appends a start record before its first production request and
//   an end record after its last one to the shared test-window ledger.
//
// The gate file, the ledger and the owner session are private to the
// maintainer's machine and come only from the environment (MOSO_PROD_GATE,
// MOSO_PROD_WINDOWS, MOSO_OWNER_SESSION). Without them no production request is
// made. The source address goes only into the private ledger.
import { appendFileSync, existsSync, readFileSync } from 'node:fs';

export const ZONE = 'mielenosoitukset.fi';
export const LANE = 'velocity-competitors';
export const MARKER = `moso-velocity-lab/${LANE}`;
const TTFB_LIMIT_MS = 3000;
const ADDRESS_RECHECK_MS = 60000;
export const PLANNED_CHUNK_MS = 15 * 60000;
// A page load that starts just before the planned end can run on for its
// timeout, network idle and quiet period (about a minute), and the end checks
// follow. The night stop is a hard edge, so a chunk starts only if its planned
// end plus this margin is still before 22:00 in Helsinki.
export const RUN_OVER_MS = 2 * 60000;
export const STOP_CONDITIONS = [
  'any production response with cf-mitigated, HTTP 403, 429 or 5xx', 'a failed or timed-out production page load',
  'HTML TTFB above 3 s', 'gate closed', 'source IP changed', 'planned end reached', 'Helsinki time 22:00-10:00',
];

/** Helsinki 22:00-10:00 is closed to production runs. */
export function nightInHelsinki(date) {
  const hour = Number(new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Helsinki', hour: '2-digit', hourCycle: 'h23' }).format(date));
  return hour >= 22 || hour < 10;
}

/** retry: true means "try the same chunk again later" (gate closed); false means stop the run. */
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

/** Other lanes' test windows that are open now: a start record with no end record, before its planned end. */
export function otherOpenWindows(ledgerText, now = Date.now(), lane = LANE) {
  const records = ledgerText.split('\n').filter(Boolean).map(line => { try { return JSON.parse(line); } catch { return null; } }).filter(Boolean);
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

  const inLastMinute = () => {
    const now = Date.now();
    while (recent.length && recent[0] <= now - 60000) recent.shift();
    return recent.length;
  };

  const guard = {
    get requests() { return total; },
    get maxRpm() { return maxRpm; },
    get budget() { return budget; },
    get fleetBudget() { return fleetBudget; },
    get otherOpenWindows() { return openWindows; },

    /** Throws Paused(retry) unless the shared gate is open; reads the budget from it. */
    gate() {
      if (!gateFile || !windowsFile || !owner) throw new Paused('production gate, ledger or owner session not configured', true);
      const now = Date.now();
      if (plannedEnd && now >= plannedEnd) throw new Paused('planned end reached', false);
      if (nightInHelsinki(new Date(now)) || nightInHelsinki(new Date((plannedEnd ?? now + PLANNED_CHUNK_MS) + RUN_OVER_MS))) throw new Paused('night hours in Helsinki (22:00-10:00)', true);
      if (!existsSync(gateFile)) throw new Paused('gate file missing', true);
      let state;
      try { state = JSON.parse(readFileSync(gateFile, 'utf8')); } catch { throw new Paused('gate file unreadable', true); }
      if (state.open !== true) throw new Paused(`gate closed${state.reason ? ` (${state.reason})` : ''}`, true);
      const value = Number(state.budget_rpm);
      if (!Number.isFinite(value) || value <= 0) throw new Paused('gate has no budget_rpm', true);
      let others = 0;
      try { others = existsSync(windowsFile) ? otherOpenWindows(readFileSync(windowsFile, 'utf8'), now) : 0; } catch { throw new Paused('ledger unreadable', true); }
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
      maxRpm = Math.max(maxRpm, inLastMinute());
    },

    /** Record a production response; any sign of trouble stops the run at the next check. */
    response(url, status, headers = {}) {
      if (!isZone(url) || tripped) return;
      const mitigated = headers['cf-mitigated'];
      if (mitigated) tripped = `cf-mitigated ${mitigated} on ${new URL(url).pathname}`;
      else if (status === 403 || status === 429 || status >= 500) tripped = `HTTP ${status} on ${new URL(url).pathname}`;
    },

    documentTtfb(url, ttfb) {
      if (isZone(url) && Number.isFinite(ttfb) && ttfb > TTFB_LIMIT_MS && !tripped) tripped = `document TTFB ${Math.round(ttfb)} ms on ${new URL(url).pathname}`;
    },

    /** Stop the run at the next check, e.g. after a production load that failed or timed out. */
    trip(reason) {
      if (!tripped) tripped = reason;
    },

    assertHealthy() {
      if (tripped) throw new Paused(tripped, false);
    },

    /** Before a production page load: gate open, healthy, and room in the budget for `reserve` requests. */
    async beforeLoad(reserve) {
      guard.gate();
      guard.assertHealthy();
      if (Date.now() - addressCheckedAt > ADDRESS_RECHECK_MS) await guard.checkAddress();
      const room = Math.min(reserve, budget);
      while (inLastMinute() + room > budget) {
        await sleep(1000);
        guard.gate();
      }
    },

    /** Start record in the ledger, before the chunk's first production request. */
    open(runId, targets) {
      const start = new Date();
      plannedEnd = start.getTime() + PLANNED_CHUNK_MS;
      window = { run_id: runId };
      appendFileSync(windowsFile, `${JSON.stringify({
        kind: 'start', run_id: runId, lane: LANE, owner_session: owner, source_ip: sourceAddress,
        target_host: ZONE, targets, start: start.toISOString(), planned_end: new Date(plannedEnd).toISOString(),
        rate_cap_rpm: budget, ua_marker: MARKER, stop_conditions: STOP_CONDITIONS,
      })}\n`);
    },

    /** End record in the ledger. */
    close(result) {
      if (!window) return;
      appendFileSync(windowsFile, `${JSON.stringify({ kind: 'end', run_id: window.run_id, end: new Date().toISOString(), requests: total, max_rpm: maxRpm, result })}\n`);
      window = null;
    },
  };
  return guard;
}
