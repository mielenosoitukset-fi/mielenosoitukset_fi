"""VELOCITY: /static files get long caching only when it is safe."""
from __future__ import annotations

import hashlib

from flask import Flask
import pytest

from mielenosoitukset_fi.utils.static_cache import IMMUTABLE, SHORT, init_static_cache


@pytest.fixture
def client(tmp_path):
    (tmp_path / "css").mkdir()
    (tmp_path / "css" / "site.css").write_bytes(b"body{color:red}")
    (tmp_path / "frontend" / "assets").mkdir(parents=True)
    (tmp_path / "frontend" / "assets" / "app-1a2b3c.js").write_bytes(b"console.log(1)")
    app = Flask(__name__, static_folder=str(tmp_path), static_url_path="/static")
    init_static_cache(app)

    @app.route("/page")
    def page():
        return "page"

    return app.test_client(), tmp_path


def _stamp(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:10]


def test_matching_stamp_is_kept_for_a_year(client):
    test_client, _ = client
    response = test_client.get(f"/static/css/site.css?v={_stamp(b'body{color:red}')}")
    assert response.headers["Cache-Control"] == IMMUTABLE


def test_stale_or_wrong_stamp_is_never_kept(client):
    test_client, root = client
    old = _stamp(b"body{color:red}")
    (root / "css" / "site.css").write_bytes(b"body{color:blue}")
    response = test_client.get(f"/static/css/site.css?v={old}")
    assert response.headers["Cache-Control"] == "no-cache"
    response = test_client.get("/static/css/site.css?v=0000000000")
    assert response.headers["Cache-Control"] == "no-cache"
    response = test_client.get(f"/static/css/site.css?v={_stamp(b'body{color:blue}')}")
    assert response.headers["Cache-Control"] == IMMUTABLE


def test_vite_assets_are_kept_for_a_year(client):
    test_client, _ = client
    assert test_client.get("/static/frontend/assets/app-1a2b3c.js").headers["Cache-Control"] == IMMUTABLE


def test_unversioned_files_revalidate_in_the_background(client):
    test_client, _ = client
    assert test_client.get("/static/css/site.css").headers["Cache-Control"] == SHORT


def test_not_modified_answers_keep_the_policy(client):
    test_client, _ = client
    first = test_client.get("/static/css/site.css")
    again = test_client.get("/static/css/site.css", headers={"If-None-Match": first.headers["ETag"]})
    assert again.status_code == 304
    assert again.headers["Cache-Control"] == SHORT


def test_other_responses_are_untouched(client):
    test_client, _ = client
    assert "immutable" not in test_client.get("/page").headers.get("Cache-Control", "")
    assert test_client.get("/static/missing.css").status_code == 404
    assert test_client.get("/static/../app.py").status_code == 404


def test_the_real_app_keeps_stamped_public_css_for_a_year(app):
    """The stamps the build wrote into the React shell match the files Flask serves."""
    import re
    from pathlib import Path

    render = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "app" / "render.tsx").read_text()
    stamped = re.findall(r'href="(/static/css/public-base\.css\?v=[0-9a-f]{10})"', render)
    assert stamped
    response = app.test_client().get(stamped[0])
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == IMMUTABLE


def test_hand_written_date_stamps_get_the_short_policy(client):
    """A non-hash stamp such as ?v=20261113-1 cannot be checked, so it revalidates in the background."""
    test_client, _ = client
    assert test_client.get("/static/css/site.css?v=20261113-1").headers["Cache-Control"] == SHORT


def test_the_real_app_keeps_every_public_font_for_a_year(app):
    """Font URLs in public-fonts.css carry content stamps, so browsers never recheck them."""
    import re
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / "mielenosoitukset_fi" / "static" / "css" / "public-fonts.css").read_text()
    urls = sorted(set(re.findall(r"url\((/static/fonts/[^)]+\.woff2\?[^)]*)\)", css)))
    assert urls
    client = app.test_client()
    for url in urls:
        response = client.get(url)
        assert response.status_code == 200, url
        assert response.headers["Cache-Control"] == IMMUTABLE, url
