#!/usr/bin/env python3
"""Trace layout shifts on public routes and attribute each one to an element.

Loads each route in a fresh Chromium context (cold cache) under a VELOCITY
benchmark profile, records every `layout-shift` entry with its sources and the
resources that finished just before it, and writes one JSON document.

    .venv/bin/python scripts/perf/cls_trace.py --base http://127.0.0.1:8091 \
        --routes /,/demonstrations --profiles mobile,desktop --runs 3 \
        --output /tmp/cls-trace.json

This is a local lab tool. It runs against loopback hosts only, and it sends no
request to any mielenosoitukset.fi host:
- Chromium cannot resolve those names at all, so preconnect hints, WebSockets
  and anything else outside the request router fail before they connect;
- service workers are blocked;
- the cdn2 Bootstrap stylesheet is served from the repository's vendor copy
  (5.3.3, while the page asks for 5.3.0: the same major and minor version);
- every other request to those hosts, and every analytics beacon, is aborted
  (the cdn2 Bootstrap script that Flask pages load stays aborted).
Start the local host with PUBLIC_API_BASE (and PUBLIC_API_LOCAL, if set)
pointing at a fixture API, such as the benchmark harness fixture: the browser
cannot stop the host's own server-side reads. The tool stops after the first
load when the page calls the production API.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import statistics
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

PRODUCTION_DOMAIN = "mielenosoitukset.fi"
PRODUCTION_API_HOST = "api." + PRODUCTION_DOMAIN
BOOTSTRAP_URL = "https://cdn2.mielenosoitukset.fi/vendor/bootstrap/5.3.0/bootstrap.min.css"
VENDOR_BOOTSTRAP = (Path(__file__).resolve().parents[2]
                    / "mielenosoitukset_fi/static/vendor/bootstrap/5.3.3/bootstrap.min.css")
BEACONS = ("/api/analytics/", "cloudflareinsights.com", "/cdn-cgi/rum")
UA_MARKER = "moso-velocity-lab/velocity-cls"


def resolver_fence(domain: str) -> str:
    """A Chromium flag that makes the domain and every name under it, with or
    without a trailing dot, fail to resolve."""
    names = (f"*.{domain}", domain, f"*.{domain}.", f"{domain}.")
    return "--host-resolver-rules=" + ", ".join(f"MAP {name} ~NOTFOUND" for name in names)


# No name under the production domain resolves inside the lab browser.
RESOLVER_FENCE = resolver_fence(PRODUCTION_DOMAIN)


def host_of(url: str) -> str:
    """The URL's host, lower-cased and without a trailing dot ('' if none)."""
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def is_production(url: str) -> bool:
    host = host_of(url)
    return host == PRODUCTION_DOMAIN or host.endswith("." + PRODUCTION_DOMAIN)


def install_fence(context, block=()) -> dict:
    """Route every production and beacon request in the context: serve the cdn2
    Bootstrap stylesheet from the vendor copy and abort the rest. Returns live
    counts: how many stylesheets were served and which production URLs were
    aborted."""
    bootstrap = VENDOR_BOOTSTRAP.read_bytes()
    fence = {"bootstrap_fulfilled": 0, "production_aborted": []}

    def keep_local(request_route) -> None:
        url = request_route.request.url
        if url == BOOTSTRAP_URL:
            request_route.fulfill(status=200, body=bootstrap, headers={
                "content-type": "text/css; charset=utf-8", "access-control-allow-origin": "*"})
            fence["bootstrap_fulfilled"] += 1
            return
        if is_production(url):
            fence["production_aborted"].append(url)
        request_route.abort()

    context.route(lambda url: is_production(url) or any(b in url for b in BEACONS + tuple(block)), keep_local)
    return fence


def is_loopback(url: str) -> bool:
    """True only for an http(s) URL on localhost or a loopback IP literal."""
    if urlsplit(url).scheme not in ("http", "https"):
        return False
    host = host_of(url)
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False

