/**
 * Built-in analytics: tiny beacons for browser-only signals.
 *
 * Basic pageviews are recorded server-side; this script only reports the few
 * interactions that cannot be seen from requests at all, and it is strictly
 * allowlisted server-side:
 *   - map_interaction: visitor touched the map on a page that embeds one
 *     (recorded once per page load, with the page path)
 *   - external_link: visitor clicked a link to another site (recorded with
 *     the target *hostname* only, so counters stay small and useful)
 *
 * Web Vitals are submitted as metric name, numeric value, the web-vitals
 * navigation type, the coarse effective connection type and, for TTFB, five
 * numeric sub-part durations computed from the page's navigation timing entry
 * (the entry itself is never sent). Each beacon
 * also carries a random per-visit nonce, kept only in this page's memory, and
 * a per-metric sequence number, so the server can replace a visit's earlier
 * CLS/INP value instead of counting it twice. The server derives a coarse
 * route family and device bucket, then updates a bounded daily histogram. No
 * metric id, URL, DOM target, selector, visitor id, cookie or browser storage
 * is sent. Admin and account areas are skipped entirely.
 *
 * Beacons from a browser that announces automation also carry a few short
 * signal codes (see the automation block below), so the server can keep
 * automated browsers out of the field data. Only the codes are sent.
 */
