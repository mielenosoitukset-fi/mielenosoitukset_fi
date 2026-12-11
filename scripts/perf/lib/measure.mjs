// One page load, measured the same way for every runner: bench.mjs and other
// lanes' journey runners import these instead of copying them. Conditions
// (profiles, observation window, blocked URLs) come from bench.config.json.
import os from 'node:os';
import { beaconStubScript, collectorScript, readPage, urlGlobMatcher } from './collector.mjs';
import { invalidReason } from './validity.mjs';
import { sitePatterns } from './mirror.mjs';

export { CHALLENGE_TITLE, invalidReason } from './validity.mjs';

const kib = bytes => Math.round(bytes / 1024 * 10) / 10;

/** 'first' when the URL's host is one of the domains or a subdomain of one, else 'third'. */
export function party(url, domains) {
  // A fully qualified name (cdn2.mielenosoitukset.fi.) is the same host.
  const host = new URL(url).hostname.replace(/\.$/, '').toLowerCase();
  return domains.some(domain => host === domain || host.endsWith(`.${domain}`)) ? 'first' : 'third';
}

/**
 * Network accounting from the DevTools protocol: real encoded bytes,
 * cross-origin included. An optional observer sees every request start
 * (onRequest), every request that turns out not to reach the network
 * (onUncounted: served from cache or blocked in the browser) and every
 * response (onResponse); live-guard.mjs uses it to count a request budget.
 */
export function networkTracker(cdp, observer = null) {
  let requests = new Map();
  const pendingFlags = new Map();
  const keyOf = (requestId, request) => `${requestId}#${request.redirects}`;
  const uncount = (requestId, request) => observer?.onUncounted(keyOf(requestId, request));
  cdp.on('Network.requestWillBeSent', event => {
    if (event.request.url.startsWith('data:')) return;
    const previous = requests.get(event.requestId);
    if (event.redirectResponse) {
      observer?.onResponse(previous?.url ?? event.request.url, event.redirectResponse.status, event.redirectResponse.headers);
    }
    const request = { url: event.request.url, type: event.type ?? 'Other', bytes: 0, done: false,
      failed: false, cached: false, redirects: (previous?.redirects ?? 0) + (event.redirectResponse ? 1 : 0) };
    for (const flag of pendingFlags.get(event.requestId) ?? []) request[flag] = true;
    pendingFlags.delete(event.requestId);
    if (request.siteBlocked) request.blocked = 'site';
    requests.set(event.requestId, request);
    observer?.onRequest(keyOf(event.requestId, request), request.url);
  });
  cdp.on('Network.requestServedFromCache', event => {
    const request = requests.get(event.requestId);
    if (request && !request.cached) { request.cached = true; uncount(event.requestId, request); }
  });
  cdp.on('Network.responseReceived', event => {
    const request = requests.get(event.requestId);
    if (!request) return;
    if (!request.cached && (event.response.fromDiskCache || event.response.fromPrefetchCache || event.response.fromServiceWorker)) {
      request.cached = true;
      uncount(event.requestId, request);
    }
    if (!request.cached) observer?.onResponse(request.url, event.response.status, event.response.headers);
  });
  cdp.on('Network.loadingFinished', event => {
    const request = requests.get(event.requestId);
    if (request) { request.bytes = event.encodedDataLength; request.done = true; }
  });
  cdp.on('Network.loadingFailed', event => {
    const request = requests.get(event.requestId);
    if (!request) return;
    request.failed = true;
    request.error = event.errorText ?? null;
    request.blocked = event.blockedReason ?? request.blocked ?? null;
    if (event.blockedReason) uncount(event.requestId, request);
  });
  return {
    reset() { requests = new Map(); },
    snapshot() { return [...requests.values()]; },
    /** Mark a request by its Network id, before or after it is seen. */
    flag(requestId, flag) {
      const request = requests.get(requestId);
      if (request) { request[flag] = true; if (flag === 'siteBlocked') request.blocked = 'site'; return; }
      pendingFlags.set(requestId, [...(pendingFlags.get(requestId) ?? []), flag]);
    },
  };
}

