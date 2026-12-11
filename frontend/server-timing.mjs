// Server-Timing for public documents (docs/performance/velocity/server-timing.md).
//
// Every page response says where its server time went: the lockdown gate read,
// the session read, each public API read the render waited for, the render
// after the last read, and the total. Names come from a fixed list and values
// are durations only, so the header never carries an identifier, a query or
// anything about the visitor. Browsers expose it to the page's own scripts
// (PerformanceNavigationTiming.serverTiming), which lets field data split TTFB.
import { AsyncLocalStorage } from 'node:async_hooks';
import { performance } from 'node:perf_hooks';

const API_METRICS = [
  [/^home(?:\/|$)/, 'api-home'],
  [/^demonstrations\/?$/, 'api-list'],
  [/^demonstrations\/[^/]+\/?$/, 'api-detail'],
  [/^series\//, 'api-series'],
  [/^calendar(?:\/|$)/, 'api-calendar'],
  [/^cities(?:\/|$)/, 'api-cities'],
  [/^organizations?(?:\/|$)/, 'api-organization'],
  [/^public-status\/?$/, 'gate'],
];
const ORDER = ['gate', 'session', 'api-home', 'api-list', 'api-detail', 'api-series', 'api-calendar',
  'api-cities', 'api-organization', 'api-other', 'fetch-other', 'render', 'app', 'total'];
const KNOWN = new Set(ORDER);
const DESCRIPTIONS = new Set(['shared', 'private']);

/** Fixed metric name for a server-side read; never the URL itself. */
export function metricForUrl(resource, apiReadBase) {
  let href;
  try { href = typeof resource === 'string' ? resource : (resource?.url ?? String(resource)); }
  catch { return 'fetch-other'; }
  const base = `${String(apiReadBase).replace(/\/+$/, '')}/`;
  if (!href.startsWith(base)) return 'fetch-other';
  const path = href.slice(base.length).split(/[?#]/, 1)[0];
  for (const [pattern, name] of API_METRICS) if (pattern.test(path)) return name;
  return 'api-other';
}

/** One request's timings. Durations of a name add up; `count` says how many reads. */
export function createTiming(now = () => performance.now()) {
  const started = now();
  const metrics = new Map();
  let lastIoEnd = started;
  return {
    started,
    now,
    add(name, milliseconds, description) {
      if (!KNOWN.has(name) || !Number.isFinite(milliseconds) || milliseconds < 0) return;
      const entry = metrics.get(name) ?? { duration: 0, count: 0, description: undefined };
      entry.duration += milliseconds;
      entry.count += 1;
      if (DESCRIPTIONS.has(description)) entry.description = description;
      metrics.set(name, entry);
      if (name !== 'render' && name !== 'app' && name !== 'total') lastIoEnd = Math.max(lastIoEnd, now());
    },
    /** Marks the end of the render: time after the last read the render waited for. */
    finishRender(renderStarted) {
      const end = now();
      this.add('app', end - renderStarted);
      this.add('render', end - Math.max(renderStarted, lastIoEnd));
    },
    header() {
      const parts = [];
      const total = now() - started;
      for (const name of ORDER) {
        const entry = name === 'total' ? { duration: total, count: 1 } : metrics.get(name);
        if (!entry) continue;
        let part = `${name};dur=${entry.duration.toFixed(1)}`;
        if (entry.description) part += `;desc=${entry.description}`;
        else if (entry.count > 1) part += `;desc="${entry.count} reads"`;
        parts.push(part);
      }
      return parts.join(', ');
    },
  };
}

/**
 * Wraps fetch so reads made while serving a request are timed for that request.
 * The duration runs until the response headers arrive; body reads are small.
 */
export function timedFetch(baseFetch, store, apiReadBase) {
  return function fetchWithTiming(resource, options) {
    const timing = store.getStore();
    if (!timing) return baseFetch(resource, options);
    const started = timing.now();
    const name = metricForUrl(resource, apiReadBase);
    const settle = () => timing.add(name, timing.now() - started);
    return baseFetch(resource, options).then(
      (response) => { settle(); return response; },
      (error) => { settle(); throw error; },
    );
  };
}

export function timingStore() {
  return new AsyncLocalStorage();
}