PROFILES = {
    # benchmark-protocol.md: Moto G Power class phone and a desktop on a fast line.
    "mobile": {
        "viewport": {"width": 390, "height": 844}, "device_scale_factor": 3,
        "is_mobile": True, "has_touch": True, "cpu": 4,
        "network": {"latency": 150, "downloadThroughput": 1_600_000 / 8, "uploadThroughput": 750_000 / 8},
    },
    "desktop": {
        "viewport": {"width": 1440, "height": 900}, "device_scale_factor": 1,
        "is_mobile": False, "has_touch": False, "cpu": 1,
        "network": {"latency": 40, "downloadThroughput": 10_000_000 / 8, "uploadThroughput": 5_000_000 / 8},
    },
}

OBSERVER = """
(() => {
  window.__shifts = [];
  window.__marks = [];
  const describe = (node) => {
    if (!node) return null;
    let el = node.nodeType === 1 ? node : node.parentElement;
    if (!el) return '#text';
    const parts = [];
    for (let e = el, i = 0; e && e !== document.documentElement && i < 5; e = e.parentElement, i++) {
      let s = e.tagName.toLowerCase();
      if (e.id) s += '#' + e.id;
      const cls = [...e.classList].slice(0, 3);
      if (cls.length) s += '.' + cls.join('.');
      parts.unshift(s);
    }
    const text = (el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 50);
    return parts.join(' > ') + (text ? ' | ' + text : '');
  };
  const rect = (r) => [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)];
  new PerformanceObserver((list) => {
    for (const e of list.getEntries()) {
      window.__shifts.push({
        value: e.value, t: Math.round(e.startTime), input: e.hadRecentInput,
        phase: window.__phase || 'load',
        sources: (e.sources || []).map((s) => ({ node: describe(s.node), prev: rect(s.previousRect), cur: rect(s.currentRect) })),
      });
    }
  }).observe({ type: 'layout-shift', buffered: true });
  new PerformanceObserver((list) => {
    for (const e of list.getEntries()) window.__marks.push({ name: e.name, t: Math.round(e.startTime) });
  }).observe({ type: 'paint', buffered: true });
  new PerformanceObserver((list) => {
    for (const e of list.getEntries()) window.__marks.push({ name: 'lcp', t: Math.round(e.startTime), node: describe(e.element) });
  }).observe({ type: 'largest-contentful-paint', buffered: true });
})();
"""

COLLECT = """
() => ({
  shifts: window.__shifts,
  marks: window.__marks,
  resources: performance.getEntriesByType('resource').map((r) => ({
    name: r.name.replace(location.origin, ''), type: r.initiatorType,
    start: Math.round(r.startTime), end: Math.round(r.responseEnd),
  })),
  dcl: Math.round(performance.getEntriesByType('navigation')[0]?.domContentLoadedEventEnd || 0),
  load: Math.round(performance.getEntriesByType('navigation')[0]?.loadEventEnd || 0),
})
"""


def session_window_cls(shifts: list[dict]) -> float:
    """The web-vitals definition: largest burst, 1 s gap, 5 s window."""
    best = current = 0.0
    first = last = None
    for shift in sorted(shifts, key=lambda s: s["t"]):
        if shift["input"]:
            continue
        t = shift["t"]
        if first is not None and t - last < 1000 and t - first < 5000:
            current += shift["value"]
        else:
            current, first = shift["value"], t
        last = t
        best = max(best, current)
    return best


def attribute(shift: dict, resources: list[dict]) -> list[str]:
    """Resources that finished in the 1.5 s before the shift: the likely triggers."""
    window = [r for r in resources if shift["t"] - 1500 <= r["end"] <= shift["t"]]
    window.sort(key=lambda r: shift["t"] - r["end"])
    return [f'{r["type"]}:{r["name"][:90]}@{r["end"]}' for r in window[:4]]


