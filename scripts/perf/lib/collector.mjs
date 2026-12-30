// Browser-side collection, injected before any page script runs. The web-vitals
// attribution build is the same library version the site's RUM uses (6.2.2),
// wrapped so it cannot clash with the page's own copy.
import { readFileSync } from 'node:fs';

const webVitalsDir = new URL('../node_modules/web-vitals/', import.meta.url);
export const webVitalsVersion = JSON.parse(readFileSync(new URL('package.json', webVitalsDir), 'utf8')).version;

/** A matcher for DevTools URL globs (bench.config.json blocked_urls): * is any text, the whole URL must match. */
export function urlGlobMatcher(globs) {
  const sources = globs.map(glob => `^${glob.split('*').map(part => part.replace(/[.+?^${}()|[\]\\/]/g, '\\$&')).join('.*')}$`);
  const patterns = sources.map(source => new RegExp(source));
  const match = url => patterns.some(pattern => pattern.test(url));
  match.sources = sources;
  return match;
}

/**
 * Init script that answers the page's own analytics calls without sending
 * them: navigator.sendBeacon, fetch (keepalive or not) and XMLHttpRequest to
 * a URL that matches the globs return as if sent, and
 * window.__mosoBeacons.stubbed counts them. Request blocking alone is not
 * enough: a beacon fired as the page goes away can leave after the DevTools
 * session that blocks it.
 */
export function beaconStubScript(globs) {
  return `(() => {
const patterns = ${JSON.stringify(urlGlobMatcher(globs).sources)}.map(source => new RegExp(source));
const blocked = url => { try { const href = new URL(url, location.href).href; return patterns.some(pattern => pattern.test(href)); } catch { return false; } };
const count = window.__mosoBeacons = { stubbed: 0 };
if (typeof navigator.sendBeacon === 'function') {
  const send = navigator.sendBeacon.bind(navigator);
  navigator.sendBeacon = function sendBeacon(url, data) {
    if (blocked(url)) { count.stubbed++; return true; }
    return send(url, data);
  };
}
const realFetch = window.fetch.bind(window);
window.fetch = function fetch(input, init) {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input && input.url;
  if (blocked(url)) { count.stubbed++; return Promise.resolve(new Response(null, { status: 204 })); }
  return realFetch(input, init);
};
if (typeof XMLHttpRequest === 'function') {
  // open() always runs for real (with the caller's own arguments, since an
  // explicit undefined third argument means synchronous), so headers can
  // still be set; send() to a blocked URL never runs, and the request ends
  // here with 204 and the usual events.
  const proto = XMLHttpRequest.prototype;
  const realOpen = proto.open;
  const realSend = proto.send;
  const requests = new WeakMap();
  const shadowed = ['readyState', 'status', 'statusText', 'response', 'responseText', 'responseURL'];
  proto.open = function open(method, url) {
    for (const name of shadowed) delete this[name];
    let href = null;
    try { href = new URL(String(url), location.href).href; } catch {}
    requests.set(this, { url: href, blocked: blocked(String(url)), async: arguments.length < 3 || Boolean(arguments[2]) });
    return realOpen.apply(this, arguments);
  };
  proto.send = function send(body) {
    const request = requests.get(this);
    if (!request || !request.blocked) return realSend.apply(this, arguments);
    count.stubbed++;
    const done = { readyState: 4, status: 204, statusText: 'No Content', response: '', responseText: '', responseURL: request.url ?? '' };
    for (const [name, value] of Object.entries(done)) Object.defineProperty(this, name, { value, configurable: true });
    const finish = () => {
      this.dispatchEvent(new Event('readystatechange'));
      for (const type of ['load', 'loadend']) this.dispatchEvent(new ProgressEvent(type));
    };
    if (request.async) setTimeout(finish, 0); else finish();
  };
}
})();`;
}

