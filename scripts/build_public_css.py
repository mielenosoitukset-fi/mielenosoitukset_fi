#!/usr/bin/env python3
"""Build the stylesheets that only the public React host loads.

`static/css/style.css` is shared with the Flask pages. It `@import`s four local
files and Google Fonts twice, so a public page discovered its fonts three
requests deep and from a third party. This script writes, for the React host:

- `static/css/public-fonts.css`: self-hosted Inter, with Google's own files,
  weights and unicode ranges, so text renders exactly as before. The design
  system uses Inter only; legacy rules that still name Montserrat or Roboto
  resolve to the same Inter files on these pages.
- `static/css/public-base.css`: the stylesheets the public pages loaded
  asynchronously, in their cascade order, now small enough to block first
  paint so the first paint is the final layout: `style.css` with its local
  imports inlined and no Google Fonts imports, then Bootstrap 5.3.0 (the file
  cdn2 serves). Both are purged to the rules the React code can match: a rule
  is kept unless it needs a class or id that appears nowhere in the React
  sources or the scripts the pages load. Element, attribute and `:root` rules
  always stay, and so do classes the code builds from parts (`page-${n}`).

- `static/css/public-shell.css`: the shared stylesheets every public page then
  loaded one by one (`home.css`, `product-tokens.css`, `user-workspace.css`,
  `public-header.css`, `flash.css`, `public_hero.css`), in that order and
  purged the same way, as one file.

The script also stamps each of these links in the React head
(`frontend/src/app/render.tsx`) with a hash of the file, so a changed file is
never served from a stale cache. Run it after editing any source stylesheet.
Flask templates keep `style.css`, the separate files, Bootstrap from cdn2 and
Google Fonts. `tests/test_public_css_build.py` fails when an output or a
stamp is stale.

Usage: python scripts/build_public_css.py
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = ROOT / "mielenosoitukset_fi" / "static" / "css"
FONT_DIR = "/static/fonts/inter"
FONT_FILES = ROOT / "mielenosoitukset_fi" / "static" / "fonts" / "inter"


def font_stamp(subset: str) -> str:
    """Content stamp of one font file, so the server can keep it for a year (static_cache.py)."""
    return hashlib.sha256((FONT_FILES / f"inter-{subset}.woff2").read_bytes()).hexdigest()[:10]


# Google Fonts css2 for Inter 300-800 (Chrome), 2026-12-11: subset -> unicode-range.
# Each subset is one variable file; Google declares one face per weight.
INTER_SUBSETS = {
    "cyrillic-ext": "U+0460-052F, U+1C80-1C8A, U+20B4, U+2DE0-2DFF, U+A640-A69F, U+FE2E-FE2F",
    "cyrillic": "U+0301, U+0400-045F, U+0490-0491, U+04B0-04B1, U+2116",
    "greek-ext": "U+1F00-1FFF",
    "greek": "U+0370-0377, U+037A-037F, U+0384-038A, U+038C, U+038E-03A1, U+03A3-03FF",
    "vietnamese": "U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169, U+01A0-01A1, U+01AF-01B0, U+0300-0301, "
                  "U+0303-0304, U+0308-0309, U+0323, U+0329, U+1EA0-1EF9, U+20AB",
    "latin-ext": "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, "
                 "U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C4, U+2113, U+2C60-2C7F, "
                 "U+A720-A7FF",
    "latin": "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, "
             "U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD",
}
WEIGHTS = (300, 400, 500, 600, 700, 800)
FAMILIES = ("Inter", "Montserrat", "Roboto")
FALLBACK_FAMILY = "Inter Fallback"
# Arial scaled to Inter v21 (unitsPerEm 2048, ascender 1984, descender -494, no line gap), the fontaine and
# capsize method: size-adjust makes Arial as wide as Inter, and the vertical overrides are Inter's metrics
# divided by it. size-adjust is the width ratio over the text the public pages show (canvas widths of every
# text node rendered in Inter on eight routes at 390 and 1440 px), per weight, because a generic prose
# sample was 1-2 % off for interface text and made a tight 600-weight label wrap. Arial Bold from 600 up.
INTER_ASCENT, INTER_DESCENT, INTER_UPM = 1984, 494, 2048
FALLBACK_FACES = (
    ("100 400", ("Arial", "ArialMT"), 1.0547),
    ("500", ("Arial", "ArialMT"), 1.0798),
    ("600", ("Arial Bold", "Arial-BoldMT"), 1.0064),
    ("700", ("Arial Bold", "Arial-BoldMT"), 1.0245),
    ("800 900", ("Arial Bold", "Arial-BoldMT"), 1.0457),
)
# Static stylesheets that public React pages link besides the generated ones; their font stacks get the
# fallback too (checked by tests/test_public_css_build.py, written in place by this script).
ROUTE_CSS = ("submit.css", "campaign.css", "campaign-v2.css", "pride.css", "public-guides.css")
GOOGLE_IMPORT = re.compile(r'@import url\("https://fonts\.googleapis\.com/[^"]+"\);\n?')
LOCAL_IMPORT = re.compile(r'^@import url\("([a-z0-9_-]+\.css)(?:\?[^"]*)?"\);\n?', re.M)


def fonts_css() -> str:
    lines = [
        "/* Self-hosted Inter for the public React pages; built by scripts/build_public_css.py, do not edit.",
        "   Same files, weights and unicode ranges as Google Fonts (Inter v21, SIL OFL 1.1, see fonts/inter/OFL.txt).",
        "   Montserrat and Roboto map to Inter here: the design system uses Inter only, and legacy rules shared",
        "   with the Flask pages still name those families. */",
    ]
    for family in FAMILIES:
        for subset, unicode_range in INTER_SUBSETS.items():
            for weight in WEIGHTS:
                lines.append(
                    f"@font-face{{font-family:'{family}';font-style:normal;font-weight:{weight};font-display:swap;"
                    f"src:url({FONT_DIR}/inter-{subset}.woff2?v={font_stamp(subset)}) format('woff2');"
                    f"unicode-range:{unicode_range}}}")
    lines.append("/* Metric-matched fallback used while Inter loads, so the swap barely moves text. Limited to the")
    lines.append("   characters Inter has, so the others (arrows, for example) keep the next family in the stack. */")
    inter_range = ",".join(dict.fromkeys(part.strip() for value in INTER_SUBSETS.values() for part in value.split(",")))
    for weights, sources, size_adjust in FALLBACK_FACES:
        src = ",".join(f'local("{name}")' for name in sources)
        overrides = (f"size-adjust:{size_adjust * 100:.2f}%;"
                     f"ascent-override:{INTER_ASCENT / INTER_UPM / size_adjust * 100:.2f}%;"
                     f"descent-override:{INTER_DESCENT / INTER_UPM / size_adjust * 100:.2f}%;line-gap-override:0%")
        lines.append(f"@font-face{{font-family:'{FALLBACK_FAMILY}';font-style:normal;font-weight:{weights};src:{src};"
                     f"{overrides};unicode-range:{inter_range}}}")
    return "\n".join(lines) + "\n"


def with_fallback(css: str) -> str:
    """Add the metric-matched fallback right after Inter (or a family mapped to it) in each font stack."""
    first = "|".join(FAMILIES)
    stack = re.compile(rf"(font-family\s*:\s*)(['\"]?(?:{first})['\"]?)(?!\s*,\s*'{FALLBACK_FAMILY}')(\s*[,;}}!])")
    return stack.sub(lambda m: f"{m.group(1)}{m.group(2)}, '{FALLBACK_FAMILY}'{m.group(3)}", css)


BOOTSTRAP = ROOT / "mielenosoitukset_fi" / "static" / "vendor" / "bootstrap" / "5.3.0" / "bootstrap.min.css"
BOOTSTRAP_SHA256 = "7f1d37f0d90b6385354c2ac10e2bb91563c46bd7a266ed351222ebcac8496c2a"  # as in upload_vendor_assets.py
# Markup the public React pages can contain comes from these sources.
TOKEN_SOURCES = [
    *(ROOT / "frontend" / "src").rglob("*.ts"),
    *(ROOT / "frontend" / "src").rglob("*.tsx"),
    ROOT / "frontend" / "render-api-docs.py",
    *(ROOT / "mielenosoitukset_fi" / "static" / "js" / name for name in ("consent.js", "matomo.js", "site_analytics.js")),
    # Libraries add their own class names at runtime (the date picker's weekdays, map controls); the React
    # pages bundle flatpickr 4.6.13 and load Leaflet and Cropper from static, so scan the same versions.
    ROOT / "mielenosoitukset_fi" / "static" / "vendor" / "flatpickr" / "4.6.13" / "flatpickr.min.js",
    ROOT / "mielenosoitukset_fi" / "static" / "leaflet" / "leaflet.js",
    ROOT / "mielenosoitukset_fi" / "static" / "vendor" / "cropperjs" / "2.1.0" / "cropper.esm.min.js",
]
GROUPS = ("@media", "@supports", "@container", "@layer")
FUNCTIONAL = re.compile(r":(?:not|is|where|has|-webkit-any|matches)\((?:[^()]|\([^()]*\))*\)")


def used_tokens() -> tuple[set[str], tuple[str, ...]]:
    """Every word in the sources, and the prefixes of classes built from parts."""
    tokens, prefixes = set(), set()
    for path in sorted(set(TOKEN_SOURCES)):
        text = path.read_text(encoding="utf-8")
        tokens.update(re.findall(r"[A-Za-z0-9_-]+", text))
        prefixes.update(re.findall(r"([A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*-)\$\{", text))
    return tokens, tuple(sorted(prefixes))


def _skip_string(css: str, i: int) -> int:
    quote = css[i]
    i += 1
    while css[i] != quote:
        i += 2 if css[i] == "\\" else 1
    return i


def strip_comments(css: str) -> str:
    out, i = [], 0
    while i < len(css):
        if css[i] in "\"'":
            end = _skip_string(css, i)
            out.append(css[i:end + 1])
            i = end + 1
        elif css.startswith("/*", i):
            i = css.index("*/", i + 2) + 2
        else:
            out.append(css[i])
            i += 1
    return "".join(out)


def parse(css: str, i: int = 0, nested: bool = False) -> tuple[list, int]:
    """Nodes: ("stmt", text), ("rule", prelude, body), ("group", prelude, children)."""
    nodes, start = [], i
    while i < len(css):
        char = css[i]
        if char in "\"'":
            i = _skip_string(css, i)
        elif char == ";" and css[start:i].strip().startswith("@"):
            nodes.append(("stmt", css[start:i].strip()))
            start = i + 1
        elif char == "{":
            prelude = css[start:i].strip()
            if prelude.split(" ")[0].split("(")[0] in GROUPS:
                children, i = parse(css, i + 1, nested=True)
                nodes.append(("group", prelude, children))
            else:
                depth, j = 1, i + 1
                while depth:
                    if css[j] in "\"'":
                        j = _skip_string(css, j)
                    elif css[j] == "{":
                        depth += 1
                    elif css[j] == "}":
                        depth -= 1
                    j += 1
                nodes.append(("rule", prelude, css[i + 1:j - 1].strip()))
                i = j - 1
            start = i + 1
        elif char == "}" and nested:
            return nodes, i
        i += 1
    return nodes, i


def split_selectors(prelude: str) -> list[str]:
    parts, depth, start = [], 0, 0
    for index, char in enumerate(prelude):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(prelude[start:index].strip())
            start = index + 1
    parts.append(prelude[start:].strip())
    return parts


def selector_used(selector: str, tokens: set[str], prefixes: tuple[str, ...]) -> bool:
    required = re.sub(r"\[[^\]]*\]", "", FUNCTIONAL.sub("", selector))
    return all(name in tokens or name.startswith(prefixes)
               for name in re.findall(r"[.#](-?[_a-zA-Z][\w-]*)", required))


def purge(nodes: list, tokens: set[str], prefixes: tuple[str, ...]) -> str:
    out = []
    for node in nodes:
        if node[0] == "stmt":
            if not node[1].startswith("@charset"):
                out.append(node[1] + ";")
        elif node[0] == "group":
            inner = purge(node[2], tokens, prefixes)
            if inner:
                out.append(f"{node[1]}{{{inner}}}")
        elif node[1].startswith("@"):
            out.append(f"{node[1]}{{{node[2]}}}")  # @keyframes, @font-face: kept whole
        else:
            kept = [s for s in split_selectors(node[1]) if selector_used(s, tokens, prefixes)]
            if kept:
                body = re.sub(r"\s*\n\s*", "", node[2])
                out.append(f"{','.join(kept)}{{{body}}}")
    return "\n".join(out)


def style_bundle() -> str:
    source = (CSS / "style.css").read_text(encoding="utf-8")
    source = GOOGLE_IMPORT.sub("", source)
    imported = [(CSS / match.group(1)).read_text(encoding="utf-8") for match in LOCAL_IMPORT.finditer(source)]
    bundle = "\n".join(imported) + "\n" + LOCAL_IMPORT.sub("", source)
    if "@import" in strip_comments(bundle):
        raise SystemExit("Nested or unknown @import; extend scripts/build_public_css.py")
    return bundle


def base_css() -> str:
    tokens, prefixes = used_tokens()
    raw = BOOTSTRAP.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BOOTSTRAP_SHA256:
        raise SystemExit(f"{BOOTSTRAP} does not match the pinned Bootstrap 5.3.0 SHA-256")
    bootstrap = raw.decode("utf-8")
    header = ("/* Base styles for the public React pages; built by scripts/build_public_css.py, do not edit.\n"
              "   1. style.css and its local imports, without Google Fonts. 2. Bootstrap v5.3.0\n"
              "   (https://getbootstrap.com/, Copyright 2011-2023 The Bootstrap Authors, MIT License).\n"
              "   Both purged to rules the React pages can match. */\n")
    style = purge(parse(strip_comments(style_bundle()))[0], tokens, prefixes)
    vendor = purge(parse(strip_comments(bootstrap))[0], tokens, prefixes)
    return with_fallback(header + style + "\n" + vendor + "\n")


SHELL_SOURCES = ("home.css", "product-tokens.css", "user-workspace.css", "public-header.css", "flash.css",
                 "public_hero.css")


def shell_css() -> str:
    tokens, prefixes = used_tokens()
    header = ("/* Shared shell styles for the public React pages; built by scripts/build_public_css.py, do not edit.\n"
              f"   Sources, in cascade order: {', '.join(SHELL_SOURCES)}; purged to rules the React pages can match. */\n")
    parts = [purge(parse(strip_comments((CSS / name).read_text(encoding="utf-8")))[0], tokens, prefixes)
             for name in SHELL_SOURCES]
    return with_fallback(header + "\n".join(part for part in parts if part) + "\n")


def not_found_tokens() -> set[str]:
    """Class and id names in the 404 document's markup (notFoundDocument in render.tsx)."""
    render = RENDER.read_text(encoding="utf-8")
    markup = render[render.index("function notFoundDocument"):]
    markup = markup[:markup.index("\n}\n")]
    names = set()
    for attribute in re.findall(r'(?:class|id)="([^"$]*)"', markup):
        names.update(attribute.split())
    return names


