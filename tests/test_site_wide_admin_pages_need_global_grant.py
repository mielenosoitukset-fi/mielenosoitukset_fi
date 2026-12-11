"""Site-wide admin pages need a global grant.

``permission_required`` also accepts a right held through any organization
membership or a city grant. That suits pages about one organization, not these:
developer access requests, organization creation, the campaign sign-up lists,
background jobs and the board clearance audit cover the whole site.
"""

from bson import ObjectId
import pytest

from mielenosoitukset_fi.users.models import User
from mielenosoitukset_fi.utils.wrappers import has_global_permission
from tests.conftest import ALL_PERMISSIONS, _client_for_user, _user_doc

CAMPAIGN_CSRF = "site-wide-grant-test-token"

# (id, permission, method, url, request kwargs, status when allowed)
# The POST routes and the legacy audit page answer with a redirect when allowed.
# No request below creates an organization, deletes a row or runs a job: the
# organization form is empty, the delete reason is blank and the job manager is stubbed.
SITE_WIDE_ROUTES = [
    ("developer-requests", "EDIT_USER", "GET", "/admin/developer/requests", {}, 200),
    ("developer-user-apps", "EDIT_USER", "GET", "/admin/developer/user/{user_id}/apps", {}, 200),
    ("organization-create", "CREATE_ORGANIZATION", "GET", "/admin/organization/create", {}, 200),
    ("organization-api-new", "CREATE_ORGANIZATION", "POST", "/admin/organization/api/new",
     {"json": {"email": ""}}, 200),
    ("campaign-index", "KAMPANJA", "GET", "/admin/kampanja/", {}, 200),
    ("campaign-signups", "KAMPANJA", "GET", "/admin/kampanja/ilmoittautumiset", {}, 200),
    ("campaign-signups-csv", "KAMPANJA", "GET", "/admin/kampanja/ilmoittautumiset/pride.csv", {}, 200),
    ("campaign-delete-confirm", "KAMPANJA", "GET",
     "/admin/kampanja/ilmoittautumiset/pride/{pride_row}/poista", {}, 200),
    ("campaign-delete", "KAMPANJA", "POST",
     "/admin/kampanja/ilmoittautumiset/pride/{pride_row}/poista",
     {"data": {"csrf_token": CAMPAIGN_CSRF, "reason": " "}}, 303),
    ("jobs", "VIEW_BACKGROUND_JOBS", "GET", "/admin/background-jobs", {}, 200),
    ("job-detail", "VIEW_BACKGROUND_JOBS", "GET", "/admin/background-jobs/prep", {}, 200),
    ("job-run", "MANAGE_BACKGROUND_JOBS", "POST", "/admin/background-jobs/prep/run", {}, 302),
    ("job-toggle", "MANAGE_BACKGROUND_JOBS", "POST", "/admin/background-jobs/prep/toggle",
     {"data": {"enabled": "1"}}, 302),
    ("job-schedule", "MANAGE_BACKGROUND_JOBS", "POST", "/admin/background-jobs/prep/schedule",
     {"data": {"interval_value": "15", "interval_unit": "minutes"}}, 302),
    ("clearance-audit-json", "VIEW_CLEARANCE_AUDIT", "GET", "/board/audit/logs", {}, 200),
    ("clearance-audit-legacy-ui", "VIEW_CLEARANCE_AUDIT", "GET", "/board/audit/ui", {}, 302),
    ("clearance-audit", "VIEW_CLEARANCE_AUDIT", "GET", "/admin/governance/audit", {}, 200),
]

ROUTE_PARAMS = [pytest.param(*route[1:], id=route[0]) for route in SITE_WIDE_ROUTES]


@pytest.fixture
def site(app, db, seeded_data, monkeypatch):
    """Seed one sign-up row and keep job controls from running or changing anything."""
    pride_row = db.pride_banner_volunteers.insert_one({
        "email": "carrier@example.test", "name": "Carrier", "city": "Turku",
        "pride": "Turku Pride", "status": "confirmed",
    }).inserted_id
    job_manager = app.extensions["job_manager"]
    job_manager._ensure_job_documents()
    calls = []
    for name in ("run_job_now", "set_job_enabled", "update_interval"):
        monkeypatch.setattr(
            job_manager, name, lambda *args, _name=name, **kwargs: calls.append(_name)
        )
    return {"pride_row": str(pride_row), "user_id": str(seeded_data["user_id"]), "job_calls": calls}


