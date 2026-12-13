#!/usr/bin/env python3
"""Build the Font Awesome subset that the public React pages load.

The public pages use about a hundred of Font Awesome's 2,000 icons, but the full
`static/fa/css/all.css` (157 KB) and its webfonts (300 KB) loaded on every page.
This script keeps the same markup (`<i class="fa-solid fa-bullhorn">`) and the
same glyphs, and writes `static/fa-subset/` with only the icons the React code
can render:

- every `fa-<name>` token in `frontend/src`, and
- every quoted string or object key in the TypeScript sources that is an icon
  name, which covers helpers such as `<Icon name="calendar-days" />`,
  `fa-${name}` and the organization page's platform map, and
- the names in EXTRA_ICONS for names built from parts in the code.

Over-including a name costs a few hundred bytes; missing one shows an empty
box, so the scan is deliberately generous. `tests/test_icon_subset.py` fails
when the code uses an icon the subset lacks; rerun this script then.

Flask pages keep loading the full `static/fa/`.

Usage (needs fontTools and brotli, e.g. in a throwaway virtualenv):
    python scripts/build_icon_subset.py
"""
from __future__ import annotations

import hashlib
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FA = ROOT / "mielenosoitukset_fi" / "static" / "fa"
OUT = ROOT / "mielenosoitukset_fi" / "static" / "fa-subset"
SOURCES = ROOT / "frontend" / "src"
RENDER = SOURCES / "app" / "render.tsx"
# Names the code builds from parts, e.g. `fa-chevron-${open ? 'up' : 'down'}`.
EXTRA_ICONS = {"chevron-up", "chevron-down"}
FONTS = {"fa-solid-900": "solid", "fa-regular-400": "regular", "fa-brands-400": "brands"}

TOKEN = re.compile(r"fa-([a-z0-9]+(?:-[a-z0-9]+)*)")
LITERAL = re.compile(r"""['"`]([a-z0-9]+(?:-[a-z0-9]+)*)['"`]""")
# Unquoted object keys, e.g. `{ facebook: 'Facebook', linkedin: 'LinkedIn' }` on the organization page.
KEY = re.compile(r"""(?<![\w.$-])([a-z0-9]+)\s*:\s*['"`]""")
ICON_RULE = re.compile(r"""^\.fa-([a-z0-9-]+)$""")


def css_blocks(css: str) -> list[tuple[str, str]]:
    """Split a stylesheet into top-level (prelude, body) pairs."""
    blocks, depth, start, quote = [], 0, 0, None
    prelude_end = None
    i = 0
    while i < len(css):
        char = css[i]
        if quote:
            if char == "\\":
                i += 1
            elif char == quote:
                quote = None
        elif css.startswith("/*", i):
            end = css.index("*/", i + 2)
            if depth == 0:
                # Drop top-level comments from the prelude.
                css = css[:i] + " " * (end + 2 - i) + css[end + 2:]
            i = end + 1
        elif char in "\"'":
            quote = char
        elif char == "{":
            if depth == 0:
                prelude_end = i
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                blocks.append((css[start:prelude_end].strip(), css[prelude_end + 1:i].strip()))
                start = i + 1
        i += 1
    return blocks


def icon_rules(css: str) -> dict[str, str]:
    """Icon name -> codepoint, from the `.fa-name { --fa: "\\f0a1"; }` rules."""
    rules = {}
    for prelude, body in css_blocks(css):
        match = ICON_RULE.match(prelude)
        value = re.search(r'--fa:\s*"\\([0-9a-f]+)"', body)
        if match and value:
            rules[match.group(1)] = value.group(1)
    return rules


def used_icons(available: set[str]) -> set[str]:
    names = set(EXTRA_ICONS)
    for path in SOURCES.rglob("*"):
        if path.suffix not in {".ts", ".tsx", ".css"}:
            continue
        text = path.read_text(encoding="utf-8")
        names.update(TOKEN.findall(text))
        if path.suffix != ".css":
            names.update(name for name in LITERAL.findall(text) + KEY.findall(text) if name in available)
    return {name for name in names if name in available}


