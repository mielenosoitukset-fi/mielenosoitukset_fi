// The status is deliberately independent of event/config caches. An explicit
// lockdown answer applies at once and is sticky: a failed read never reopens a
// site that was locked. A failed or timed-out read (Go API restarting, database
// outage) keeps the last explicit "available" answer for 15 minutes
// (PUBLIC_GATE_STALE_SECONDS), then closes. A process that never had an answer
// stays open. The local emergency override closes the gate on every failed read
// (PUBLIC_LOCKDOWN_OVERRIDE=closed, or the file PUBLIC_LOCKDOWN_OVERRIDE_FILE,
// default /etc/mielenosoitukset/lockdown-override, exists). See docs/decisions.md.
// Once the gate has had an answer, a request that finds the next read in flight
// waits at most PUBLIC_GATE_WAIT_MS (default 50 ms) and then uses the last
// answer, so a slow status read does not hold every page behind it; with the
// override present it is closed instead, as when every request waited for the
// read. Until the gate has had an answer, every request waits for the read in
// flight however long it takes, as before. After that, a read still in flight
// after STUCK_READ_MS ignored its own timeout: it counts as a failed read, the
// rules above decide, and its late answer is dropped unless it is "locked",
// which always applies.
import { existsSync } from 'node:fs';

const staleSeconds = Number.parseInt(process.env.PUBLIC_GATE_STALE_SECONDS ?? '', 10);
export const AVAILABILITY_GRACE_MS = (staleSeconds > 0 ? staleSeconds : 900) * 1000;
const waitMs = Number.parseInt(process.env.PUBLIC_GATE_WAIT_MS ?? '', 10);
export const GATE_WAIT_MS = waitMs >= 0 ? waitMs : 50;
export const STUCK_READ_MS = 2500;

export function lockdownOverride(env = process.env, exists = existsSync) {
  if (env.PUBLIC_LOCKDOWN_OVERRIDE === 'closed') return true;
  return exists(env.PUBLIC_LOCKDOWN_OVERRIDE_FILE || '/etc/mielenosoitukset/lockdown-override');
}

export function availabilityReader(apiReadBase, fetcher = fetch, now = Date.now, override = lockdownOverride, log = console.error,
  waitBudgetMs = GATE_WAIT_MS, stuckReadMs = STUCK_READ_MS) {
  let expires = 0;
  let available = false;
  let lastOpenAt = 0;
  let answered = false;
  let everLocked = false;
  let failures = 0;
  let lastLogAt = 0;
  let pending;
  let pendingSince = 0;
  let generation = 0;
  const settle = (answer) => {
    if (answer === undefined) {
      failures += 1;
      if (now() - lastLogAt >= 30_000) {
        lastLogAt = now();
        log(`public gate: status read failed (${failures} since start, answered=${answered}, locked=${everLocked})`);
      }
      if (override() || everLocked) available = false;
      else if (!answered) available = true;
      else available = now() - lastOpenAt <= AVAILABILITY_GRACE_MS;
    } else {
      answered = true;
      everLocked = answer === false;
      lastOpenAt = answer ? now() : 0;
      available = answer;
    }
    expires = now() + 1000;
    return available;
  };
  const within = (promise, ms, late) => {
    let timer;
    const fallback = new Promise((resolve) => { timer = setTimeout(() => resolve(late()), ms); });
    return Promise.race([promise, fallback]).finally(() => clearTimeout(timer));
  };
  return async function read() {
    if (answered && pending && now() - pendingSince >= stuckReadMs) {
      generation += 1;
      pending = null;
      settle(undefined);
    }
    if (now() < expires) return available;
    if (!pending) {
      const mine = ++generation;
      pendingSince = now();
      pending = (async () => {
        let answer;
        try {
          const response = await fetcher(`${apiReadBase}/public-status`, {
            signal: AbortSignal.timeout(1200), headers: { Accept: 'application/json' },
          });
          const data = response.ok ? await response.json() : null;
          if (typeof data?.available === 'boolean') answer = data.available;
        } catch { /* No answer; decided below. */ }
        if (mine === generation) return settle(answer);
        // Abandoned as stuck: a late "locked" still applies, so a lockdown is
        // never dropped; a late "open" or failure is dropped.
        if (answer === false) settle(false);
        return available;
      })().finally(() => { if (mine === generation) pending = null; });
    }
    if (!answered) return pending;
    return within(pending, waitBudgetMs, () => (override() ? false : available));
  };
}