/** Sample fields from what readPage() returned and the tracked requests. */
export function metrics(page, network, firstPartyDomains, analytics = () => false) {
  const perf = page.perf ?? {};
  const fcp = perf.fcp?.value ?? null;
  const lcp = perf.lcp?.value ?? null;
  const blocking = (perf.longTasks ?? []).map(task => {
    if (fcp == null) return 0;
    const end = task.start + task.duration;
    if (end <= fcp) return 0;
    return Math.max(0, end - Math.max(task.start, fcp) - 50);
  });
  const sent = network.filter(request => !request.blocked);
  const byType = { document: 0, script: 0, stylesheet: 0, font: 0, image: 0, fetch: 0, other: 0 };
  for (const request of sent) {
    const type = request.type.toLowerCase();
    const key = type === 'xhr' ? 'fetch' : type in byType ? type : 'other';
    byType[key] += request.bytes;
  }
  const total = Object.values(byType).reduce((sum, value) => sum + value, 0);
  const own = sent.filter(request => party(request.url, firstPartyDomains) === 'first');
  const thirdBeforeLcp = lcp == null ? null
    : page.resources.filter(resource => resource.start < lcp && party(resource.url, firstPartyDomains) === 'third').map(resource => resource.url);
  const renderBlocking = page.resources.filter(resource => resource.renderBlocking === 'blocking').map(resource => resource.url);
  const shifts = [...(perf.shifts ?? [])].sort((a, b) => b.value - a.value).slice(0, 3);
  return {
    ttfb: perf.ttfb?.value ?? null, ttfb_waiting: perf.ttfb?.waitingDuration ?? null,
    redirect_count: page.navigation?.redirectCount ?? null, redirect_ms: page.navigation?.redirectMs ?? null,
    fcp, lcp,
    lcp_ttfb: perf.lcp?.timeToFirstByte ?? null, lcp_resource_load_delay: perf.lcp?.resourceLoadDelay ?? null,
    lcp_resource_load_duration: perf.lcp?.resourceLoadDuration ?? null, lcp_element_render_delay: perf.lcp?.elementRenderDelay ?? null,
    lcp_element: perf.lcp?.element ?? null, lcp_url: perf.lcp?.url ?? null,
    cls: perf.cls?.value ?? 0, cls_largest_target: perf.cls?.largestShiftTarget ?? null, cls_top_shifts: shifts,
    tbt: Math.round(blocking.reduce((sum, value) => sum + value, 0)),
    long_task_count: (perf.longTasks ?? []).length,
    long_task_total_ms: Math.round((perf.longTasks ?? []).reduce((sum, task) => sum + task.duration, 0)),
    long_task_max_ms: Math.round(Math.max(0, ...(perf.longTasks ?? []).map(task => task.duration))),
    transfer_kib: kib(total),
    ...Object.fromEntries(Object.entries(byType).map(([key, value]) => [`transfer_${key}_kib`, kib(value)])),
    request_count: sent.length,
    cached_requests: sent.filter(request => request.cached).length,
    blocked_requests: network.length - sent.length,
    // Analytics: answered in the page (stubbed), blocked by the browser
    // (DevTools blocked URLs), and any that went out anyway.
    analytics_stubbed: page.beacons_stubbed ?? null,
    analytics_blocked: network.filter(request => request.blocked && !request.siteBlocked && analytics(request.url)).length,
    analytics_sent: sent.filter(request => analytics(request.url)).length,
    site_requests: own.filter(request => !request.cached).length,
    ...(network.some(request => request.siteBlocked)
      ? { site_blocked: network.filter(request => request.siteBlocked).map(request => request.url.split('?')[0]),
        // How each was stopped: net::ERR_BLOCKED_BY_CLIENT (Chromium may add
        // .Inspector) is the Fetch net, net::ERR_NAME_NOT_RESOLVED the resolver rules.
        site_block_errors: [...new Set(network.filter(request => request.siteBlocked).map(request => request.error ?? 'none'))] } : {}),
    third_party_requests_before_lcp: thirdBeforeLcp?.length ?? null, third_party_before_lcp: thirdBeforeLcp,
    render_blocking_count: renderBlocking.length, render_blocking: renderBlocking,
  };
}

/**
 * Ordinary-visit pacing: at most one navigation start per minIntervalMs over
 * everything, and optionally a longer gap per origin (a robots.txt crawl delay).
 */
export function createPacer(minIntervalMs) {
  let last = 0;
  const byOrigin = new Map();
  return async function pace(origin = null, minOriginMs = 0) {
    const now = Date.now();
    let wait = last + minIntervalMs - now;
    if (origin) wait = Math.max(wait, (byOrigin.get(origin) ?? 0) + minOriginMs - now);
    if (wait > 0) await new Promise(done => setTimeout(done, wait));
    last = Date.now();
    if (origin) byOrigin.set(origin, last);
  };
}