def _request(app, user_id, site, method, url, kwargs):
    client = _client_for_user(app, user_id)
    with client.session_transaction() as session:
        session["campaign_publication_csrf"] = CAMPAIGN_CSRF
    return client.open(url.format(**site), method=method, **kwargs)


def _seeded_admin_without_global_grant(db, seeded_data, permission):
    """The seeded admin minus the global grant; its owner membership keeps the permission."""
    db.users.update_one(
        {"_id": seeded_data["admin_id"]},
        {"$set": {"global_admin": False,
                  "global_permissions": [name for name in ALL_PERMISSIONS
                                         if name != permission]}},
    )
    return seeded_data["admin_id"]


def _organization_owner(db, seeded_data, permission):
    """A plain account that owns an organization whose membership lists the permission."""
    user_id = ObjectId()
    db.users.insert_one(_user_doc(
        f"org-owner-{str(user_id)[-6:]}", f"org-owner-{str(user_id)[-6:]}@example.test",
        "OwnerPass1!", _id=user_id,
    ))
    db.memberships.insert_one({
        "_id": ObjectId(),
        "user_id": user_id,
        "organization_id": seeded_data["org_id"],
        "role": "owner",
        "permissions": ["VIEW_ORGANIZATION", "EDIT_ORGANIZATION", permission],
    })
    return user_id


def _city_scoped_holder(db, seeded_data, permission):
    """An account that holds the permission through a city scope grant only."""
    user_id = ObjectId()
    db.users.insert_one(_user_doc(
        f"city-holder-{str(user_id)[-6:]}", f"city-holder-{str(user_id)[-6:]}@example.test",
        "CityPass1!", _id=user_id, role="city_admin",
    ))
    db.admin_scope_grants.insert_one({
        "user_id": user_id,
        "scope_type": "city",
        "scope_keys": ["helsinki"],
        "role": "city_reviewer",
        "permissions": ["LIST_DEMOS", "VIEW_DEMO", permission],
    })
    return user_id


def _global_grant_holder(db, permission):
    """An admin whose only right here is the global grant, with no memberships."""
    user_id = ObjectId()
    db.users.insert_one(_user_doc(
        f"global-{str(user_id)[-6:]}", f"global-{str(user_id)[-6:]}@example.test",
        "GlobalPass1!", _id=user_id, role="admin", global_permissions=[permission],
    ))
    return user_id


@pytest.mark.parametrize(
    "make_account",
    [_seeded_admin_without_global_grant, _organization_owner, _city_scoped_holder],
    ids=["admin-with-owner-membership", "organization-owner", "city-scoped"],
)
@pytest.mark.parametrize("permission,method,url,kwargs,allowed_status", ROUTE_PARAMS)
def test_site_wide_pages_refuse_a_non_global_right(
    app, db, seeded_data, site, make_account, permission, method, url, kwargs, allowed_status
):
    user_id = make_account(db, seeded_data, permission)
    with app.app_context():
        user = User.from_OID(user_id)
        # The old check let these accounts in: they hold the permission
        # somewhere and may enter the admin panel, but not as a global grant.
        assert user.has_admin_access()
        assert user.has_permission(permission) or user.scoped_city_keys_for(permission)
        assert not has_global_permission(user, permission)

    response = _request(app, user_id, site, method, url, kwargs)

    assert response.status_code == 403
    assert site["job_calls"] == []


@pytest.mark.parametrize("permission,method,url,kwargs,allowed_status", ROUTE_PARAMS)
def test_site_wide_pages_open_for_a_global_grant(
    app, db, site, permission, method, url, kwargs, allowed_status
):
    user_id = _global_grant_holder(db, permission)
    with app.app_context():
        user = User.from_OID(user_id)
        assert not user.has_full_permissions()
        assert not user.memberships

    response = _request(app, user_id, site, method, url, kwargs)

    assert response.status_code == allowed_status


@pytest.mark.parametrize("permission,method,url,kwargs,allowed_status", ROUTE_PARAMS)
def test_site_wide_pages_open_for_a_global_admin(
    app, seeded_data, site, permission, method, url, kwargs, allowed_status
):
    response = _request(app, seeded_data["admin_id"], site, method, url, kwargs)

    assert response.status_code == allowed_status

