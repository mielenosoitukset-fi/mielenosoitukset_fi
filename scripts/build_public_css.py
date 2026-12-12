#!/usr/bin/env python3
"""Build the stylesheets that only the public React host loads.

`static/css/style.css` is shared with the Flask pages. It `@import`s four local
files and Google Fonts twice, so a public page discovered its fonts three
requests deep and from a third party. This script writes, for the React host:

- `static/css/public-fonts.css`: self-hosted Inter, with Google's own files,
  weights and unicode ranges, so text renders exactly as before. The design
  system uses Inter only; legacy rules that still name Montserrat or Roboto
  resolve to the same Inter files on these pages.
- `static/css/public-base.css`: `style.css` with its local imports inlined in
  cascade order and the Google Fonts imports removed.

Flask templates keep `style.css` and Google Fonts unchanged.
`tests/test_public_css_build.py` fails when the output is stale.

Usage: python scripts/build_public_css.py
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = ROOT / "mielenosoitukset_fi" / "static" / "css"
FONT_DIR = "/static/fonts/inter"
FONT_VERSION = "v21"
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
                    f"src:url({FONT_DIR}/inter-{subset}.woff2?{FONT_VERSION}) format('woff2');"
                    f"unicode-range:{unicode_range}}}")
    return "\n".join(lines) + "\n"


def base_css() -> str:
    source = (CSS / "style.css").read_text(encoding="utf-8")
    source = GOOGLE_IMPORT.sub("", source)
    imported = []
    for match in LOCAL_IMPORT.finditer(source):
        name = match.group(1)
        imported.append(f"/* {name} */\n" + (CSS / name).read_text(encoding="utf-8").strip() + "\n")
    body = LOCAL_IMPORT.sub("", source).strip() + "\n"
    if "@import" in "".join(imported) + re.sub(r"/\*.*?\*/", "", body, flags=re.S):
        raise SystemExit("Nested or unknown @import; extend scripts/build_public_css.py")
    header = ("/* style.css for the public React pages with its local imports inlined and no Google Fonts;\n"
              "   built by scripts/build_public_css.py from style.css and its imports, do not edit. */\n")
    return header + "".join(imported) + "/* style.css */\n" + body


OUTPUTS = {"public-fonts.css": fonts_css, "public-base.css": base_css}


def main() -> int:
    for name, build in OUTPUTS.items():
        (CSS / name).write_text(build(), encoding="utf-8")
        print(f"wrote {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
