// Fallback copy of the mission harness collector (scripts/perf/lib/collector.mjs),
// used only while that harness is not on this branch. journeys.mjs prefers the
// harness module when it exists and records which one ran in each result file.
// Keep this file identical in behaviour to the harness collector; delete it once
// the harness has merged.
import { readFileSync } from 'node:fs';

const webVitalsDir = new URL('./node_modules/web-vitals/', import.meta.url);
export const webVitalsVersion = JSON.parse(readFileSync(new URL('package.json', webVitalsDir), 'utf8')).version;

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
    url: location.href,
  };
}