def error_css() -> str:
    """style.css for the 404 page: no Bootstrap and no Google Fonts.

    The 404 page never loaded Bootstrap, so public-base.css (which ends with
    Bootstrap's reboot) would change its heading, spacing and link colours.
    This keeps style.css and its local imports, purged to the 404 markup; the
    fonts come from public-fonts.css.
    """
    header = ("/* Styles for the public 404 page; built by scripts/build_public_css.py, do not edit.\n"
              "   style.css and its local imports, without Google Fonts, purged to the 404 markup. */\n")
    style = purge(parse(strip_comments(style_bundle()))[0], not_found_tokens(), ())
    return with_fallback(header + style + "\n")


OUTPUTS = {"public-fonts.css": fonts_css, "public-base.css": base_css, "public-shell.css": shell_css,
           "public-error.css": error_css}
RENDER = ROOT / "frontend" / "src" / "app" / "render.tsx"


def stamp(css: str) -> str:
    return hashlib.sha256(css.encode("utf-8")).hexdigest()[:10]


def stamp_head(render: str, built: dict[str, str]) -> str:
    """Point every link to these stylesheets at their current content.

    A file may be linked more than once (the 404 page, or a route that adds a
    stylesheet in two branches); every link gets the same version.
    """
    for name, css in built.items():
        pattern = re.compile(rf'(href="/static/css/{re.escape(name)})\?v=[^"]*"')
        if not pattern.findall(render):
            raise SystemExit(f"Expected a versioned link to {name} in {RENDER}")
        render = pattern.sub(rf'\g<1>?v={stamp(css)}"', render)
    return render


def main() -> int:
    built = {name: build() for name, build in OUTPUTS.items()}
    for name, css in built.items():
        (CSS / name).write_text(css, encoding="utf-8")
        print(f"wrote {name}")
    for name in ROUTE_CSS:
        path = CSS / name
        source = path.read_text(encoding="utf-8")
        if (updated := with_fallback(source)) != source:
            path.write_text(updated, encoding="utf-8")
            print(f"added the fallback to {name}")
    # The route stylesheets are edited in place above, so their links need a new version too.
    route = {name: (CSS / name).read_text(encoding="utf-8") for name in ROUTE_CSS}
    RENDER.write_text(stamp_head(RENDER.read_text(encoding="utf-8"), {**built, **route}), encoding="utf-8")
    print(f"stamped {RENDER.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
