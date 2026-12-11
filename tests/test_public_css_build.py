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
    assert len(faces) == 2
    for face in faces:
        assert "url(" not in face and "local(" in face and "size-adjust" in face
    shell = (STATIC / "css" / "public-shell.css").read_text(encoding="utf-8")
    assert "font-family: Inter, 'Inter Fallback', " in shell
