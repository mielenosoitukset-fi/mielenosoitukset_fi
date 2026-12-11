#!/usr/bin/env python3
"""Lab benchmark for the critical rendering path (VELOCITY).

Loads routes from one or more arms of `critpath_stack.mjs` in Chromium with
mobile or desktop throttling, interleaving the arms run by run (ABAB, then
BABA), and records per load: TTFB, FCP, LCP (with its element), CLS (total
and largest session window, with the shifted elements), render-blocking
resources, CSS and font bytes and requests, third-party requests before first
paint and the depth of the CSS/font request chain.

Run the stack with --cdn-port 28460 (and --offline once recorded): lab Chromium
reaches no production host, see browser_args().

Examples:
    python scripts/perf/critpath_bench.py --arm base=https://127.0.0.1:28443 \
        --runs 15 --profiles mobile desktop --out results.json
    python scripts/perf/critpath_bench.py --arm base=... --arm cand=... --routes / /demonstrations

Run `summarize` on the output to get percentiles and bootstrap intervals:
    python scripts/perf/critpath_bench.py summarize results.json [--compare base cand]

Needs the Python Playwright package with its Chromium build. Lab numbers do
not prove field targets; see docs/performance/velocity/benchmark-protocol.md.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

def browser_args(cdn_port: int | None) -> list[str]:
    """Chromium flags for lab runs: no request may reach production.

    cdn2.mielenosoitukset.fi goes to the replayed copy that critpath_stack.mjs
    serves on --cdn-port; every other mielenosoitukset.fi host resolves to
    nothing. Third-party hosts (for example Google Fonts in the baseline) stay
    reachable, because removing them is what the experiments measure.
    """
    rules = ["MAP mielenosoitukset.fi ~NOTFOUND", "MAP *.mielenosoitukset.fi ~NOTFOUND"]
    if cdn_port:
        rules.insert(0, f"MAP cdn2.mielenosoitukset.fi:443 127.0.0.1:{cdn_port}")
    return ["--ignore-certificate-errors", f"--host-resolver-rules={', '.join(rules)}"]


DEFAULT_ROUTES = [
    "/", "/demonstrations", "/demonstration/6b1854831ccdfcdd7f4db00e", "/city/helsinki", "/calendar/",
    "/mielenosoitukset-tanaan", "/organization/687defb28df1a326cb5f7b33", "/tag/palestiina", "/submit", "/cities",
]
PROFILES = {
    # Moto G Power class phone on a slow 4G connection.
    "mobile": {"viewport": {"width": 390, "height": 844}, "dpr": 3, "mobile": True, "cpu": 4,
               "latency": 150, "down": 1_600_000 / 8, "up": 750_000 / 8,
               "ua": "Mozilla/5.0 (Linux; Android 11; moto g power (2022)) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36"},
    "desktop": {"viewport": {"width": 1440, "height": 900}, "dpr": 1, "mobile": False, "cpu": 1,
                "latency": 40, "down": 10_000_000 / 8, "up": 5_000_000 / 8,
                "ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"},
}

OBSERVERS = """
(() => {
  const S = window.__cp = { lcp: [], shifts: [], fcp: null };
  const name = (n) => {
    if (!n) return null;
    if (!n.tagName) return n.nodeName;
    let s = n.tagName.toLowerCase();
    if (n.id) s += '#' + n.id;
    if (n.classList && n.classList.length) s += '.' + [...n.classList].slice(0, 3).join('.');
    return s;
  };
  const watch = (type, fn) => { try { new PerformanceObserver((l) => l.getEntries().forEach(fn)).observe({ type, buffered: true }); } catch (e) {} };
  watch('largest-contentful-paint', (e) => S.lcp.push({ t: e.startTime, size: e.size, el: name(e.element), url: e.url || null }));
  watch('layout-shift', (e) => { if (!e.hadRecentInput) S.shifts.push({ t: e.startTime, v: e.value, src: (e.sources || []).map((s) => name(s.node)) }); });
  watch('paint', (e) => { if (e.name === 'first-contentful-paint') S.fcp = e.startTime; });
})();
"""

COLLECT = """
() => {
  const nav = performance.getEntriesByType('navigation')[0];
  const res = performance.getEntriesByType('resource').map((r) => ({
    name: r.name, type: r.initiatorType, start: r.startTime, end: r.responseEnd,
    blocking: r.renderBlockingStatus || null,
  }));
  return { cp: window.__cp, ttfb: nav ? nav.responseStart : null, dcl: nav ? nav.domContentLoadedEventEnd : null,
           load: nav ? nav.loadEventEnd : null, resources: res,
           fontsLoaded: [...document.fonts].filter((f) => f.status === 'loaded').map((f) => `${f.family} ${f.weight} ${f.style}`) };
}
"""


def session_window_cls(shifts: list[dict]) -> float:
    """Largest session window: shifts less than 1 s apart, window at most 5 s (web-vitals)."""
    best = current = 0.0
    first = last = None
    for shift in sorted(shifts, key=lambda s: s["t"]):
        if first is not None and shift["t"] - last < 1000 and shift["t"] - first < 5000:
            current += shift["v"]
        else:
            current, first = shift["v"], shift["t"]
        last = shift["t"]
        best = max(best, current)
    return best


def kind_of(url: str, mime: str) -> str:
    path = urlparse(url).path
    if "css" in mime or path.endswith(".css") or "fonts.googleapis.com/css" in url:
        return "css"
    if "font" in mime or path.endswith((".woff2", ".woff", ".ttf")):
        return "font"
    if "javascript" in mime or path.endswith((".js", ".mjs")):
        return "js"
    if mime.startswith("image/"):
        return "image"
    if "json" in mime:
        return "data"
    if "html" in mime:
        return "html"
    return "other"


def measure(browser, base_url: str, route: str, profile: dict, warm: bool) -> dict:
    context = browser.new_context(
        viewport=profile["viewport"], device_scale_factor=profile["dpr"], is_mobile=profile["mobile"],
        has_touch=profile["mobile"], user_agent=profile["ua"], ignore_https_errors=True, locale="fi-FI",
        service_workers="block")
    context.add_init_script(OBSERVERS)
    page = context.new_page()
    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": profile["latency"],
             "downloadThroughput": profile["down"], "uploadThroughput": profile["up"]})
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": profile["cpu"]})
    requests: dict[str, dict] = {}
    inflight: set[str] = set()
    last_activity = [time.monotonic()]

    def on_request(event):
        initiator = event.get("initiator", {})
        source = initiator.get("url")
        if not source:
            frames = (initiator.get("stack") or {}).get("callFrames") or []
            source = frames[0]["url"] if frames else None
        requests[event["requestId"]] = {"url": event["request"]["url"], "from": source,
                                        "t": event["timestamp"], "mime": "", "bytes": 0, "status": None}
        inflight.add(event["requestId"])
        last_activity[0] = time.monotonic()

    def on_response(event):
        entry = requests.get(event["requestId"])
        if entry:
            entry["mime"] = event["response"].get("mimeType", "")
            entry["status"] = event["response"].get("status")
            entry["cached"] = bool(event["response"].get("fromDiskCache") or event["response"].get("fromMemoryCache"))

    def on_done(event):
        entry = requests.get(event["requestId"])
        if entry:
            entry["bytes"] = event.get("encodedDataLength", 0)
        inflight.discard(event["requestId"])
        last_activity[0] = time.monotonic()

    def on_failed(event):
        inflight.discard(event["requestId"])
        last_activity[0] = time.monotonic()

    cdp.on("Network.requestWillBeSent", on_request)
    cdp.on("Network.responseReceived", on_response)
    cdp.on("Network.loadingFinished", on_done)
    cdp.on("Network.loadingFailed", on_failed)

    url = base_url.rstrip("/") + route
    if warm:
        page.goto(url, wait_until="load", timeout=90_000)
        page.wait_for_timeout(2000)
        requests.clear()
        inflight.clear()
    started = time.monotonic()
    page.goto(url, wait_until="load", timeout=90_000)
    # Settle: 2 s without network activity (lazy images, late fonts), at most 30 s after load.
    while time.monotonic() - started < 60:
        if not inflight and time.monotonic() - last_activity[0] > 2.0:
            break
        page.wait_for_timeout(250)
    data = page.evaluate(COLLECT)
    context.close()

    origin = urlparse(base_url).netloc
    cp = data["cp"] or {"lcp": [], "shifts": [], "fcp": None}
    fcp = cp["fcp"]
    lcp = cp["lcp"][-1] if cp["lcp"] else None
    by_url: dict[str, dict] = {}
    for entry in requests.values():
        entry["kind"] = kind_of(entry["url"], entry["mime"])
        by_url.setdefault(entry["url"], entry)
    document_url = url

    def depth(target: str, seen: set[str] | None = None) -> int:
        seen = seen or set()
        entry = by_url.get(target)
        if target == document_url or entry is None or target in seen:
            return 0
        seen.add(target)
        parent = entry.get("from")
        return 1 + (depth(parent, seen) if parent else 0)

    resources = data["resources"]
    first_party = lambda u: urlparse(u).netloc == origin  # noqa: E731
    critical = [e for e in by_url.values() if e["kind"] in ("css", "font")]
    totals = {}
    for kind in ("css", "font", "js", "image", "data", "html", "other"):
        items = [e for e in requests.values() if e["kind"] == kind]
        totals[f"{kind}_bytes"] = sum(e["bytes"] for e in items)
        totals[f"{kind}_requests"] = len(items)
    third_before_fcp = [r["name"] for r in resources if fcp is not None and r["start"] < fcp and not first_party(r["name"])]
    is_css = lambda r: r["type"] in ("link", "css") and (".css" in r["name"] or "fonts.googleapis.com/css" in r["name"])  # noqa: E731
    is_font = lambda r: urlparse(r["name"]).path.endswith((".woff2", ".woff", ".ttf"))  # noqa: E731
    return {
        "ttfb": data["ttfb"], "fcp": fcp, "lcp": lcp["t"] if lcp else None,
        "lcp_element": lcp["el"] if lcp else None, "lcp_url": lcp["url"] if lcp else None,
        "cls": round(sum(s["v"] for s in cp["shifts"]), 4), "cls_window": round(session_window_cls(cp["shifts"]), 4),
        "shifts": [{"t": round(s["t"]), "v": round(s["v"], 4), "src": s["src"]} for s in cp["shifts"] if s["v"] >= 0.001],
        "last_shift": round(max((s["t"] for s in cp["shifts"]), default=0)),
        "dcl": data["dcl"], "load": data["load"],
        "render_blocking": [r["name"] for r in resources if r["blocking"] == "blocking"],
        # Stylesheets that arrived after first paint, i.e. could re-layout painted content.
        "css_after_fcp": sorted({r["name"] for r in resources if is_css(r) and fcp is not None and r["end"] > fcp}),
        "fonts_done": round(max((r["end"] for r in resources if is_font(r)), default=0)),
        "wall_s": round(time.monotonic() - started, 1),
        "third_party_before_fcp": len(third_before_fcp),
        "third_party_before_fcp_urls": sorted(set(third_before_fcp)),
        "chain_depth": max((depth(e["url"]) for e in critical), default=0),
        "total_bytes": sum(e["bytes"] for e in requests.values()), "requests": len(requests),
        "fonts_loaded": sorted(set(data["fontsLoaded"])),
        **totals,
    }


def run(args) -> None:
    from playwright.sync_api import sync_playwright

    arms = dict(item.split("=", 1) for item in args.arm)
    out = Path(args.out)
    records = json.loads(out.read_text())["samples"] if out.exists() and args.resume else []
    records = [s for s in records if "error" not in s]
    done = {(s["arm"], s["route"], s["profile"], s["run"]) for s in records}
    meta = {"routes": args.routes, "profiles": args.profiles, "arms": arms, "runs": args.runs,
            "cache": "warm" if args.warm else "cold", "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "conditions": {name: {k: v for k, v in PROFILES[name].items() if k != "ua"} for name in args.profiles}}
    with sync_playwright() as p:
        browser = p.chromium.launch(args=browser_args(args.cdn_port))
        meta["browser"] = browser.version
        meta["cdn2"] = f"replayed on {args.cdn_port}" if args.cdn_port else "blocked"
        for index in range(args.first_run, args.first_run + args.runs):
            for profile in args.profiles:
                routes = list(args.routes)
                random.Random(index).shuffle(routes)
                for route in routes:
                    order = list(arms) if index % 2 == 0 else list(reversed(arms))
                    for arm in order:
                        if (arm, route, profile, index) in done:
                            continue  # measured before --resume
                        try:
                            sample = measure(browser, arms[arm], route, PROFILES[profile], args.warm)
                        except Exception as error:  # noqa: BLE001 - record and continue the run
                            sample = {"error": str(error)[:300]}
                        sample.update(arm=arm, route=route, profile=profile, run=index)
                        records.append(sample)
                        print(f"{index} {profile} {arm} {route} fcp={sample.get('fcp')} lcp={sample.get('lcp')} "
                              f"cls={sample.get('cls')} css={sample.get('css_bytes')}", flush=True)
                out.write_text(json.dumps({"meta": meta, "samples": records}, indent=1))
        browser.close()


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, round(q / 100 * (len(ordered) - 1))))
    return ordered[rank]


def bootstrap(values: list[float], other: list[float] | None = None, rounds: int = 2000) -> list[float]:
    """95% interval of the median, or of the median difference other - values."""
    rng = random.Random(7)
    estimates = []
    for _ in range(rounds):
        a = [rng.choice(values) for _ in values]
        if other is None:
            estimates.append(statistics.median(a))
        else:
            b = [rng.choice(other) for _ in other]
            estimates.append(statistics.median(b) - statistics.median(a))
    estimates.sort()
    return [round(estimates[int(0.025 * rounds)], 4), round(estimates[int(0.975 * rounds)], 4)]


METRICS = ["ttfb", "fcp", "lcp", "cls", "cls_window", "last_shift", "fonts_done", "css_bytes", "css_requests", "font_bytes",
           "font_requests", "js_bytes", "total_bytes", "requests", "chain_depth", "third_party_before_fcp"]


def summarize(args) -> None:
    files = [json.loads(Path(name).read_text()) for name in args.file]
    data = {"meta": files[0]["meta"], "samples": [s for f in files for s in f["samples"]]}
    samples = [s for s in data["samples"] if "error" not in s]
    groups: dict[tuple, list[dict]] = {}
    for s in samples:
        groups.setdefault((s["profile"], s["route"], s["arm"]), []).append(s)
    summary = {}
    for (profile, route, arm), items in sorted(groups.items()):
        row = {"n": len(items)}
        for metric in METRICS:
            values = [s[metric] for s in items if s.get(metric) is not None]
            if not values:
                continue
            row[metric] = {"p50": round(percentile(values, 50), 4), "p75": round(percentile(values, 75), 4),
                           "p95": round(percentile(values, 95), 4), "max": round(max(values), 4)}
            if metric in ("fcp", "lcp", "cls", "cls_window"):
                row[metric]["p50_ci95"] = bootstrap(values)
        blocking = {}
        for s in items:
            for name in s["render_blocking"]:
                blocking[name] = blocking.get(name, 0) + 1
        row["render_blocking"] = sorted(blocking)
        late = {}
        for s in items:
            for name in s.get("css_after_fcp", []):
                late[name] = late.get(name, 0) + 1
        row["css_after_fcp_share"] = {k: round(v / len(items), 2) for k, v in sorted(late.items())}
        lcp_elements = {}
        for s in items:
            lcp_elements[s.get("lcp_element")] = lcp_elements.get(s.get("lcp_element"), 0) + 1
        row["lcp_elements"] = lcp_elements
        sources = {}
        for s in items:
            for shift in s["shifts"]:
                for src in shift["src"] or ["?"]:
                    sources[src] = round(sources.get(src, 0) + shift["v"] / len(items), 4)
        row["cls_sources_mean"] = dict(sorted(sources.items(), key=lambda kv: -kv[1])[:8])
        summary.setdefault(profile, {}).setdefault(route, {})[arm] = row
    if args.compare:
        base, cand = args.compare
        for profile, routes in summary.items():
            for route, arms in routes.items():
                if base not in arms or cand not in arms:
                    continue
                diff = {}
                for metric in ("fcp", "lcp", "cls", "cls_window", "css_bytes", "font_bytes", "total_bytes"):
                    a = [s[metric] for s in groups[(profile, route, base)] if s.get(metric) is not None]
                    b = [s[metric] for s in groups[(profile, route, cand)] if s.get(metric) is not None]
                    if a and b:
                        diff[metric] = {"median_diff": round(statistics.median(b) - statistics.median(a), 4),
                                        "ci95": bootstrap(a, b)}
                arms["diff"] = diff
    print(json.dumps({"meta": data["meta"], "errors": len(data["samples"]) - len(samples), "summary": summary},
                     indent=1, ensure_ascii=False))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    summary = sub.add_parser("summarize")
    summary.add_argument("file", nargs="+", help="one or more result files (e.g. parallel shards)")
    summary.add_argument("--compare", nargs=2, metavar=("BASE", "CANDIDATE"))
    parser.add_argument("--arm", action="append", default=[], help="NAME=URL of a critpath_stack arm")
    parser.add_argument("--routes", nargs="+", default=DEFAULT_ROUTES)
    parser.add_argument("--profiles", nargs="+", default=["mobile", "desktop"], choices=sorted(PROFILES))
    parser.add_argument("--runs", type=int, default=15)
    parser.add_argument("--first-run", type=int, default=0,
                        help="index of the first run, to split runs across parallel processes")
    parser.add_argument("--warm", action="store_true", help="measure a repeat view in the same context")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--out", default="critpath-results.json")
    parser.add_argument("--cdn-port", type=int, default=28460,
                        help="port of the replayed cdn2 (critpath_stack.mjs --cdn-port); 0 blocks cdn2")
    args = parser.parse_args(sys.argv[1:])
    if args.command == "summarize":
        summarize(args)
    elif not args.arm:
        parser.error("give at least one --arm NAME=URL")
    else:
        run(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