export function collectorScript() {
  const webVitals = readFileSync(new URL('dist/web-vitals.attribution.iife.js', webVitalsDir), 'utf8');
  return `(() => {
${webVitals}
const out = window.__mosoPerf = { lcp: null, cls: null, fcp: null, ttfb: null, longTasks: [], shifts: [] };
const options = { reportAllChanges: true };
const rect = r => r ? { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) } : null;
const describeNode = node => {
  if (!node || node.nodeType !== 1) return node ? node.nodeName : null;
  let text = node.nodeName.toLowerCase();
  if (node.id) text += '#' + node.id;
  if (node.classList && node.classList.length) text += '.' + Array.from(node.classList).slice(0, 3).join('.');
  return text;
};
webVitals.onLCP(metric => {
  const a = metric.attribution;
  out.lcp = { value: metric.value, element: a.target ?? null, url: a.url ?? null,
    timeToFirstByte: a.timeToFirstByte, resourceLoadDelay: a.resourceLoadDelay,
    resourceLoadDuration: a.resourceLoadDuration, elementRenderDelay: a.elementRenderDelay };
}, options);
webVitals.onCLS(metric => {
  const a = metric.attribution;
  out.cls = { value: metric.value, largestShiftTarget: a.largestShiftTarget ?? null,
    largestShiftTime: a.largestShiftTime ?? null, largestShiftValue: a.largestShiftValue ?? null, loadState: a.loadState ?? null };
}, options);
webVitals.onFCP(metric => { out.fcp = { value: metric.value }; }, options);
webVitals.onTTFB(metric => {
  const a = metric.attribution;
  out.ttfb = { value: metric.value, waitingDuration: a.waitingDuration, cacheDuration: a.cacheDuration,
    dnsDuration: a.dnsDuration, connectionDuration: a.connectionDuration, requestDuration: a.requestDuration };
}, options);
try {
  new PerformanceObserver(list => {
    for (const entry of list.getEntries()) out.longTasks.push({ start: entry.startTime, duration: entry.duration });
  }).observe({ type: 'longtask', buffered: true });
} catch (error) { out.longTaskError = String(error); }
try {
  new PerformanceObserver(list => {
    for (const entry of list.getEntries()) {
      if (entry.hadRecentInput) continue;
      out.shifts.push({ value: entry.value, start: entry.startTime, sources: (entry.sources || []).map(source => ({
        node: describeNode(source.node), previousRect: rect(source.previousRect), currentRect: rect(source.currentRect) })) });
    }
  }).observe({ type: 'layout-shift', buffered: true });
} catch (error) { out.shiftError = String(error); }
})();`;
}

/** Runs in the page after observation ends. */
export function readPage() {
  const navigation = performance.getEntriesByType('navigation')[0];
  const resources = performance.getEntriesByType('resource').map(entry => ({
    url: entry.name, initiator: entry.initiatorType, start: entry.startTime, end: entry.responseEnd,
    renderBlocking: entry.renderBlockingStatus ?? null,
    // Cross-origin entries without Timing-Allow-Origin report 0; that is unknown, not zero.
    transferSize: entry.transferSize === 0 && entry.responseStart === 0 ? null : entry.transferSize,
  }));
  return {
    perf: window.__mosoPerf ?? null,
    navigation: navigation ? {
      type: navigation.type, redirectCount: navigation.redirectCount,
      redirectMs: navigation.redirectEnd - navigation.redirectStart,
      responseStart: navigation.responseStart, domContentLoaded: navigation.domContentLoadedEventEnd,
      load: navigation.loadEventEnd, transferSize: navigation.transferSize,
      deliveryType: navigation.deliveryType ?? null,
    } : null,
    resources,
    // Chromium reports the DevTools network emulation here (rtt rounded to
    // 25 ms, downlink in Mbit/s), so it reads back the throttle in force.
    beacons_stubbed: window.__mosoBeacons ? window.__mosoBeacons.stubbed : null,
    connection: navigator.connection ? { rtt: navigator.connection.rtt, downlink: navigator.connection.downlink,
      effective_type: navigator.connection.effectiveType } : null,
    url: location.href,
  };
}