(function () {
  "use strict";
  if (typeof navigator === "undefined" || !navigator.sendBeacon) return;

  var path = window.location.pathname || "/";
  if (
    path.indexOf("/admin") === 0 ||
    path.indexOf("/users") === 0 ||
    path.indexOf("/board") === 0 ||
    path.indexOf("/developer") === 0
  ) return;
  var VITAL_NAMES = ["CLS", "INP", "LCP", "TTFB"];
  var NAVIGATION_TYPES = ["navigate", "reload", "back-forward", "back-forward-cache", "prerender", "restore"];
  var CONNECTION_TYPES = ["slow-2g", "2g", "3g", "4g"];

  // Connection quality when the page loaded (Chromium only); other browsers
  // and unexpected values are reported as unknown by the server.
  var connectionType = "";
  try {
    var connection = navigator.connection;
    if (connection && CONNECTION_TYPES.indexOf(connection.effectiveType) !== -1) {
      connectionType = connection.effectiveType;
    }
  } catch (err) {
    connectionType = "";
  }

  // Automation signals, decided once per page load so every beacon of a visit
  // agrees. Strong: "wd" navigator.webdriver is set, "hb" the browser's own
  // client hints name a HeadlessChrome brand. Weak, counted only: "nd" the
  // user agent claims Chrome 90+ but the browser has no client hints or no
  // brands in them, "pm" the user agent names a different platform than the
  // client hints.
  var automation = "";
  try {
    var codes = [];
    var userAgent = navigator.userAgent || "";
    var hints = navigator.userAgentData;
    if (navigator.webdriver === true) codes.push("wd");
    var brands = hints && hints.brands;
    if (brands && brands.some && brands.some(function (item) {
      return Boolean(item) && /headless/i.test(String(item.brand || ""));
    })) codes.push("hb");
    var chrome = /Chrome\/(\d+)/.exec(userAgent);
    var noBrands = !hints || !brands || !brands.length;
    if (chrome && Number(chrome[1]) >= 90 && noBrands && window.isSecureContext) codes.push("nd");
    if (hints && typeof hints.platform === "string" && hints.platform) {
      var claimed = /Windows NT/.test(userAgent) ? "Windows"
        : /Android/.test(userAgent) ? "Android"
        : /CrOS/.test(userAgent) ? "Chrome OS"
        : /Macintosh/.test(userAgent) ? "macOS"
        : /Linux/.test(userAgent) ? "Linux" : "";
      var reported = hints.platform === "Chromium OS" ? "Chrome OS" : hints.platform;
      if (claimed && claimed !== reported) codes.push("pm");
    }
    automation = codes.join(",");
  } catch (err) {
    automation = "";
  }

  function send(event, resourceId) {
    try {
      navigator.sendBeacon(
        "/api/analytics/event",
        new Blob([JSON.stringify({ event: event, resource_id: resourceId || "" })], {
          type: "application/json",
        })
      );
    } catch (err) {
      /* analytics must never break the page */
    }
  }

  function newNonce() {
    try {
      var bytes = new Uint8Array(16);
      window.crypto.getRandomValues(bytes);
      var hex = "";
      for (var i = 0; i < bytes.length; i++) hex += (bytes[i] < 16 ? "0" : "") + bytes[i].toString(16);
      return hex;
    } catch (err) {
      return "";
    }
  }

  // One page visit: a fresh nonce, the latest value of each metric, and what
  // was last queued. A restored bfcache page is a new visit.
  function newVisit() {
    return {
      nonce: newNonce(),
      pending: Object.create(null),
      sentValue: Object.create(null),
      seq: Object.create(null),
    };
  }
  var visit = newVisit();

  function nonNegative(value) {
    return typeof value === "number" && isFinite(value) && value > 0 ? value : 0;
  }

  // TTFB sub-parts with the formulas of the web-vitals 6.2.2 attribution build
  // (src/attribution/onTTFB.ts), so the standard build is enough: every time
  // is taken relative to activationStart (a prerendered page is measured from
  // activation) and clamped at zero, the waiting part ends at workerStart or
  // fetchStart, and the request part runs from connectEnd to the TTFB value.
  // Unlike the library, a negative part from inconsistent browser timings is
  // also clamped to zero. A bfcache restore has no navigation entry of its
  // own and sends no parts.
  function ttfbParts(metric) {
    if (metric.name !== "TTFB" || metric.navigationType === "back-forward-cache") return null;
    var navEntry = metric.entries && metric.entries[0];
    if (!navEntry || navEntry.entryType !== "navigation") return null;
    var activationStart = nonNegative(navEntry.activationStart);
    var since = function (time) {
      return nonNegative(nonNegative(time) - activationStart);
    };
    var waitEnd = since(navEntry.workerStart || navEntry.fetchStart || 0);
    var dnsStart = since(navEntry.domainLookupStart);
    var connectStart = since(navEntry.connectStart);
    var connectEnd = since(navEntry.connectEnd);
    var spans = {
      waiting: waitEnd,
      cache: dnsStart - waitEnd,
      dns: connectStart - dnsStart,
      connection: connectEnd - connectStart,
      request: metric.value - connectEnd,
    };
    var parts = {};
    Object.keys(spans).forEach(function (part) {
      parts[part] = Math.round(nonNegative(spans[part]) * 10) / 10;
    });
    return parts;
  }

  // LCP sub-parts with the formulas of the web-vitals 6.2.2 attribution build
  // (src/attribution/onLCP.ts): time to first byte, the delay until the LCP
  // resource's request starts, its load duration, and the render delay after
  // it arrived, each relative to activationStart. The LCP element's URL is
  // read only to find its resource timing entry and to name its host class;
  // it is never sent. A bfcache restore has no navigation entry of its own.
  var IMAGE_HOST = "cdn2.mielenosoitukset.fi";
  function lcpHost(url) {
    if (!url) return "text";
    if (/^(data|blob):/i.test(url)) return "inline";
    try {
      var host = new URL(url, window.location.href).hostname;
      return host === window.location.hostname ? "self" : host === IMAGE_HOST ? "cdn2" : "other";
    } catch (err) {
      return "other";
    }
  }
  function lcpCache(host, resource) {
    if (host === "text" || host === "inline") return "none";
    if (!resource) return "missing";
    var transfer = resource.transferSize;
    var encoded = resource.encodedBodySize;
    var decoded = resource.decodedBodySize;
    if (typeof transfer !== "number" || (!transfer && !encoded && !decoded)) return "opaque";
    if (transfer === 0) return "hit";
    if (transfer < encoded) return "revalidated";
    return "network";
  }
  function lcpParts(metric) {
    if (metric.name !== "LCP" || metric.navigationType === "back-forward-cache") return null;
    var lcpEntry = metric.entries && metric.entries[metric.entries.length - 1];
    if (!lcpEntry) return null;
    var lcpNav = null;
    var resource = null;
    var url = typeof lcpEntry.url === "string" ? lcpEntry.url : "";
    try {
      lcpNav = performance.getEntriesByType("navigation")[0] || null;
      // The library's validity check (getNavigationEntry): some browsers
      // report a zero or future responseStart, and then the library sends no
      // TTFB and puts all of LCP into render delay. Send no parts instead.
      if (lcpNav && !(lcpNav.responseStart > 0 && lcpNav.responseStart < performance.now())) {
        lcpNav = null;
      }
      if (url) {
        var resources = performance.getEntriesByType("resource");
        for (var i = resources.length - 1; i >= 0 && !resource; i--) {
          if (resources[i].name === url) resource = resources[i];
        }
      }
    } catch (err) {
      return null;
    }
    if (!lcpNav) return null;
    var activationStart = nonNegative(lcpNav.activationStart);
    var ttfb = nonNegative(nonNegative(lcpNav.responseStart) - activationStart);
    var requestStart = Math.max(ttfb, resource
      ? (resource.requestStart || resource.startTime) - activationStart : 0);
    var responseEnd = Math.min(metric.value, Math.max(requestStart, resource
      ? resource.responseEnd - activationStart : 0));
    var spans = {
      ttfb: ttfb,
      load_delay: requestStart - ttfb,
      load_duration: responseEnd - requestStart,
      render_delay: metric.value - responseEnd,
    };
    var parts = {};
    Object.keys(spans).forEach(function (part) {
      parts[part] = Math.round(nonNegative(spans[part]) * 10) / 10;
    });
    var host = lcpHost(url);
    return { parts: parts, host: host, cache: lcpCache(host, resource) };
  }

  function sendVital(metric) {
    if (!metric || VITAL_NAMES.indexOf(metric.name) === -1) return;
    if (typeof metric.value !== "number" || !isFinite(metric.value) || metric.value < 0) return;
    var lcp = lcpParts(metric);
    visit.pending[metric.name] = {
      value: metric.value,
      nav: NAVIGATION_TYPES.indexOf(metric.navigationType) !== -1 ? metric.navigationType : "",
      parts: lcp ? lcp.parts : ttfbParts(metric),
      lh: lcp ? lcp.host : "",
      lc: lcp ? lcp.cache : "",
    };
  }

  // Sends each metric whose latest value has not been queued yet. Without a
  // nonce (no crypto API) a metric is sent once, as the server cannot tell a
  // replacement from a second sample.
  function flushVitals() {
    VITAL_NAMES.forEach(function (name) {
      var entry = visit.pending[name];
      if (!entry) return;
      var sent = Object.prototype.hasOwnProperty.call(visit.sentValue, name);
      if (sent && (!visit.nonce || visit.sentValue[name] === entry.value)) return;
      var seq = (visit.seq[name] || 0) + 1;
      var payload = { metric: name, value: entry.value, nav: entry.nav, ect: connectionType };
      if (visit.nonce) {
        payload.nonce = visit.nonce;
        payload.seq = seq;
      }
      if (entry.parts) payload.parts = entry.parts;
      if (entry.lh) {
        payload.lh = entry.lh;
        payload.lc = entry.lc;
      }
      if (automation) payload.auto = automation;
      try {
        var queued = navigator.sendBeacon(
          "/api/analytics/vitals",
          new Blob([JSON.stringify(payload)], { type: "application/json" })
        );
        if (queued) {
          visit.seq[name] = seq;
          visit.sentValue[name] = entry.value;
        }
      } catch (err) {
        /* analytics must never break the page */
      }
    });
  }

  // A restored bfcache page is a new visit. web-vitals reports the restored
  // page's TTFB from its own capture-phase pageshow listener, added after the
  // load event, so this listener is a capture listener added first: the new
  // visit exists before that report arrives. The previous visit was flushed
  // by pagehide before the page entered the cache.
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) visit = newVisit();
  }, true);

  // The pinned, self-hosted web-vitals library is deferred before this file.
  // Unsupported browsers or a failed optional library download simply omit
  // these metrics without affecting the page or the other analytics beacons.
  if (window.webVitals) {
    window.webVitals.onCLS(sendVital, { reportAllChanges: true });
    window.webVitals.onINP(sendVital, { reportAllChanges: true });
    window.webVitals.onLCP(sendVital, { reportAllChanges: true });
    window.webVitals.onTTFB(sendVital);
  }

  // Every hide sends values that changed since the previous hide, so CLS and
  // INP growth after the visitor returns to the tab is not lost. pagehide is
  // a fallback for browsers that skip visibilitychange on navigation.
  window.addEventListener("pagehide", flushVitals);

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") flushVitals();
  });

  // Map interaction — at most one event per page load.
  function bindMap() {
    var mapEl = document.querySelector(".leaflet-container");
    if (!mapEl || mapEl.dataset.analyticsMapBound) return;
    mapEl.dataset.analyticsMapBound = "1";
    mapEl.addEventListener(
      "pointerdown",
      function () {
        send("map_interaction", path.slice(0, 200));
      },
      { once: true, passive: true }
    );
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindMap, { once: true });
  } else {
    bindMap();
  }

  // External link clicks — target hostname only.
  document.addEventListener(
    "click",
    function (event) {
      var target = event.target;
      while (target && target !== document) {
        if (target.tagName === "A") break;
        target = target.parentNode;
      }
      if (!target || target === document) return;
      var href = target.getAttribute("href") || "";
      if (href.indexOf("http://") !== 0 && href.indexOf("https://") !== 0) return;
      try {
        var url = new URL(href, window.location.href);
        if (url.hostname === window.location.hostname) return;
        send("external_link", url.hostname.slice(0, 200));
      } catch (err) {
        /* ignore malformed hrefs */
      }
    },
    true
  );
})();