def wait_until_quiet(page, quiet_ms: int = 3000, limit_ms: int = 30_000) -> None:
    """Wait until no resource finished and nothing shifted for `quiet_ms`.

    Pages that poll never reach "networkidle", so this watches the two signals
    that matter for layout stability instead.
    """
    signature = None
    stable_since = waited = 0
    while waited < limit_ms:
        current = page.evaluate("[performance.getEntriesByType('resource').length, window.__shifts.length]")
        if current != signature:
            signature, stable_since = current, waited
        elif waited - stable_since >= quiet_ms:
            return
        page.wait_for_timeout(250)
        waited += 250


def run_once(browser, base: str, route: str, profile_name: str, scroll: bool, block: list[str], search: str = "",
             interaction_latency: int = 0, user_agent: str | None = None) -> dict:
    profile = PROFILES[profile_name]
    context = browser.new_context(
        viewport=profile["viewport"], device_scale_factor=profile["device_scale_factor"],
        is_mobile=profile["is_mobile"], has_touch=profile["has_touch"], locale="fi-FI",
        timezone_id="Europe/Helsinki", color_scheme="light", user_agent=user_agent,
        service_workers="block",
    )
    fence = install_fence(context, block)
    stopped = fence["production_aborted"]
    page = context.new_page()
    page.add_init_script(OBSERVER)
    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
    cdp.send("Network.emulateNetworkConditions", {"offline": False, **profile["network"]})
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": profile["cpu"]})
    started = time.monotonic()
    page.goto(base + route, wait_until="load", timeout=90_000)
    wait_until_quiet(page)
    if search and page.locator("#demo-search").count():
        # Interact only once React owns the form; before hydration Enter submits natively.
        page.wait_for_function(
            "Object.keys(document.querySelector('#demo-search')).some(k => k.startsWith('__reactProps'))",
            timeout=60_000)
        # A visitor filters the list: type, submit with Enter, read the result.
        if interaction_latency:
            # A slow answer arrives after the 500 ms input grace period, as on a poor connection.
            cdp.send("Network.emulateNetworkConditions",
                     {"offline": False, **profile["network"], "latency": interaction_latency})
        for term in search.split("|"):
            page.evaluate("window.__phase = 'filter'")
            page.fill("#demo-search", "")
            page.locator("#demo-search").press_sequentially(term, delay=60)
            page.keyboard.press("Enter")
            wait_until_quiet(page)
    if scroll:
        page.evaluate("window.__phase = 'scroll'")
        # The public shell scrolls <body>, not the document, so scroll whichever does.
        scroller = ("(document.body.scrollHeight > document.body.clientHeight + 1"
                    " ? document.body : document.scrollingElement)")
        height = page.evaluate(f"{scroller}.scrollHeight")
        step = profile["viewport"]["height"] * 0.8
        y = 0
        while y < height and y < 20000:
            y += step
            page.evaluate(f"{scroller}.scrollBy(0, {step})")
            page.wait_for_timeout(400)
            height = page.evaluate(f"{scroller}.scrollHeight")
        page.wait_for_timeout(1500)
    data = page.evaluate(COLLECT)
    data["wall_ms"] = round((time.monotonic() - started) * 1000)
    context.close()
    data["production_requests_aborted"] = len(stopped)
    if any(host_of(url) == PRODUCTION_API_HOST for url in stopped):
        raise SystemExit(f"{base} calls the production API. Restart it with PUBLIC_API_BASE (and "
                         "PUBLIC_API_LOCAL, if set) pointing at a fixture API, then run again.")
    for phase in ("load", "filter", "scroll"):
        data[f"cls_{phase}"] = round(session_window_cls([s for s in data["shifts"] if s["phase"] == phase]), 4)
    data["cls_total"] = round(session_window_cls(data["shifts"]), 4)
    for shift in data["shifts"]:
        shift["after"] = attribute(shift, data["resources"])
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="Candidate host")
    parser.add_argument("--baseline", help="Baseline host: runs alternate ABBA with --base")
    parser.add_argument("--routes", required=True,
                        help="Comma-separated paths; a|b|c rotates those paths across runs as one route")
    parser.add_argument("--profiles", default="mobile,desktop")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--scroll", action="store_true", help="Scroll through the page after load")
    parser.add_argument("--block", default="", help="Comma-separated URL substrings to abort")
    parser.add_argument("--search", default="", help="Listing search terms to submit after load, separated by |")
    parser.add_argument("--interaction-latency", type=int, default=0, help="Network latency (ms) while filtering")
    parser.add_argument("--pause", type=float, default=0.0, help="Seconds between navigations")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    block = [b for b in args.block.split(",") if b]
    builds = [("candidate", args.base)] + ([("baseline", args.baseline)] if args.baseline else [])
    for _, base in builds:
        if not is_loopback(base):
            parser.error(f"{base} is not a loopback host; this tool runs against "
                         "http(s)://localhost, 127.0.0.0/8 or [::1] only")
    results = []
    partial = args.output.with_suffix(".partial.jsonl")
    partial.unlink(missing_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=[RESOLVER_FENCE])
        probe = browser.new_page()
        user_agent = f"{probe.evaluate('navigator.userAgent')} {UA_MARKER}"
        probe.close()
        for run in range(args.runs):
            for group in args.routes.split(","):
                choices = group.split("|")
                route = choices[run % len(choices)]
                for profile in args.profiles.split(","):
                    # ABBA: alternate which build goes first so drift cancels out.
                    for build, base in (builds if run % 2 == 0 else builds[::-1]):
                        data = run_once(browser, base, route, profile, args.scroll, block, args.search,
                                        args.interaction_latency, user_agent)
                        results.append({"build": build, "group": group, "route": route, "profile": profile,
                                        "run": run, **data})
                        # Keep every finished run on disk, so a killed sweep loses at most one load.
                        with partial.open("a", encoding="utf-8") as handle:
                            handle.write(json.dumps(results[-1], ensure_ascii=False) + "\n")
                        big = [s for s in data["shifts"] if s["value"] >= 0.01]
                        print(f'{build:9} {profile:7} {route[:46]:46} run {run} cls {data["cls_load"]:.3f} '
                              f'filter {data["cls_filter"]:.3f} scroll {data["cls_scroll"]:.3f} '
                              f'shifts>=0.01 {len(big)}', flush=True)
                        if args.pause:
                            time.sleep(args.pause)
        browser.close()
    summary = summarize(results)
    for key, value in summary.items():
        print(key, json.dumps(value))
    args.output.write_text(json.dumps({"builds": dict(builds), "summary": summary, "results": results},
                                      ensure_ascii=False, indent=1))
    return 0


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(p * (len(ordered) - 1))))]


