#!/usr/bin/env python3
"""Check that a critical-path change leaves the finished page unchanged.

Loads each route from two arms of `critpath_stack.mjs` (same replayed data) at
390 px and 1440 px in the light and dark themes, waits until fonts and the
network are idle, then compares:

- a full-page screenshot, pixel by pixel, and
- the computed style and box of every element (layout, type, colour).

Every difference is listed with the element it belongs to, so a change can be
explained or fixed. Screenshots and diff images go to --out for the visual
review packet. Dynamic text (the detail countdown) is masked.

    python scripts/perf/critpath_parity.py --base https://127.0.0.1:28443 \
        --candidate https://127.0.0.1:28444 --out /tmp/parity [--routes / /demonstrations]
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from critpath_bench import DEFAULT_ROUTES, browser_args

MASK = [".detail-countdown"]
PROPERTIES = [
    "display", "position", "box-sizing", "width", "height", "margin-top", "margin-right", "margin-bottom",
    "margin-left", "padding-top", "padding-right", "padding-bottom", "padding-left", "border-top-width",
    "border-bottom-width", "border-left-width", "border-right-width", "border-top-color", "border-radius",
    "font-family", "font-size", "font-weight", "font-style", "line-height", "letter-spacing", "text-align",
    "text-transform", "color", "background-color", "background-image", "box-shadow", "opacity", "visibility",
    "gap", "grid-template-columns", "flex-direction", "justify-content", "align-items", "outline-style",
    "list-style-type", "text-decoration-line", "vertical-align", "content", "overflow-x", "white-space",
]
DUMP = """
(props) => {
  const out = [];
  const walk = (el, path) => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const entry = { path, tag: el.tagName.toLowerCase(), cls: el.getAttribute('class') || '',
      box: [Math.round(r.x * 10) / 10, Math.round((r.y + scrollY) * 10) / 10, Math.round(r.width * 10) / 10, Math.round(r.height * 10) / 10],
      style: Object.fromEntries(props.map((p) => [p, cs.getPropertyValue(p)])) };
    for (const pseudo of ['::before', '::after']) {
      const ps = getComputedStyle(el, pseudo);
      if (ps.content && ps.content !== 'none' && ps.content !== 'normal') {
        entry[pseudo] = Object.fromEntries(['content', 'font-family', 'font-weight', 'width', 'display'].map((p) => [p, ps.getPropertyValue(p)]));
      }
    }
    out.push(entry);
    [...el.children].forEach((child, i) => { if (!['SCRIPT', 'STYLE', 'LINK', 'META', 'NOSCRIPT'].includes(child.tagName)) walk(child, path + '/' + i); });
  };
  walk(document.documentElement, 'html');
  return out;
}
"""


def capture(browser, url: str, width: int, theme: str, shot: Path) -> list[dict]:
    context = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=theme,
                                  ignore_https_errors=True, locale="fi-FI", reduced_motion="reduce",
                                  device_scale_factor=1)
    page = context.new_page()
    page.goto(url, wait_until="load", timeout=60_000)
    page.wait_for_load_state("networkidle", timeout=30_000)
    page.evaluate("document.fonts.ready")
    page.add_style_tag(content="*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}")
    page.wait_for_timeout(500)
    page.screenshot(path=str(shot), full_page=True, mask=[page.locator(sel) for sel in MASK])
    dump = page.evaluate(DUMP, PROPERTIES)
    context.close()
    return dump


def pixel_diff(a: Path, b: Path, out: Path) -> dict:
    from PIL import Image, ImageChops

    image_a, image_b = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    if image_a.size != image_b.size:
        return {"same_size": False, "size_a": image_a.size, "size_b": image_b.size}
    diff = ImageChops.difference(image_a, image_b)
    box = diff.getbbox()
    if not box:
        return {"same_size": True, "pixels": 0}
    mask = diff.convert("L").point(lambda v: 255 if v > 0 else 0)
    count = sum(1 for v in mask.getdata() if v)
    mask.save(out)
    return {"same_size": True, "pixels": count, "bbox": box}


def style_diff(a: list[dict], b: list[dict]) -> list[dict]:
    by_path = {entry["path"]: entry for entry in b}
    diffs = []
    if len(a) != len(b):
        diffs.append({"structure": f"{len(a)} vs {len(b)} elements"})
    for entry in a:
        other = by_path.get(entry["path"])
        if other is None or other["tag"] != entry["tag"]:
            continue
        changed = {k: [v, other["style"].get(k)] for k, v in entry["style"].items() if other["style"].get(k) != v}
        if entry["box"] != other["box"]:
            changed["box"] = [entry["box"], other["box"]]
        for pseudo in ("::before", "::after"):
            if entry.get(pseudo) != other.get(pseudo):
                changed[pseudo] = [entry.get(pseudo), other.get(pseudo)]
        if changed:
            diffs.append({"el": f"{entry['tag']}.{entry['cls'][:60]}", "path": entry["path"], "changed": changed})
    return diffs


def main() -> int:
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--routes", nargs="+", default=DEFAULT_ROUTES)
    parser.add_argument("--widths", nargs="+", type=int, default=[390, 1440])
    parser.add_argument("--themes", nargs="+", default=["light", "dark"])
    parser.add_argument("--out", required=True)
    parser.add_argument("--cdn-port", type=int, default=28460, help="replayed cdn2 port; 0 blocks cdn2")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=[*browser_args(args.cdn_port), "--font-render-hinting=none"])
        for route in args.routes:
            for width in args.widths:
                for theme in args.themes:
                    slug = (route.strip("/").replace("/", "_") or "home") + f"-{width}-{theme}"
                    shots = {arm: out / f"{slug}-{arm}.png" for arm in ("base", "candidate")}
                    dumps = {arm: capture(browser, getattr(args, arm).rstrip("/") + route, width, theme, shots[arm])
                             for arm in ("base", "candidate")}
                    pixels = pixel_diff(shots["base"], shots["candidate"], out / f"{slug}-diff.png")
                    styles = style_diff(dumps["base"], dumps["candidate"])
                    report.append({"route": route, "width": width, "theme": theme, "pixels": pixels,
                                   "style_diffs": len(styles), "first_diffs": styles[:25],
                                   "sha256": {arm: hashlib.sha256(shots[arm].read_bytes()).hexdigest()[:16] for arm in shots}})
                    print(f"{route} {width} {theme}: pixels={pixels.get('pixels', pixels)} style_diffs={len(styles)}", flush=True)
        browser.close()
    (out / "parity.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
