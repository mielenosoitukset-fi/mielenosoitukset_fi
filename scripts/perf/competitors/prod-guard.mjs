// Safety rules for lab runs that load pages from production mielenosoitukset.fi,
// following the VELOCITY production testing protocol:
//
// - production requests only while the shared gate file says "open": true;
// - the machine's public address must be the one production testing is allowed
//   from (checked before each chunk);
// - every request to the production zone is counted over a rolling 60 s window
//   and the run waits before a page load that could exceed the fleet budget;
// - any production response with cf-mitigated, 403, 429 or 5xx, or a document
//   TTFB above 3 s, stops the run;
// - each run appends a start and an end record to the shared test-window log.
//
// The gate file, the window log and the expected address are private to the
// maintainer's machine and come only from the environment (MOSO_PROD_GATE,
// MOSO_PROD_WINDOWS, MOSO_PROD_HOME_IP). Without them no production request is
// made. The address is compared, never written anywhere.
import { appendFileSync, existsSync, readFileSync } from 'node:fs';

export const ZONE = 'mielenosoitukset.fi';
export const LANE = 'velocity-competitors';
export const MARKER = `moso-velocity-lab/${LANE}`;
const TTFB_LIMIT_MS = 3000;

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

export function createGuard() {
  const gateFile = process.env.MOSO_PROD_GATE;
  const windowsFile = process.env.MOSO_PROD_WINDOWS;
  const expectedAddress = process.env.MOSO_PROD_HOME_IP;
  const recent = [];
  let total = 0;
  let maxRpm = 0;
  let budget = null;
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

    /** Throws Paused(retry) unless the shared gate is open; reads the budget from it. */
    gate() {
      if (!gateFile || !windowsFile || !expectedAddress) throw new Paused('production gate, window log or expected address not configured', true);
      if (!existsSync(gateFile)) throw new Paused('gate file missing', true);
      let state;
      try { state = JSON.parse(readFileSync(gateFile, 'utf8')); } catch { throw new Paused('gate file unreadable', true); }
      if (state.open !== true) throw new Paused(`gate closed${state.reason ? ` (${state.reason})` : ''}`, true);
      const value = Number(state.budget_rpm);
      if (!Number.isFinite(value) || value <= 0) throw new Paused('gate has no budget_rpm', true);
      budget = value;
    },

    /** Throws Paused(stop) when the public address is not the allowed one. */
    async checkAddress() {
      let text;
      try { text = await (await fetch('https://1.1.1.1/cdn-cgi/trace')).text(); } catch { throw new Paused('address check failed', true); }
      const address = (text.match(/^ip=(.+)$/m) ?? [])[1]?.trim();
      if (address !== expectedAddress) throw new Paused('public address is not the allowed home address', false);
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
      while (inLastMinute() + reserve > budget) {
        await sleep(1000);
        guard.gate();
      }
    },

    open(targets) {
      window = { start: new Date().toISOString(), lane: LANE, targets };
      appendFileSync(windowsFile, `${JSON.stringify({ ...window, end: null, requests: 0, max_rpm: 0, budget_rpm: budget, ua_marker: MARKER, result: 'running' })}\n`);
    },

    /** A stop before any request was made: one closed record with no traffic. */
    record(targets, result) {
      if (!windowsFile) return;
      const now = new Date().toISOString();
      appendFileSync(windowsFile, `${JSON.stringify({ start: now, lane: LANE, targets, end: now, requests: 0, max_rpm: 0, budget_rpm: budget, ua_marker: MARKER, result })}\n`);
    },

    close(result) {
      if (!window) return;
      appendFileSync(windowsFile, `${JSON.stringify({ ...window, end: new Date().toISOString(), requests: total, max_rpm: maxRpm, budget_rpm: budget, ua_marker: MARKER, result })}\n`);
      window = null;
    },
  };
  return guard;
}
