"""The public React head loads first-party CSS and fonts built from the shared stylesheets."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mielenosoitukset_fi" / "static"


def _builder():
    spec = importlib.util.spec_from_file_location("build_public_css", ROOT / "scripts" / "build_public_css.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _head():
    render = (ROOT / "frontend" / "src" / "app" / "render.tsx").read_text(encoding="utf-8")
    return render[render.index("function headMarkup"):render.index("function notFoundDocument")]


def test_generated_public_css_is_current():
    builder = _builder()
    for name, build in builder.OUTPUTS.items():
        assert (STATIC / "css" / name).read_text(encoding="utf-8") == build(), (
            f"{name} is stale: run python scripts/build_public_css.py")


def test_public_fonts_are_self_hosted_and_present():
    css = (STATIC / "css" / "public-fonts.css").read_text(encoding="utf-8")
    assert "googleapis" not in css and "gstatic" not in css
    for path in set(re.findall(r"url\((/static/[^)?]+)", css)):
        assert (ROOT / "mielenosoitukset_fi" / path.removeprefix("/")).is_file(), path
    base = (STATIC / "css" / "public-base.css").read_text(encoding="utf-8")
    assert "@import" not in re.sub(r"/\*.*?\*/", "", base, flags=re.S)


def test_public_head_makes_no_third_party_font_requests():
    head = _head()
    assert "fonts.googleapis.com" not in head and "fonts.gstatic.com" not in head
    assert "/static/css/public-fonts.css" in head and "/static/css/public-base.css" in head
    assert "/static/css/style.css" not in head
    # No font preload: on a slow link it competes with the render-blocking CSS and
    # delayed first paint by about 230 ms in the lab, without the font arriving sooner.
    assert 'as="font"' not in head


def test_public_base_bundles_the_pinned_bootstrap_instead_of_the_cdn_copy():
    import hashlib

    builder = _builder()
    assert hashlib.sha256(builder.BOOTSTRAP.read_bytes()).hexdigest() == builder.BOOTSTRAP_SHA256
    upload = (ROOT / "scripts" / "upload_vendor_assets.py").read_text(encoding="utf-8")
    assert builder.BOOTSTRAP_SHA256 in upload
    head = _head()
    assert "vendor/bootstrap/" not in head
    assert '<link rel="stylesheet" href="/static/css/public-base.css' in head


def test_public_head_loads_one_shell_bundle_with_content_stamps():
    builder = _builder()
    head = _head()
    for name in builder.SHELL_SOURCES:
        assert f"/static/css/{name}" not in head, name
    for name, build in builder.OUTPUTS.items():
        if name == "public-error.css":
            continue  # the 404 page's stylesheet, checked in test_not_found_page_has_no_google_fonts_and_no_bootstrap
        assert f'href="/static/css/{name}?v={builder.stamp(build())}"' in head, (
            f"{name} stamp is stale: run python scripts/build_public_css.py")
    order = [head.index(f"/static/css/{name}") for name in ("public-base.css", "public-fonts.css", "public-shell.css")]
    assert order == sorted(order) and head.index("/static/fa-subset/fa-subset.css") < order[2]


def test_purge_keeps_rules_for_classes_libraries_add_at_runtime():
    # flatpickr builds the date picker's markup itself; user-workspace.css styles it.
    shell = (STATIC / "css" / "public-shell.css").read_text(encoding="utf-8")
    assert ".flatpickr-weekday" in shell and ".numInputWrapper" in shell


def test_inter_has_a_local_metric_matched_fallback():
    fonts = (STATIC / "css" / "public-fonts.css").read_text(encoding="utf-8")
    faces = re.findall(r"@font-face\{font-family:'Inter Fallback';[^}]*\}", fonts)
    assert len(faces) == 5
    for face in faces:
        assert "url(" not in face and "local(" in face and "size-adjust" in face
        # Only the characters Inter has: the arrows and other symbols keep the next family in the stack.
        assert "unicode-range:U+" in face and "U+2192" not in face
    shell = (STATIC / "css" / "public-shell.css").read_text(encoding="utf-8")
    assert "font-family: Inter, 'Inter Fallback', " in shell


def test_route_stylesheets_put_the_fallback_after_inter_families():
    build = _builder()
    stack = re.compile(r"font-family\s*:\s*['\"]?(?:Inter|Montserrat|Roboto)['\"]?\s*(,\s*[^;}]*)?[;}]")
    for name in build.ROUTE_CSS:
        css = (STATIC / "css" / name).read_text(encoding="utf-8")
        for match in stack.finditer(css):
            assert (match.group(1) or "").lstrip(", ").startswith("'Inter Fallback'"), (name, match.group(0))


def test_route_stylesheet_links_carry_content_stamps():
    """The build edits these files in place, so every link to them must change version with them."""
    build = _builder()
    render = (ROOT / "frontend" / "src" / "app" / "render.tsx").read_text(encoding="utf-8")
    for name in build.ROUTE_CSS:
        links = re.findall(rf'href="/static/css/{re.escape(name)}\?v=([^"]*)"', render)
        expected = build.stamp((STATIC / "css" / name).read_text(encoding="utf-8"))
        assert links and set(links) == {expected}, (
            f"{name} links are not stamped with its content: run python scripts/build_public_css.py")


def test_not_found_page_has_no_google_fonts_and_no_bootstrap():
    """style.css @imports Google Fonts, and public-base.css ends with Bootstrap's reboot, which the 404 page
    never had (it would change the heading, spacing and link colours). The page links the self-hosted fonts
    and public-error.css: style.css without Google Fonts or Bootstrap, purged to the 404 markup."""
    build = _builder()
    render = (ROOT / "frontend" / "src" / "app" / "render.tsx").read_text(encoding="utf-8")
    page = render[render.index("function notFoundDocument"):]
    page = page[:page.index("</head>")]
    assert "/static/css/style.css" not in page and "fonts.googleapis.com" not in page
    assert "public-base.css" not in page
    for name in ("public-fonts.css", "public-error.css"):
        assert f'href="/static/css/{name}?v={build.stamp(build.OUTPUTS[name]())}"' in page
    error = (STATIC / "css" / "public-error.css").read_text(encoding="utf-8")
    assert "@import" not in error and "--bs-" not in error and ".container-main-content" in error


def test_cdn2_preconnect_has_no_crossorigin():
    """Keep the cdn2 preconnect plain (no crossorigin attribute).

    Chrome keeps credentialed and anonymous connections in separate pools, and a
    preconnect only helps requests in its own pool. What cdn2 serves early is
    no-cors: the listing and detail pictures (often the LCP element) and the
    guide videos (<video> without crossorigin, GuideVideos.tsx). The only CORS
    fetch is the deferred web-vitals script, which is not on the critical path.
    """
    head = _head()
    preconnects = re.findall(r'<link rel="preconnect" href="https://cdn2\.mielenosoitukset\.fi"[^>]*>', head)
    assert preconnects == ['<link rel="preconnect" href="https://cdn2.mielenosoitukset.fi">']