def stats(values: list[float]) -> dict:
    return {"n": len(values), "p50": round(statistics.median(values), 4), "p75": round(percentile(values, .75), 4),
            "p95": round(percentile(values, .95), 4), "max": round(max(values), 4)}


def summarize(results: list[dict]) -> dict:
    """Per route group and profile: percentiles per build, and the median
    difference (candidate - baseline) with a bootstrap 95% interval."""
    import random
    rng = random.Random(20261211)
    out = {}
    keys = sorted({(r["group"], r["profile"]) for r in results})
    for group, profile in keys:
        rows = [r for r in results if r["group"] == group and r["profile"] == profile]
        entry = {}
        for build in sorted({r["build"] for r in rows}):
            entry[build] = stats([r["cls_load"] for r in rows if r["build"] == build])
        cand = [r["cls_load"] for r in rows if r["build"] == "candidate"]
        base = [r["cls_load"] for r in rows if r["build"] == "baseline"]
        if cand and base:
            diffs = []
            for _ in range(2000):
                diffs.append(statistics.median(rng.choices(cand, k=len(cand)))
                             - statistics.median(rng.choices(base, k=len(base))))
            diffs.sort()
            entry["median_diff"] = round(statistics.median(cand) - statistics.median(base), 4)
            entry["median_diff_ci95"] = [round(diffs[49], 4), round(diffs[1949], 4)]
        out[f"{profile} {group}"] = entry
    return out


if __name__ == "__main__":
    sys.exit(main())