/**
 * A fresh context with the profile's viewport, user agent and throttling, the
 * web-vitals collector injected before page scripts, and blockedUrls blocked
 * (Network.setBlockedURLs keeps the HTTP cache on). Close `context` after use.
 * - uaMarker is appended to the profile's user agent (moso-velocity-lab/<lane>).
 * - observer gets the network events (see networkTracker).
 * - siteBlock (the site's domains) fails every request to the live site's
 *   hosts in this context and records it in the sample as site_blocked. It
 *   uses the DevTools Fetch domain, which, unlike Playwright routing, leaves
 *   the HTTP cache on. A Fetch pattern's * also spans "/", so a paused request
 *   whose host is not the site's (the domain only in its path or query)
 *   goes on unchanged. Fixture runs use it as a safety net behind the
 *   stack's mirror.
 */
export async function newMeasuredContext(browser, profile, { blockedUrls = [], collector = collectorScript(),
  uaMarker = null, observer = null, siteBlock = null } = {}) {
  const context = await browser.newContext({
    viewport: profile.viewport, deviceScaleFactor: profile.device_scale_factor, isMobile: profile.is_mobile,
    hasTouch: profile.has_touch, userAgent: uaMarker ? `${profile.user_agent} ${uaMarker}` : profile.user_agent,
    locale: 'fi-FI', timezoneId: 'Europe/Helsinki',
  });
  try {
    // The analytics stub runs before any page script, so the page never holds the real sendBeacon.
    await context.addInitScript(beaconStubScript(blockedUrls));
    await context.addInitScript(collector);
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    const tracker = networkTracker(cdp, observer);
    if (siteBlock?.length) {
      cdp.on('Fetch.requestPaused', event => {
        if (party(event.request.url, siteBlock) !== 'first') {
          cdp.send('Fetch.continueRequest', { requestId: event.requestId }).catch(() => {});
          return;
        }
        if (event.networkId) tracker.flag(event.networkId, 'siteBlocked');
        cdp.send('Fetch.failRequest', { requestId: event.requestId, errorReason: 'BlockedByClient' }).catch(() => {});
      });
      await cdp.send('Fetch.enable', { patterns: sitePatterns(siteBlock).map(urlPattern => ({ urlPattern, requestStage: 'Request' })) });
    }
    await cdp.send('Network.enable');
    await cdp.send('Network.setBlockedURLs', { urls: blockedUrls });
    await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: profile.latency_ms,
      downloadThroughput: profile.download_bits_per_s / 8, uploadThroughput: profile.upload_bits_per_s / 8 });
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: profile.cpu_slowdown });
    // The throttle as sent; both DevTools calls returned without error, so it
    // is in force. The page reads the network part back (throttle_readback).
    const throttle = { latency_ms: profile.latency_ms, download_bits_per_s: profile.download_bits_per_s,
      upload_bits_per_s: profile.upload_bits_per_s, cpu_slowdown: profile.cpu_slowdown };
    return { context, page, cdp, tracker, throttle };
  } catch (error) {
    await context.close().catch(() => {});
    throw error;
  }
}

/**
 * Load url and observe it: load event, network idle (bounded), then a quiet
 * window. Returns sample fields; `invalid` is set when the load measured
 * something other than the requested page (see validity.mjs), and such a
 * sample must not enter any statistic.
 */
export async function measure(page, tracker, url, { observation, pace = null, firstPartyDomains, blockedUrls = [] }) {
  tracker.reset();
  if (pace) await pace();
  // The host's 1-minute load as the navigation starts, after any pacing wait.
  const hostLoad1 = Math.round(os.loadavg()[0] * 100) / 100;
  const response = await page.goto(url, { waitUntil: 'load', timeout: observation.max_ms });
  await page.waitForLoadState('networkidle', { timeout: observation.network_idle_timeout_ms }).catch(() => {});
  await page.waitForTimeout(observation.after_load_quiet_ms);
  const data = await page.evaluate(readPage);
  const title = await page.title().catch(() => null);
  const status = response?.status() ?? null;
  const mitigated = response?.headers()['cf-mitigated'] ?? null;
  const fields = metrics(data, tracker.snapshot(), firstPartyDomains, urlGlobMatcher(blockedUrls));
  // A load whose analytics left the browser entered the site's statistics.
  const invalid = invalidReason({ status, mitigated, title, finalUrl: data.url, expectedHost: new URL(url).host })
    ?? (fields.analytics_sent ? `${fields.analytics_sent} analytics request(s) left the browser` : null);
  return { status, final_url: data.url, title, ...(mitigated ? { cf_mitigated: mitigated } : {}), ...(invalid ? { invalid } : {}),
    host_load1: hostLoad1, throttle_readback: data.connection ?? null, ...fields };
}