def minify(css: str) -> str:
    css = re.sub(r"\s*\n\s*", "", css)
    return re.sub(r"\s*([{};,])\s*", r"\1", css).replace(";}", "}")


def stamp(data: bytes) -> str:
    """Cache-busting version: the first ten hex digits of the content's SHA-256."""
    return hashlib.sha256(data).hexdigest()[:10]


def stamp_head(render: str, css: str) -> str:
    """Point the head link to fa-subset.css at the file's current content."""
    pattern = re.compile(r'(href="/static/fa-subset/fa-subset\.css)\?v=[^"]*"')
    if len(pattern.findall(render)) != 1:
        raise SystemExit(f"Expected one link to fa-subset.css in {RENDER}")
    return pattern.sub(rf'\g<1>?v={stamp(css.encode("utf-8"))}"', render)


def main() -> int:
    from fontTools import subset
    from fontTools.ttLib import TTFont

    source_css = (FA / "css" / "all.css").read_text(encoding="utf-8")
    rules = icon_rules(source_css)
    icons = used_icons(set(rules))
    codepoints = {int(rules[name], 16) for name in icons}

    OUT.mkdir(exist_ok=True)
    kept_glyphs = {}
    font_stamps = {}
    for font, style in FONTS.items():
        # Keep the source timestamp so the same input always gives the same bytes.
        source = TTFont(FA / "webfonts" / f"{font}.woff2", recalcTimestamp=False)
        present = sorted(cp for cp in codepoints if cp in source.getBestCmap())
        kept_glyphs[style] = len(present)
        options = subset.Options()
        options.flavor = "woff2"
        options.layout_features = ["*"]
        options.name_IDs = ["*"]
        options.notdef_outline = True
        font_subset = subset.Subsetter(options)
        font_subset.populate(unicodes=present)
        font_subset.subset(source)
        source.flavor = "woff2"
        source.save(OUT / f"{font}.woff2")
        font_stamps[font] = stamp((OUT / f"{font}.woff2").read_bytes())

    out = []
    for prelude, body in css_blocks(source_css):
        match = ICON_RULE.match(prelude)
        if match and "--fa:" in body:
            if match.group(1) in icons:
                out.append(f"{prelude}{{{body}}}")
            continue
        if prelude == "@font-face":
            family = re.search(r"font-family:\s*'([^']+)'", body)
            if not family or not family.group(1).startswith("Font Awesome 6"):
                continue  # Font Awesome 4 and 5 compatibility names; the public pages use none.
            body = re.sub(r'url\("\.\./webfonts/([a-z0-9-]+)\.woff2"\) format\("woff2"\),\s*url\([^)]*\) format\("truetype"\)',
                          lambda m: f'url("{m.group(1)}.woff2?v={font_stamps[m.group(1)]}") format("woff2")', body)
        out.append(f"{prelude}{{{body}}}")
    header = ("/*! Font Awesome Free 6.7.1 subset for the public pages; built by scripts/build_icon_subset.py, "
              "do not edit. License: https://fontawesome.com/license/free (Icons: CC BY 4.0, Fonts: SIL OFL 1.1, "
              "Code: MIT License) */\n")
    css = header + minify("\n".join(out)) + "\n"
    (OUT / "fa-subset.css").write_text(css, encoding="utf-8")
    RENDER.write_text(stamp_head(RENDER.read_text(encoding="utf-8"), css), encoding="utf-8")
    shutil.copyfile(FA / "LICENSE.txt", OUT / "LICENSE.txt")
    (OUT / "icons.txt").write_text("\n".join(sorted(icons)) + "\n", encoding="utf-8")
    print(f"{len(icons)} icon names, {len(codepoints)} glyphs; per font: {kept_glyphs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
