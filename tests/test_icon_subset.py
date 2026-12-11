"""The public pages load a Font Awesome subset; it must cover every icon the code uses."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUBSET = ROOT / "mielenosoitukset_fi" / "static" / "fa-subset"


def _builder():
    spec = importlib.util.spec_from_file_location("build_icon_subset", ROOT / "scripts" / "build_icon_subset.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_subset_covers_every_icon_the_react_code_uses():
    builder = _builder()
    full = builder.icon_rules((builder.FA / "css" / "all.css").read_text(encoding="utf-8"))
    subset = builder.icon_rules((SUBSET / "fa-subset.css").read_text(encoding="utf-8"))
    missing = sorted(builder.used_icons(set(full)) - set(subset))
    assert not missing, f"Run scripts/build_icon_subset.py; the subset lacks: {missing}"
    for name in subset:
        assert subset[name] == full[name]


def test_subset_fonts_exist_and_stay_small():
    css = (SUBSET / "fa-subset.css").read_text(encoding="utf-8")
    for font in ("fa-solid-900", "fa-regular-400", "fa-brands-400"):
        assert f'url("{font}.woff2' in css
        assert (SUBSET / f"{font}.woff2").stat().st_size < 40_000
    assert "../webfonts/" not in css and "Font Awesome 5" not in css


def test_public_head_loads_the_subset_not_the_full_set():
    render = (ROOT / "frontend" / "src" / "app" / "render.tsx").read_text(encoding="utf-8")
    head = render[render.index("function headMarkup"):render.index("function notFoundDocument")]
    assert "/static/fa-subset/fa-subset.css" in head
    assert "/static/fa/css/all.css" not in head


def test_icon_font_is_not_preloaded():
    """A font preload competes with the render-blocking CSS on slow links.

    Lab (mobile, 1.6 Mbit/s): preloading the 12 KB solid subset delayed first
    paint by about 50 ms and did not make the icons arrive sooner.
    """
    render = (ROOT / "frontend" / "src" / "app" / "render.tsx").read_text(encoding="utf-8")
    head = render[render.index("function headMarkup"):render.index("function notFoundDocument")]
    assert 'as="font"' not in head


def test_subset_files_carry_content_stamps():
    """fa-subset.css and its fonts change version when the build changes them, not by hand."""
    builder = _builder()
    css = (SUBSET / "fa-subset.css").read_text(encoding="utf-8")
    for font in ("fa-solid-900", "fa-regular-400", "fa-brands-400"):
        stamp = builder.stamp((SUBSET / f"{font}.woff2").read_bytes())
        assert f'url("{font}.woff2?v={stamp}")' in css, f"{font} stamp is stale: run scripts/build_icon_subset.py"
    render = (ROOT / "frontend" / "src" / "app" / "render.tsx").read_text(encoding="utf-8")
    assert f'href="/static/fa-subset/fa-subset.css?v={builder.stamp(css.encode("utf-8"))}"' in render, (
        "fa-subset.css stamp is stale: run scripts/build_icon_subset.py")
