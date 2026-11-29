"""Admin log API and Matomo live feed accept only bounded, well-formed paging values."""

from datetime import datetime
from unittest.mock import patch


def test_logs_api_uses_page_size_allowlist_and_survives_junk(admin_client, db):
    db.admin_logs.insert_many(
        [
            {
                "timestamp": datetime.utcnow(),
                "event": "bounds_test",
                "request": {"method": "GET", "path": f"/admin/bounds-{i}"},
            }
            for i in range(25)
        ]
    )
    junk = admin_client.get("/admin/api/logs?page=abc&per_page=xyz&q=bounds-")
    assert junk.status_code == 200
    assert junk.get_json()["per_page"] == 20
    assert junk.get_json()["page"] == 1
    assert len(junk.get_json()["logs"]) == 20

    huge = admin_client.get("/admin/api/logs?per_page=100000&q=bounds-").get_json()
    assert huge["per_page"] == 20

    second = admin_client.get("/admin/api/logs?q=bounds-&page=2&per_page=20").get_json()
    assert len(second["logs"]) == 5
    assert second["total_pages"] == 2


def test_matomo_live_limit_is_clamped(admin_client):
    import importlib

    admin_bp = importlib.import_module("mielenosoitukset_fi.admin.admin_bp")

    assert admin_bp._bounded_int("abc", default=5, low=1, high=50) == 5
    assert admin_bp._bounded_int(None, default=5, low=1, high=50) == 5
    assert admin_bp._bounded_int("99999", default=5, low=1, high=50) == 50
    assert admin_bp._bounded_int("-3", default=5, low=1, high=50) == 1
    assert admin_bp._bounded_int("7", default=5, low=1, high=50) == 7
