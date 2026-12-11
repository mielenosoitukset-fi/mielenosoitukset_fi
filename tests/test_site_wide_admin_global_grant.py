"""Site-wide analytics and log pages need a global grant.

An organization membership's analytics right covers that organization's own
demonstrations (``/admin/stats``). It must not open the pages that read the
whole site's counters or logs, and neither may a city-scoped grant.
"""

from bson import ObjectId
import pytest

from mielenosoitukset_fi.users.models import User
from mielenosoitukset_fi.utils.wrappers import has_global_permission
from tests.conftest import ALL_PERMISSIONS, _client_for_user, _user_doc

SITE_WIDE_ROUTES = [
    ("VIEW_ANALYTICS", "/admin/analytics/"),
    ("VIEW_ANALYTICS", "/admin/api/demos/nousussa"),
    ("VIEW_ANALYTICS", "/admin/api/stats/matomo-live"),
    ("VIEW_ANALYTICS", "/admin/analytics/overall_24h"),
    ("VIEW_ANALYTICS", "/admin/api/analytics/overall_24h"),
    ("VIEW_LOGS", "/admin/logs"),
    ("VIEW_LOGS", "/admin/api/logs"),
    ("VIEW_LOGS", "/admin/demo/submission_errors"),
]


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


def _city_scoped_viewer(db, seeded_data, permission):
    """An account that holds the permission through a city scope grant only."""
    user_id = ObjectId()
    db.users.insert_one(_user_doc(
        f"city-viewer-{str(user_id)[-6:]}", f"city-viewer-{str(user_id)[-6:]}@example.test",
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
    [_seeded_admin_without_global_grant, _organization_owner, _city_scoped_viewer],
    ids=["admin-with-owner-membership", "organization-owner", "city-scoped"],
)
@pytest.mark.parametrize("permission,url", SITE_WIDE_ROUTES)
def test_site_wide_pages_refuse_a_non_global_right(
    app, db, seeded_data, make_account, permission, url
):
    user_id = make_account(db, seeded_data, permission)
    with app.app_context():
        user = User.from_OID(user_id)
        # The old check let these accounts in: they hold the permission
        # somewhere and may enter the admin panel, but not as a global grant.
        assert user.has_admin_access()
        assert user.has_permission(permission) or user.scoped_city_keys_for(permission)
        assert not has_global_permission(user, permission)

    response = _client_for_user(app, user_id).get(url)

    assert response.status_code == 403


@pytest.mark.parametrize("permission,url", SITE_WIDE_ROUTES)
def test_site_wide_pages_open_for_a_global_grant(app, db, seeded_data, permission, url):
    user_id = _global_grant_holder(db, permission)
    with app.app_context():
        user = User.from_OID(user_id)
        assert not user.has_full_permissions()
        assert not user.memberships

    response = _client_for_user(app, user_id).get(url)

    assert response.status_code == 200


@pytest.mark.parametrize("permission,url", SITE_WIDE_ROUTES)
def test_site_wide_pages_open_for_a_global_admin(admin_client, permission, url):
    assert admin_client.get(url).status_code == 200


def test_organization_analytics_stay_open_for_a_membership_right(app, db, seeded_data):
    user_id = _organization_owner(db, seeded_data, "VIEW_ANALYTICS")
    client = _client_for_user(app, user_id)

    assert client.get("/admin/stats").status_code == 200
    assert client.get("/admin/api/stats/summary").status_code == 200
