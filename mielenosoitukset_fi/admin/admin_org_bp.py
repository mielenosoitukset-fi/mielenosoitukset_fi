"""
Changelog:
----------

v2.5.0:
- Removed gettext as it is not needed in create_organization.

v2.4.0:
- Added validation for organization fields.
- Added logging for organization creation.
- Modified code to use valid_email instead of deprecated is_valid_email.
- Admin action logging has been in use since V2.4.0, and it helps us keep track who did what.
"""

from mielenosoitukset_fi.utils.time_utils import utcnow
from datetime import datetime
from bson.objectid import ObjectId, InvalidId
from flask import Blueprint, abort, redirect, render_template, request, url_for, jsonify, Response, current_app, has_request_context
from flask_babel import gettext as _
from flask_login import current_user, login_required
from mielenosoitukset_fi.users.models import User
from mielenosoitukset_fi.utils.flashing import flash_message
from mielenosoitukset_fi.utils.mail_links import mail_url_for
from mielenosoitukset_fi.utils.validators import valid_email, normalize_email
from mielenosoitukset_fi.utils.wrappers import (
    admin_required,
    global_permission_required,
    permission_required,
)
from .utils import mongo, get_org_name as get_organization_name
from mielenosoitukset_fi.utils.classes import Organization, MemberShip

from typing import Optional, Tuple, Any, Dict
from bson import ObjectId  # if using pymongo
from werkzeug.utils import secure_filename
from mielenosoitukset_fi.utils.s3 import upload_image_fileobj
from urllib.parse import urlencode

# Create a Blueprint for admin organization management
admin_org_bp = Blueprint("admin_org", __name__, url_prefix="/admin/organization")

from .utils import AdminActParser, log_admin_action_V2, _ADMIN_TEMPLATE_FOLDER


def _json_safe(value):
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return type(value)(_json_safe(v) for v in value)
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _log_org_event(event: str, **details):
    payload = {
        "event": event,
        "module": "admin_org_bp",
    }
    if has_request_context():
        payload.update(
            {
                "path": request.path,
                "method": request.method,
                "endpoint": request.endpoint,
            }
        )
    actor_info = {"id": None, "username": None, "email": None}
    try:
        if current_user and not getattr(current_user, "is_anonymous", True):
            actor_id = (
                getattr(current_user, "id", None)
                or getattr(current_user, "_id", None)
                or (current_user.get_id() if hasattr(current_user, "get_id") else None)
            )
            actor_info = {
                "id": str(actor_id) if actor_id else None,
                "username": getattr(current_user, "username", None),
                "email": getattr(current_user, "email", None),
            }
    except Exception:
        pass
    payload["actor"] = actor_info
    if details:
        payload["details"] = _json_safe(details)
    try:
        log_admin_action_V2(payload)
    except Exception:
        logger.exception("Failed to log admin org event: %s", event)


def _normalized_suggestion_fields(suggestion):
    fields = suggestion.get("fields")
    if isinstance(fields, dict):
        return fields

    # Legacy suggestion documents stored edited values at the top level.
    legacy_fields = {}
    for key in ["name", "description", "website", "email", "logo", "social_media_links"]:
        value = suggestion.get(key)
        if value not in (None, "", []):
            legacy_fields[key] = value
    return legacy_fields


def _validated_org_action_input(*id_fields, email_required=False):
    """Validate API shape before identifiers or addresses reach DB operations."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        _log_org_event("organization_action_invalid_input", reason="json_object_required")
        return None, (jsonify({"status": "error", "error": _("Virheellinen pyyntö.")}), 400)
    data = dict(data)
    for field in id_fields:
        value = data.get(field)
        if not isinstance(value, str) or not ObjectId.is_valid(value):
            _log_org_event("organization_action_invalid_input", reason="invalid_id", field=field)
            return None, (jsonify({"status": "error", "error": _("Virheellinen pyyntö.")}), 400)
    if email_required:
        value = data.get("email")
        if not isinstance(value, str) or len(value) > 254 or not valid_email(value.strip()):
            _log_org_event("organization_action_invalid_input", reason="invalid_email")
            return None, (jsonify({"status": "error", "error": _("Virheellinen pyyntö.")}), 400)
        data["email"] = normalize_email(value)
    return data, None


def _invite_matches_email(invite, email):
    """Match canonical addresses while preserving legacy invitation formats."""
    address = invite.get("email") if isinstance(invite, dict) else invite
    return isinstance(address, str) and normalize_email(address) == email


@admin_org_bp.before_request
def log_request_info():
    """Log request information before handling it."""
    log_admin_action_V2(
        AdminActParser().log_request_info(request.__dict__, current_user)
    )


from mielenosoitukset_fi.emailer.EmailSender import EmailSender
from mielenosoitukset_fi.utils import invite_tokens
from mielenosoitukset_fi.utils.flashing import flash_message
from mielenosoitukset_fi.utils.logger import logger

email_sender = EmailSender()


def _has_explicit_organization_permission(user, permission: str, org_id=None) -> bool:
    """Check organization permission without city-admin implied grants."""
    if user.has_full_permissions():
        return True
    if permission in getattr(user, "global_permissions", []):
        return True
    if org_id is None:
        return any(permission in membership.permissions for membership in user.memberships)
    membership = user.membership_for(org_id)
    return bool(membership and permission in membership.permissions)


def _is_limited_city_admin(user) -> bool:
    if user.has_full_permissions() or user.has_site_wide_admin_reach():
        return False
    return user.has_city_admin_scope_grants()


def _can_verify_organization(user, org_id) -> bool:
    if _is_limited_city_admin(user):
        return False
    return _has_explicit_organization_permission(user, "EDIT_ORGANIZATION", org_id)


def _safe_oid(value):
    try:
        return ObjectId(str(value))
    except Exception:
        return None


def _can_edit_organization(user, organization) -> bool:
    """City-admins may not edit verified organizations on implied grants.

    Global admins and org members/owners with explicit EDIT_ORGANIZATION
    permissions (via membership or global_permissions) can still edit
    verified organizations.
    """
    org_id = (
        organization.get("_id")
        if isinstance(organization, dict)
        else getattr(organization, "_id", None)
    )
    if org_id is None:
        return False
    from mielenosoitukset_fi.utils.system_teams import protected_organization
    if protected_organization(org_id):
        return False
    if not _is_limited_city_admin(user):
        return _has_explicit_organization_permission(user, "EDIT_ORGANIZATION", org_id)
    verified = (
        organization.get("verified", False)
        if isinstance(organization, dict)
        else getattr(organization, "verified", False)
    )
    if not verified:
        return True
    org_id = (
        organization.get("_id")
        if isinstance(organization, dict)
        else getattr(organization, "_id", None)
    )
    return _has_explicit_organization_permission(user, "EDIT_ORGANIZATION", org_id)


def _can_invite_to_organization(user, organization) -> bool:
    """Disallow city-admin-derived invitations to verified organizations."""
    verified = (
        organization.get("verified", False)
        if isinstance(organization, dict)
        else getattr(organization, "verified", False)
    )
    org_id = (
        organization.get("_id")
        if isinstance(organization, dict)
        else getattr(organization, "_id", None)
    )
    if not user.has_permission("INVITE_TO_ORGANIZATION", org_id):
        return False
    if not verified:
        return True
    if _is_limited_city_admin(user):
        return False
    return _has_explicit_organization_permission(
        user,
        "INVITE_TO_ORGANIZATION",
        org_id,
    )


def _can_grant_organization_role(user, organization, role) -> bool:
    """Who may put a role on an invitation.

    The route needs EDIT_ORGANIZATION, which organization admins hold too, so the
    role needs its own check: ``admin`` needs explicit EDIT_ORGANIZATION outside the
    city-admin implied grants, and ``owner`` needs full permissions or ownership.
    """
    org_id = organization.get("_id") if isinstance(organization, dict) else getattr(organization, "_id", None)
    if role == "member":
        return True
    if role not in ("admin", "owner") or org_id is None or _is_limited_city_admin(user):
        return False
    if user.has_full_permissions():
        return True
    if role == "admin":
        return _has_explicit_organization_permission(user, "EDIT_ORGANIZATION", org_id)
    return user.role_in(org_id) == "owner"


_MEMBER_GUARD_ERRORS = {
    "role_not_grantable": "Sinulla ei ole oikeutta antaa tätä roolia.",
    "owner_needs_owner": "Vain omistaja voi muuttaa toisen omistajan roolia tai poistaa omistajan.",
    "last_owner": "Organisaation viimeistä omistajaa ei voi poistaa eikä alentaa. Lisää ensin toinen omistaja.",
}


def _owner_count(org_id) -> int:
    return mongo.memberships.count_documents({"organization_id": org_id, "role": "owner"})


def _can_manage_member(user, organization, target_role, new_role=None) -> tuple[bool, str]:
    """Whether ``user`` may change (``new_role``) or remove (``None``) a member.

    Organisation admins manage members and admins; only owners (or accounts with
    full rights) touch owners, and an organisation never loses its last owner
    through these routes.
    """
    org_id = organization.get("_id") if isinstance(organization, dict) else getattr(organization, "_id", None)
    if org_id is None:
        return False, "organization_not_found"
    if new_role is not None and not _can_grant_organization_role(user, organization, new_role):
        return False, "role_not_grantable"
    if user.has_full_permissions():
        return True, ""
    if target_role == "owner":
        if user.role_in(org_id) != "owner":
            return False, "owner_needs_owner"
        if new_role != "owner" and _owner_count(org_id) <= 1:
            return False, "last_owner"
    return True, ""




# Organization control panel
@admin_org_bp.route("/")
@login_required
@admin_required
@permission_required("LIST_ORGANIZATIONS")
def organization_control():
    """Render the organization control panel with a list of organizations."""
    org_limiter = None
    if not current_user.has_full_permissions() and not current_user.has_city_admin_scope_grants():
        org_limiter = [ObjectId(org) for org in current_user.org_ids()]

    search_query = request.args.get("search", "")
    page = _parse_positive_int_arg("page", 1)
    per_page = _parse_positive_int_arg("per_page", 20)

    query = construct_query(search_query, org_limiter)

    total_count = mongo.organizations.count_documents(query)
    summary_query = construct_query("", org_limiter)
    organization_summary = {
        "all": mongo.organizations.count_documents(summary_query),
        "verified": mongo.organizations.count_documents(
            {**summary_query, "verified": True}
        ),
        "missing_website": mongo.organizations.count_documents(
            {
                **summary_query,
                "$or": [
                    {"website": {"$exists": False}},
                    {"website": None},
                    {"website": ""},
                ],
            }
        ),
        "memberships": mongo.memberships.count_documents(
            {"organization_id": {"$in": org_limiter}} if org_limiter is not None else {}
        ),
    }
    total_pages = (total_count + per_page - 1) // per_page if total_count else 1
    if page > total_pages:
        page = total_pages

    organizations = list(
        mongo.organizations.find(query)
        .sort("name", 1)
        .skip((page - 1) * per_page)
        .limit(per_page)
    )

    prev_page = page - 1 if page > 1 else None
    next_page = page + 1 if page < total_pages else None

    pagination_args = request.args.to_dict()
    base_url = url_for("admin_org.organization_control")

    def build_page_url(target_page):
        args = pagination_args.copy()
        args["page"] = target_page
        args["per_page"] = per_page
        return f"{base_url}?{urlencode(args)}"

    prev_page_url = build_page_url(prev_page) if prev_page else None
    next_page_url = build_page_url(next_page) if next_page else None
    page_window_start = max(1, page - 2)
    page_window_end = min(total_pages, page + 2)
    visible_pages = [
        {"number": page_number, "url": build_page_url(page_number)}
        for page_number in range(page_window_start, page_window_end + 1)
    ]

    _log_org_event(
        "organization_dashboard_view",
        search=search_query,
        page=page,
        per_page=per_page,
        total=total_count,
    )
    editable_org_ids = {
        str(org["_id"])
        for org in organizations
        if current_user.has_permission("EDIT_ORGANIZATION", org["_id"])
        and _can_edit_organization(current_user, org)
    }
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}organizations/dashboard.html",
        organizations=organizations,
        editable_org_ids=editable_org_ids,
        search_query=search_query,
        per_page=per_page,
        current_page=page,
        total_pages=total_pages,
        prev_page=prev_page,
        next_page=next_page,
        prev_page_url=prev_page_url,
        next_page_url=next_page_url,
        visible_pages=visible_pages,
        first_page_url=build_page_url(1),
        last_page_url=build_page_url(total_pages),
        total_count=total_count,
        organization_summary=organization_summary,
    )


def construct_query(search_query, org_limiter):
    """Construct the query for organizations based on search input.

    Parameters
    ----------
    search_query :
        param org_limiter:
    org_limiter :


    Returns
    -------


    """
    query = {}

    if search_query:
        query = {
            "$or": [
                {"name": {"$regex": search_query, "$options": "i"}},
                {"email": {"$regex": search_query, "$options": "i"}},
            ]
        }

    if org_limiter is not None:
        query["_id"] = {"$in": org_limiter}

    return query


def _parse_positive_int_arg(arg_name, default_value):
    """
    Parse a query parameter as an integer and ensure it is at least 1.
    Fall back to the default if parsing fails.
    """
    try:
        parsed = int(request.args.get(arg_name, default_value))
    except (TypeError, ValueError):
        return default_value
    return max(parsed, 1)


# Edit organization
@admin_org_bp.route("/edit/<org_id>", methods=["GET", "POST"])
@login_required
@admin_required
@permission_required("EDIT_ORGANIZATION")
def edit_organization(org_id):
    """Edit organization details.

    Parameters
    ----------
    org_id :


    Returns
    -------


    """
    if not current_user.has_permission("EDIT_ORGANIZATION", org_id):
        _log_org_event("organization_edit_forbidden", org_id=org_id)
        abort(403)

    organization = mongo.organizations.find_one({"_id": ObjectId(org_id)})
    if not organization:
        _log_org_event("organization_edit_missing", org_id=org_id)
        abort(404)

    if not _can_edit_organization(current_user, organization):
        _log_org_event(
            "organization_edit_forbidden",
            org_id=org_id,
            reason="city_admin_verified_org",
        )
        abort(403)

    _log_org_event("organization_edit", org_id=org_id, method=request.method)

    if request.method == "POST":
        if update_organization(org_id):
            _log_org_event("organization_update", org_id=org_id)
            flash_message(_("Organisaatio päivitetty onnistuneesti."))
            return redirect(request.referrer)

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}organizations/form.html",
        organization=organization,
        can_verify_organization=_can_verify_organization(current_user, org_id),
        can_invite_members=_can_invite_to_organization(current_user, organization),
    )


def invite_to_organization(invitee_email, organization_id):
    """Send an invitation email to a user to join an organization.

    Parameters
    ----------
    invitee_email : str
        The email address of the person being invited.
    organization_id : str
        The ID of the organization.

    Returns
    -------


    """
    try:
        organization = mongo.organizations.find_one({"_id": ObjectId(organization_id)})
        org = Organization.from_dict(organization)

        existing = next(
            (i for i in (organization.get("invitations") or []) if _invite_matches_email(i, invitee_email)),
            None,
        )
        # A pending account-creation invitation can be sent again with a fresh link.
        resend = isinstance(existing, dict) and existing.get("token_hash") and not existing.get("recovery_request_id")
        if existing and not resend:
            flash_message("Kutsu on jo lähetetty tälle sähköpostiosoitteelle.", "error")
            return

        if org.is_member(invitee_email):
            flash_message("Käyttäjä on jo jäsen organisaatiossa.", "error")
            return

        new_invitation = None
        token = None
        if invite_tokens.enabled() and not invite_tokens.account_exists(mongo, invitee_email):
            new_invitation, token = invite_tokens.new_invitation(invitee_email, current_user._id)
            if resend:
                # Keep a role that was set behind the role check; only the link changes.
                for key in ("role", "role_granted_by"):
                    if existing.get(key):
                        new_invitation[key] = existing[key]

        if token:
            invite_url = mail_url_for(
                "users.user_orgs.join_invite",
                organization_id=organization_id,
                token=token,
            )
        else:
            invite_url = mail_url_for(
                "users.user_orgs.accept_invite",
                organization_id=organization_id,
            )
        email_sender.queue_email(
            template_name="invite_to_organization.html",
            subject=email_subject("Kutsu liittyä organisaatioon %(organization_name)s", organization_name=get_organization_name(organization_id)),
            recipients=[invitee_email],
            context={
                "invite_url": invite_url,
                "inviter_name": current_user.displayname or current_user.username,
                "organization_name": get_organization_name(organization_id),
                "new_account": bool(token),
            },
        )

        # Add invitation into db
        if new_invitation:
            if resend:
                mongo.organizations.update_one(
                    {"_id": ObjectId(organization_id)},
                    {"$pull": {"invitations": {"email": existing["email"], "token_hash": existing["token_hash"]}}},
                )
            mongo.organizations.update_one(
                {"_id": ObjectId(organization_id)},
                {"$push": {"invitations": new_invitation}},
            )
        else:
            mongo.organizations.update_one(
                {"_id": ObjectId(organization_id)},
                {"$addToSet": {"invitations": invitee_email}},
            )  # Add the email to the invitations list in the organization document.

        flash_message("Kutsu lähetetty onnistuneesti.", "success")
        _log_org_event(
            "organization_invite_sent",
            organization_id=str(organization_id),
            email=invitee_email,
        )
    except Exception as e:
        logger.error(f"Kutsun lähettäminen epäonnistui: {e}")
        flash_message(
            "Kutsun lähettäminen epäonnistui: %(error)s",
            "error",
            error=str(e),
        )
        _log_org_event(
            "organization_invite_error",
            organization_id=str(organization_id),
            email=invitee_email,
            reason=str(e),
        )


def update_organization(org_id):
    """Update organization details based on form input.

    Parameters
    ----------
    org_id :


    Returns
    -------


    """
    name = request.form.get("name")
    email = request.form.get("email")

    if not validate_organization_fields(name, email, org_id):
        return False

    description = request.form.get("description")
    website = request.form.get("website")
    social_media_links = get_social_media_links()
    current_logo_doc = mongo.organizations.find_one({"_id": ObjectId(org_id)}, {"logo": 1, "verified": 1})
    current_logo = current_logo_doc.get("logo") if current_logo_doc else None
    previous_verified = bool((current_logo_doc or {}).get("verified", False))
    logo_value, logo_changed = resolve_logo_value(current_logo)

    update_payload = {
        "name": name,
        "description": description,
        "email": email,
        "website": website,
        "social_media_links": social_media_links,
    }
    if _can_verify_organization(current_user, org_id):
        update_payload["verified"] = request.form.get("verified") == "on"
    if logo_changed:
        update_payload["logo"] = logo_value

    mongo.organizations.update_one(
        {"_id": ObjectId(org_id)},
        {
            "$set": update_payload
        },
    )
    # The checkbox stays until Hallinto handles organization decisions (O3), but
    # every change of the flag leaves an explicit admin-log entry with who, old and new value.
    if "verified" in update_payload and update_payload["verified"] != previous_verified:
        _log_org_event(
            "organization_verified_changed",
            organization_id=str(org_id),
            previous=previous_verified,
            new=update_payload["verified"],
        )
        if not update_payload["verified"]:
            # An organisation that is no longer verified loses the right to approve its own demos.
            from mielenosoitukset_fi.utils import org_approval_right

            org_approval_right.end_right(mongo, ObjectId(org_id), "unverified")
    return True


def validate_organization_fields(name, email, org_id):
    """Validate required fields for organization.

    Changelog:
    ----------

    v2.4.0:
    - Modified code to use valid_email instead of depraced is_valid_email.

    Parameters
    ----------
    name :
        param email:
    org_id :

    email :


    Returns
    -------


    """

    if not name or not email:
        flash_message("Nimi ja sähköpostiosoite ovat pakollisia.", "error")
        return False

    if not valid_email(email):
        flash_message("Virheellinen sähköpostiosoite.", "error")
        return False

    return True


def get_social_media_links():
    """Retrieve social media links from form input."""
    from mielenosoitukset_fi.utils.content_formatting import safe_href

    platforms = request.form.getlist("social_media_platform[]")
    urls = request.form.getlist("social_media_url[]")
    links = {}
    for platform, url in zip(platforms, urls):
        platform = (platform or "").strip().lower()[:40]
        url = safe_href((url or "").strip())
        # Only web links are kept; a platform key is a plain word.
        if platform and url and not url.lower().startswith("mailto:") and platform.replace("-", "").isalnum():
            links[platform] = url
    return links


def resolve_logo_value(current_logo: Optional[str] = None) -> tuple[Optional[str], bool]:
    """
    Determine the desired logo value based on form inputs and uploads.

    Returns a tuple of (value, should_update) so callers can decide whether to include the field in DB writes.
    """
    file = request.files.get("logo_file")
    logo_field = request.form.get("logo_url")
    remove_logo = request.form.get("remove_logo") == "on"
    normalized_current = (current_logo or "").strip()

    if file and file.filename:
        bucket_name = current_app.config.get("S3_BUCKET")
        if not bucket_name:
            logger.error("S3 bucket missing, cannot upload organization logo.")
            flash_message(_("Logon lähetys epäonnistui, S3-asetukset puuttuvat."), "error")
            return current_logo, False

        filename = secure_filename(file.filename)
        try:
            uploaded_url = upload_image_fileobj(bucket_name, file.stream, filename, "organization_logos")
            if uploaded_url:
                return uploaded_url, True
            flash_message(_("Logon lähetys epäonnistui."), "error")
        except Exception:
            logger.exception("Failed to upload organization logo.")
            flash_message(_("Logon lähetys epäonnistui."), "error")
        return current_logo, False

    if remove_logo:
        return None, True

    if logo_field is None:
        return current_logo, False

    trimmed_logo = logo_field.strip()
    if trimmed_logo:
        if trimmed_logo != normalized_current:
            return trimmed_logo, True
        return current_logo, False

    # Field submitted empty
    if normalized_current:
        return None, True
    return None, False


# Create organization
@admin_org_bp.route("/create", methods=["GET", "POST"])
@login_required
@admin_required
@global_permission_required("CREATE_ORGANIZATION")
def create_organization():
    """Create a new organization.

    Changelog:
    ----------
    v2.5.0:
    - Removed gettext as it is not needed here.

    v2.4.0:
    - Added validation for organization fields.
    - Added logging for organization creation.

    Parameters
    ----------

    Returns
    -------


    """
    if request.method == "POST":
        if insert_organization()[0]:
            flash_message(
                "Organisaatio luotu onnistuneesti."
            )  # Removed gettext as it is not needed here.
            return redirect(request.referrer or url_for("admin_org.organization_control"))

    return render_template(f"{_ADMIN_TEMPLATE_FOLDER}organizations/form.html")

def insert_organization(org_data: Optional[dict] = None) -> Tuple[bool, Optional[ObjectId]]:
    """
    Insert a new organization into the database.

    Parameters
    ----------
    org_data : dict, optional
        A dictionary containing organization data. Expected keys are:
        - "name" : str
            The name of the organization.
        - "email" : str
            Contact email of the organization.
        - "description" : str, optional
            Description of the organization.
        - "website" : str, optional
            Website URL of the organization.
        If not provided, data will be extracted from the Flask `request.form`.

    Returns
    -------
    tuple of (bool, ObjectId or None)
        A tuple containing:
        - success : bool
            Whether the organization was successfully inserted.
        - inserted_id : bson.ObjectId or None
            The ID of the newly created organization if successful, otherwise ``None``.

    Notes
    -----
    - If `org_data` is provided, social media links will be initialized as an
      empty dictionary. Otherwise, they are retrieved using
      `get_social_media_links()`.
    - The function validates required fields (`name`, `email`) only when
      `org_data` is not provided.
    - On successful insertion, an admin action is logged with the current user.
    """
    if org_data:
        data_source = org_data
    else:
        data_source = request.form

    name = data_source.get("name")
    email = data_source.get("email")

    if not validate_organization_fields(name, email, None) and not org_data:
        return False, None

    description = data_source.get("description")
    website = data_source.get("website")

    if not org_data:
        social_media_links = get_social_media_links()
    else:
        social_media_links = {}

    if org_data:
        logo_value = org_data.get("logo")
        logo_should_set = "logo" in org_data and logo_value is not None
    else:
        logo_value, logo_should_set = resolve_logo_value()

    result = mongo.organizations.insert_one(
        {
            "name": name,
            "description": description,
            "email": email,
            "website": website,
            "social_media_links": social_media_links,
            "members": [],
            **({"logo": logo_value} if logo_should_set and logo_value else {}),
        }
    )

    if result.inserted_id:
        _log_org_event("organization_created", org_id=str(result.inserted_id))
        return True, result.inserted_id

    return False, None



# Delete organization
@admin_org_bp.route("/delete/<org_id>", methods=["POST"])
@login_required
@admin_required
@permission_required("DELETE_ORGANIZATION")
def delete_organization(org_id):
    """Delete an organization.

    Parameters
    ----------
    org_id :


    Returns
    -------


    """
    organization = mongo.organizations.find_one({"_id": ObjectId(org_id)})

    if not organization:
        _log_org_event("organization_delete_missing", org_id=org_id)
        flash_message("Organisaatiota ei löytynyt.", "error")
        return redirect(request.referrer or url_for("admin_org.organization_control"))

    if "confirm_delete" in request.form:
        from mielenosoitukset_fi.utils.system_teams import forbid_ordinary_team_write
        forbid_ordinary_team_write(org_id)
        mongo.organizations.delete_one({"_id": ObjectId(org_id)})
        flash_message(_("Organisaatio poistettu onnistuneesti."))
        _log_org_event("organization_deleted", org_id=org_id)

    else:
        flash_message("Organisaation poistoa ei vahvistettu.", "warning")
        _log_org_event("organization_delete_cancelled", org_id=org_id)

    return redirect(request.referrer or url_for("admin_org.organization_control"))


# Confirmation before deleting an organization
@admin_org_bp.route("/confirm_delete/<org_id>", methods=["GET"])
@login_required
@admin_required
@permission_required("DELETE_ORGANIZATION")
def confirm_delete_organization(org_id):
    """Render a confirmation page before deleting an organization.

    Parameters
    ----------
    org_id :


    Returns
    -------


    """
    organization = mongo.organizations.find_one({"_id": ObjectId(org_id)})

    if not organization:
        flash_message("Organisaatiota ei löytynyt.", "error")

        return redirect(request.referrer or url_for("admin_org.organization_control"))

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}organizations/confirm_delete.html", organization=organization
    )


# TODO: #174 Add unit tests for all routes and functions.
# TODO: #176 Add error handling for database operations.


@admin_org_bp.route("/invite", methods=["POST"])
@login_required
@admin_required
@permission_required("INVITE_TO_ORGANIZATION")
def invite():
    """ """
    invitee_email = request.form.get("invitee_email")
    organization_id = request.form.get("organization_id")
    if (
        not isinstance(organization_id, str) or not ObjectId.is_valid(organization_id)
        or not isinstance(invitee_email, str) or len(invitee_email) > 254
        or not valid_email(invitee_email.strip())
    ):
        _log_org_event("organization_action_invalid_input", reason="invalid_invite_form")
        abort(400)
    invitee_email = normalize_email(invitee_email)
    organization = mongo.organizations.find_one({"_id": ObjectId(organization_id)})
    if not organization:
        abort(404)
    if not _can_invite_to_organization(current_user, organization):
        _log_org_event("organization_invite_forbidden", organization_id=organization_id)
        abort(403)
    logger.debug(f"Inviting {invitee_email} to organization {organization_id}")
    invite_to_organization(invitee_email, ObjectId(organization_id))
    return redirect(request.referrer or url_for("admin_org.organization_control"))


@admin_org_bp.route("/view/<org_id>")
@login_required
@admin_required
@permission_required("VIEW_ORGANIZATION")
def view_organization(org_id):
    """

    Parameters
    ----------
    org_id :


    Returns
    -------


    """
    organization_doc = mongo.organizations.find_one({"_id": ObjectId(org_id)})
    organization = Organization.from_dict(organization_doc)

    # Get invited users (emails or dicts) from the organization document
    invited_users_raw = organization_doc.get("invitations", [])
    invited_users = []
    for invite in invited_users_raw:
        if isinstance(invite, dict):
            # Ensure both email and role keys exist
            invited_users.append({
                "email": invite.get("email", ""),
                "role": invite.get("role", "member")
            })
        elif isinstance(invite, str):
            invited_users.append({"email": invite, "role": "member"})
    # Now invited_users is always a list of dicts with email and role

    members = organization.members

    from mielenosoitukset_fi.admin import org_rights

    can_assign_owner = bool(current_user.has_full_permissions() or current_user.role_in(organization_doc["_id"]) == "owner")
    _log_org_event("organization_view", org_id=org_id)
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}organizations/view.html",
        organization=organization,
        memberships=members,
        invited_users=invited_users,
        can_invite_members=_can_invite_to_organization(current_user, organization_doc),
        can_edit_organization=_can_edit_organization(current_user, organization_doc),
        can_assign_owner=can_assign_owner,
        approval_right=org_rights.panel_state(mongo, organization_doc, current_user),
    )


@admin_org_bp.route("/history/<org_id>")
@login_required
@admin_required
@permission_required("EDIT_ORGANIZATION")
def organization_history(org_id):
    """Who created the organization and every later change, from audit_events."""
    from mielenosoitukset_fi.admin.audit_history import (
        creation_diagnostics, estimated_creation_row, first_event_at, helsinki_time, load_history,
    )
    from mielenosoitukset_fi.admin.pagination import build_admin_pagination, parse_admin_pagination

    if not ObjectId.is_valid(org_id):
        abort(404)
    organization_doc = mongo.organizations.find_one({"_id": ObjectId(org_id)})
    if not organization_doc:
        abort(404)
    if not _can_edit_organization(current_user, organization_doc):
        abort(403)

    history = load_history(mongo, "organizations", organization_doc["_id"])
    started = first_event_at(mongo)
    estimated = None if history["has_create"] else estimated_creation_row(organization_doc["_id"])
    if estimated:
        history["rows"] = history["rows"] + [estimated]
    page, per_page = parse_admin_pagination(request.args)
    pagination = build_admin_pagination(
        "admin_org.organization_history",
        total_count=len(history["rows"]),
        page=page,
        per_page=per_page,
        query_args={"org_id": org_id},
    )
    _log_org_event("organization_history_view", org_id=org_id)
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}organizations/history.html",
        organization=organization_doc,
        rows=history["rows"][pagination["slice_start"]:pagination["slice_end"]],
        total_count=len(history["rows"]),
        truncated=history["truncated"],
        has_create=history["has_create"],
        legacy_count=sum(1 for r in history["rows"] if r.get("legacy")),
        diagnostics=None if history["has_create"] else creation_diagnostics(mongo, organization_doc["_id"]),
        trail_started_at=helsinki_time(started, seconds=False) if started else None,
        **pagination,
    )


# API STUFF

@admin_org_bp.route("/api/delete_membership/", methods=["POST"])
@login_required
@admin_required
@permission_required("EDIT_ORGANIZATION")
def delete_membership() -> Tuple[Response, int]:
    """
    Delete a user's membership from an organization.

    API Endpoint
    ------------
    POST /api/delete_membership/

    Request JSON
    ------------
    {
        "membership_id": str,
            The MongoDB ObjectId of the membership document as a string.
    }

    Returns
    -------
    (flask.Response, int)
        JSON response with status code:
        
        - 200 OK:
            {"message": "Käyttäjä poistettu organisaatiosta"}
        - 400 Bad Request:
            {"error": "Membership ID puuttuu"}
        - 500 Internal Server Error:
            {"error": "Poisto epäonnistui"}

    """
    # --- Parse input ---
    data, error = _validated_org_action_input("membership_id")
    if error:
        return error
    membership_id: str | None = data.get("membership_id")

    if not membership_id:
        _log_org_event("membership_delete_error", reason="missing_membership_id")
        return jsonify({"error": "Membership ID puuttuu"}), 400

    # --- Verify org edit rights for city admins ---
    membership_doc = mongo.memberships.find_one({"_id": ObjectId(membership_id)})
    if not membership_doc:
        return jsonify({"status": "error", "error": _("Virheellinen pyyntö.")}), 404
    raw_org_id = membership_doc.get("organization_id")
    try:
        org_id = ObjectId(raw_org_id) if raw_org_id else None
    except (TypeError, ValueError, InvalidId):
        org_id = None
    org_doc = mongo.organizations.find_one({"_id": org_id}) if org_id else None
    if not org_doc:
        _log_org_event("membership_delete_error", membership_id=membership_id, reason="organization_not_found")
        return jsonify({"status": "error", "error": _("Virheellinen pyyntö.")}), 404
    if not _can_edit_organization(current_user, org_doc):
        _log_org_event("membership_delete_error", membership_id=membership_id, reason="forbidden")
        return jsonify({"error": "Sinulla ei ole oikeutta muokata varmennettua organisaatiota."}), 403
    allowed, reason = _can_manage_member(current_user, org_doc, membership_doc.get("role"))
    if not allowed:
        _log_org_event("membership_delete_error", membership_id=membership_id, reason=reason)
        return jsonify({"error": _(_MEMBER_GUARD_ERRORS.get(reason, "Sinulla ei ole oikeutta tähän toimintoon."))}), 403

    # Protected memberships are changed only by the governance service.
    from mielenosoitukset_fi.utils.system_teams import forbid_ordinary_team_write
    forbid_ordinary_team_write(org_id)
    # --- Delete membership ---
    result = mongo.memberships.delete_one({
        "_id": ObjectId(membership_id), "organization_id": raw_org_id,
    })

    if result.deleted_count == 1:
        from mielenosoitukset_fi.admin.org_admin_grants import sync_if_enabled
        sync_if_enabled(membership_doc.get("user_id"))
        _log_org_event("membership_deleted", membership_id=membership_id)
        return jsonify({"message": "Käyttäjä poistettu organisaatiosta"}), 200

    _log_org_event("membership_delete_error", membership_id=membership_id, reason="not_deleted")
    return jsonify({"error": _("Virheellinen pyyntö.")}), 409

@admin_org_bp.route("/<org_id>/suggestion/<suggestion_id>")
@login_required
@admin_required
def review_suggestion(org_id, suggestion_id):
    suggestion = get_suggestion_with_expiry_check(suggestion_id)
    
    if suggestion and str(suggestion.get("organization_id")) != org_id:
        flash_message("Ehdotus kuuluu toiselle organisaatiolle. Uudelleenohjataan oikeaan paikkaan.", "warning")
        return redirect(url_for(
            "admin_org.review_suggestion",
            org_id=str(suggestion.get("organization_id")),
            suggestion_id=suggestion_id
        ))

    org = mongo.organizations.find_one({"_id": ObjectId(org_id)})
    

    if not org or not suggestion:
        flash_message("Ehdotusta tai organisaatiota ei löytynyt.", "error")
        return redirect(url_for("index"))

    if not _can_edit_organization(current_user, org):
        _log_org_event(
            "organization_suggestion_view_error",
            org_id=org_id,
            suggestion_id=suggestion_id,
            reason="city_admin_verified_org",
        )
        abort(403)

    org = Organization.from_dict(org)

    # --- 🪄 Mark as viewed ---
    update_ops = {
        "$set": {
            "status.updated_at": utcnow(),
        },
        "$push": {
            "audit_log": {
                "action": "viewed",
                "timestamp": utcnow(),
                "user": getattr(current_user, "username", None),  # if you have Flask-Login
            }
        }
    }

    # If still pending, mark as "in_review" when opened
    if suggestion.get("status", {}).get("state") == "pending":
        update_ops["$set"]["status.state"] = "in_review"
        update_ops["$set"]["status.updated_by"] = getattr(current_user, "username", None)

    mongo.org_edit_suggestions.update_one(
        {"_id": ObjectId(suggestion_id)},
        update_ops
    )

    # Reload suggestion so we render fresh data
    suggestion = mongo.org_edit_suggestions.find_one({"_id": ObjectId(suggestion_id)})
    suggestion["fields"] = _normalized_suggestion_fields(suggestion)

    _log_org_event(
        "organization_suggestion_view",
        org_id=org_id,
        suggestion_id=suggestion_id,
    )
    from mielenosoitukset_fi.utils import case_reasons

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}organizations/review_suggestion.html",
        org=org,
        suggestion=suggestion,
        reject_reasons=case_reasons.choices(case_reasons.SUGGESTION_KEYS),
        suggestion_case=mongo.cases.find_one(
            {"type": "organization_edit_suggestion", "meta.suggestion_id": str(suggestion_id)},
            {"running_num": 1},
        ),
    )

from datetime import datetime
from bson import ObjectId
from flask import request, redirect, url_for
from flask_login import current_user

@admin_org_bp.route("/<org_id>/suggestion/<suggestion_id>/apply", methods=["POST"])
@login_required
@admin_required
def apply_suggestion(org_id, suggestion_id):
    suggestion = mongo.org_edit_suggestions.find_one({"_id": ObjectId(suggestion_id)})
    if not suggestion:
        _log_org_event(
            "organization_suggestion_apply_error",
            org_id=org_id,
            suggestion_id=suggestion_id,
            reason="suggestion_not_found",
        )
        flash_message("Ehdotusta ei löytynyt.", "error")
        return redirect(url_for("admin_org.review_suggestion", org_id=org_id, suggestion_id=suggestion_id))

    if str(suggestion.get("organization_id")) != str(org_id):
        abort(404)
    org_doc = mongo.organizations.find_one({"_id": ObjectId(org_id)})
    if not _can_edit_organization(current_user, org_doc or {}):
        _log_org_event(
            "organization_suggestion_apply_error",
            org_id=org_id,
            suggestion_id=suggestion_id,
            reason="city_admin_verified_org",
        )
        abort(403)

    selected_fields = request.form.getlist("apply_fields")
    if not selected_fields:
        _log_org_event(
            "organization_suggestion_apply_error",
            org_id=org_id,
            suggestion_id=suggestion_id,
            reason="no_fields_selected",
        )
        flash_message("Et valinnut yhtään kenttää päivitettäväksi.", "info")
        return redirect(url_for("admin_org.review_suggestion", org_id=org_id, suggestion_id=suggestion_id))

    update_data = {}
    for f in selected_fields:
        if f in suggestion.get("fields", {}):
            update_data[f] = suggestion["fields"][f]

    # Handle nested socials; public input, so only http(s) links are kept.
    if "social_media_links" in selected_fields and isinstance(suggestion["fields"].get("social_media_links"), dict):
        from mielenosoitukset_fi.utils.content_formatting import safe_href
        update_data["social_media_links"] = {
            str(platform).strip().lower()[:40]: safe_href(str(url).strip())
            for platform, url in suggestion["fields"]["social_media_links"].items()
            if safe_href(str(url).strip()) and not str(url).strip().lower().startswith("mailto:")
        }
    for key in ("website", "logo"):
        if key in update_data:
            from mielenosoitukset_fi.utils.content_formatting import safe_href
            update_data[key] = safe_href(str(update_data[key]).strip()) or ""

    applied_successfully = False

    if update_data:
        mongo.organizations.update_one(
            {"_id": ObjectId(org_id)},
            {"$set": {**update_data, "updated_at": utcnow()}}
        )
        applied_successfully = True
        flash_message("Organisaation tiedot päivitettiin valittujen kenttien osalta 💖", "success")
        _log_org_event(
            "organization_suggestion_fields_applied",
            org_id=org_id,
            suggestion_id=suggestion_id,
            fields=selected_fields,
        )
    else:
        flash_message("Ei mitään päivitettävää.", "info")
        _log_org_event(
            "organization_suggestion_apply_error",
            org_id=org_id,
            suggestion_id=suggestion_id,
            reason="no_update_data",
        )

    # --- 🪄 Update suggestion status + audit log ---
    new_state = "applied" if applied_successfully else "in_review"
    if applied_successfully and len(selected_fields) < len(suggestion.get("fields", {})):
        new_state = "partially_applied"

    update_ops = {
        "$set": {
            "status.state": new_state,
            "status.updated_at": utcnow(),
            "status.updated_by": getattr(current_user, "username", None),
        },
        "$push": {
            "audit_log": {
                "action": "apply_fields",
                "fields": selected_fields,
                "timestamp": utcnow(),
                "user": getattr(current_user, "username", None),
            }
        }
    }

    mongo.org_edit_suggestions.update_one(
        {"_id": ObjectId(suggestion_id)},
        update_ops
    )

    # Optional: auto-hide from todo list if fully applied
    if new_state == "applied":
        mongo.org_edit_suggestions.update_one(
            {"_id": ObjectId(suggestion_id)},
            {"$set": {"status.completed_at": utcnow()}}
        )

    _log_org_event(
        "organization_suggestion_status_update",
        org_id=org_id,
        suggestion_id=suggestion_id,
        state=new_state,
        applied=applied_successfully,
        selected_fields=selected_fields,
    )
    if applied_successfully:
        from mielenosoitukset_fi.utils import org_suggestion_cases
        org_suggestion_cases.close_suggestion_cases(
            mongo, suggestion_id, "Organisaation muutosehdotus hyväksytty", current_user.username
        )
    return redirect(url_for("admin_org.review_suggestion", org_id=org_id, suggestion_id=suggestion_id))


@admin_org_bp.route("/<org_id>/suggestion/<suggestion_id>/reject", methods=["POST"])
@login_required
@admin_required
def reject_suggestion(org_id, suggestion_id):
    """Decline a public change suggestion without changing the organisation."""
    from mielenosoitukset_fi.utils import org_suggestion_cases

    try:
        sid = ObjectId(suggestion_id)
    except Exception:
        abort(404)
    suggestion = mongo.org_edit_suggestions.find_one({"_id": sid, "organization_id": {"$in": [org_id, _safe_oid(org_id)]}})
    org_doc = mongo.organizations.find_one({"_id": _safe_oid(org_id)})
    if not suggestion or not org_doc:
        abort(404)
    if not _can_edit_organization(current_user, org_doc):
        abort(403)
    from mielenosoitukset_fi.utils import case_reasons

    try:
        details, _schema = case_reasons.parse_reason(
            {"reason_key": request.form.get("reason_key"), "note": request.form.get("note")},
            case_reasons.SUGGESTION_KEYS, mongo,
        )
    except case_reasons.ReasonError as error:
        flash_message(str(error), "error")
        return redirect(url_for("admin_org.review_suggestion", org_id=org_id, suggestion_id=suggestion_id))
    note = details["reason"]
    now = utcnow()
    mongo.org_edit_suggestions.update_one(
        {"_id": sid},
        {
            "$set": {"status.state": "rejected", "status.updated_at": now, "status.updated_by": current_user.username, "status.notes": note or None, "status.reason_key": details["reason_key"]},
            "$push": {"audit_log": {"action": "rejected", "timestamp": now, "user": current_user.username, "note": note, "reason_key": details["reason_key"]}},
        },
    )
    org_suggestion_cases.close_suggestion_cases(
        mongo, suggestion_id, "Organisaation muutosehdotus hylätty", current_user.username
    )
    _log_org_event("organization_suggestion_rejected", org_id=org_id, suggestion_id=suggestion_id)
    flash_message(_("Ehdotus hylätty. Organisaation tiedot eivät muuttuneet."), "success")
    return redirect(url_for("admin_org.view_organization", org_id=org_id))



from datetime import datetime, timedelta
from mielenosoitukset_fi.emailer.environment import email_subject

def get_suggestion_with_expiry_check(suggestion_id):
    suggestion = mongo.org_edit_suggestions.find_one({"_id": ObjectId(suggestion_id)})
    if not suggestion:
        return None

    # auto-expire review state after 30 minutes
    status = suggestion.get("status", {})
    if status.get("state") == "in_review":
        updated_at = status.get("updated_at")
        if updated_at and utcnow() - updated_at > timedelta(minutes=30):
            mongo.org_edit_suggestions.update_one(
                {"_id": ObjectId(suggestion_id)},
                {"$set": {"status.state": "pending"}}
            )
            suggestion["status"]["state"] = "pending"  # keep local copy consistent

    return suggestion

def get_pending_suggestions(org_id):
    return list(mongo.org_edit_suggestions.find({
        "organization_id": ObjectId(org_id),
        "status.state": {"$in": ["pending", "in_review", "partially_applied"]}
    }))


@admin_org_bp.route("/api/new", methods=["POST"])
@login_required
@admin_required
@global_permission_required("CREATE_ORGANIZATION")
def create_organization_api():
    """Create a new organization using an API endpoint.

    Parameters
    ----------

    Returns
    -------


    """
    org_name = request.json.get("name")
    org_email = request.json.get("email", "no@email.example")
    org_website = request.json.get("website")


    if not org_name and not org_email:
        _log_org_event("organization_create_api_error", reason="missing_name_email")
        return {"message": "Nimi ja sähköpostiosoite ovat pakollisia."}

    # if org_email is not None and not valid_email(org_email):
    # return {"message": "Virheellinen sähköpostiosoite."}

    org_description = request.json.get("description", "Kuvaus tulossa")

    org_data = {
        "name": org_name,
        "email": org_email,
        "website": org_website,
        "description": org_description,
    }

    # insert

    _, _id = insert_organization(org_data)

    if not _id is None:
        _log_org_event("organization_created_api", org_id=str(_id))
        return {"message": "Organisaatio luotu onnistuneesti.", "id": str(_id)}

    _log_org_event("organization_create_api_error", reason="insert_failed")
    return {"message": "Virhe organisaation luonnissa."}


@admin_org_bp.route("/api/force_accept_invite/", methods=["POST"])
@login_required
@admin_required
def force_accept_invite() -> Tuple[Response, int]:
    """
    Force-accept an organization invitation on behalf of a user (superuser only).

    This endpoint allows a superuser (`global_admin`) to accept an invitation
    for a user into an organization. The invitation is removed from the
    organization's `invitations` list, and the user is added as a member with
    the specified role (default: "member").

    API Endpoint
    ------------
    POST /api/force_accept_invite/

    Request JSON
    ------------
    {
        "email": str,
            Email address of the invited user.
        "organization_id": str,
            The MongoDB ObjectId of the organization as a string.
    }

    Returns
    -------
    (flask.Response, int)
        JSON response with appropriate status code:
        
        - 200 OK:
            {"status": "OK"}
        - 400 Bad Request:
            {"status": "error", "error": "..."}
            If required fields are missing or user is already a member.
        - 403 Forbidden:
            {"status": "error", "error": "..."}
            If the current user is not a superuser.
        - 404 Not Found:
            {"status": "error", "error": "..."}
            If the organization or user is not found.

    Notes
    -----
    - Only users with `global_admin = True` can perform this action.
    - If the invite includes a `role`, that role is applied to the user.
      Otherwise, the role defaults to `"member"`.
    - If the role is `"admin"` or `"owner"` and the user does not already have
      a global admin/owner role, the user's role is elevated to `"admin"`.
    - Invitations can be stored either as dicts (with "email" and optional
      "role") or as plain strings (email only).
    - After acceptance, the user's invitation is removed from the organization's
      `invitations` list and the user is added to `members`.
    """

    # --- Permission check ---
    if not getattr(current_user, "global_admin", False):
        _log_org_event("organization_invite_force_accept_error", reason="not_global_admin")
        return (
            jsonify({
                "status": "error",
                "error": "Vain superkäyttäjä voi hyväksyä kutsun puolesta."
            }),
            403,
        )

    # --- Parse input ---
    data, error = _validated_org_action_input("organization_id", email_required=True)
    if error:
        return error
    email: str | None = data.get("email")
    org_id: str | None = data.get("organization_id")

    if not email or not org_id:
        _log_org_event("organization_invite_force_accept_error", reason="missing_fields")
        return (
            jsonify({"status": "error", "error": "Missing required fields."}),
            400,
        )

    # --- Fetch organization ---
    org = mongo.organizations.find_one({"_id": ObjectId(org_id)})
    if not org:
        _log_org_event("organization_invite_force_accept_error", reason="organization_not_found", organization_id=org_id, email=email)
        return (
            jsonify({"status": "error", "error": _("Organisaatiota ei löytynyt.")}),
            404,
        )

    # --- Prepare invitations ---
    invitations = org.get("invitations", [])
    new_invitations = [
        invite
        for invite in invitations
        if not (
            _invite_matches_email(invite, email)
        )
    ]

    # --- Fetch user ---
    from mielenosoitukset_fi.users.models import User

    from mielenosoitukset_fi.users.BPs.auth import _find_user_by_email
    user_doc = _find_user_by_email(email)
    if not user_doc:
        _log_org_event("organization_invite_force_accept_error", reason="user_not_found", organization_id=org_id, email=email)
        return (
            jsonify({"status": "error", "error": "Käyttäjää ei löydy annetulla sähköpostilla."}),
            404,
        ) # TODO: #387 Add user creation, so this automatically creates the user and accepts the invite for them

    user = User.from_db(user_doc)

    # --- Determine role ---
    role = "member"
    for invite in invitations:
        if (
            isinstance(invite, dict)
            and _invite_matches_email(invite, email)
            and invite.get("role")
        ):
            role = invite.get("role")
            break

    # --- Membership check ---
    org_obj = Organization.from_dict(org)
    if org_obj.is_member(email):
        _log_org_event("organization_invite_force_accept_error", reason="already_member", organization_id=org_id, email=email)
        return (
            jsonify({"status": "error", "error": "Käyttäjä on jo jäsen."}),
            400,
        )

    # --- Add member ---
    org_obj.add_member(user, role=role)

    # Organisation roles live in the membership only; the account role is never raised.

    # --- Update organization ---
    mongo.organizations.update_one(
        {"_id": ObjectId(org_id)},
        {"$set": {"invitations": new_invitations}},
    )

    _log_org_event("organization_invite_force_accepted", organization_id=org_id, email=email, role=role)
    return jsonify({"status": "OK"}), 200


@admin_org_bp.route("/api/cancel_invite/", methods=["POST"])
@login_required
@admin_required
@permission_required("EDIT_ORGANIZATION")
def cancel_invite() -> Tuple[Response, int]:
    """
    Cancel (remove) a pending invitation for an organization.

    API Endpoint
    ------------
    POST /api/cancel_invite/

    Request JSON
    ------------
    {
        "email": str,
            Email address of the invited user.
        "organization_id": str,
            The MongoDB ObjectId of the organization as a string.
    }

    Returns
    -------
    (flask.Response, int)
        JSON response with status code:
        
        - 200 OK:
            {"status": "OK"}
        - 400 Bad Request:
            {"status": "error", "error": "Missing required fields."}
        - 404 Not Found:
            {"status": "error", "error": "Organization not found."}
            or {"status": "error", "error": "Invitation not found."}
    """
    # --- Parse input ---
    data, error = _validated_org_action_input("organization_id", email_required=True)
    if error:
        return error
    email: str | None = data.get("email")
    org_id: str | None = data.get("organization_id")

    if not email or not org_id:
        _log_org_event("organization_invite_cancel_error", reason="missing_fields")
        return jsonify({"status": "error", "error": "Missing required fields."}), 400

    # --- Fetch organization ---
    org = mongo.organizations.find_one({"_id": ObjectId(org_id)})
    if not org:
        _log_org_event("organization_invite_cancel_error", reason="organization_not_found", organization_id=org_id, email=email)
        return jsonify({"status": "error", "error": _("Organisaatiota ei löytynyt.")}), 404
    if not _can_invite_to_organization(current_user, org) or not _can_edit_organization(current_user, org):
        _log_org_event(
            "organization_invite_cancel_error",
            reason="forbidden",
            organization_id=org_id,
            email=email,
        )
        return jsonify({"status": "error", "error": _("Sinulla ei ole oikeutta tähän toimintoon.")}), 403

    if any(isinstance(i, dict) and i.get("recovery_request_id") and _invite_matches_email(i, email)
           for i in org.get("invitations", [])):
        # A decided access recovery changes only through Hallinto; it expires by itself.
        return jsonify({"status": "error", "error": _("Tämä kutsu on tehty Hallinnon päätöksellä, eikä sitä voi muuttaa täällä.")}), 403

    # --- Process invitations ---
    invitations = org.get("invitations", [])
    new_invitations = []
    removed = False

    for invite in invitations:
        if (
            _invite_matches_email(invite, email)
        ):
            removed = True
            continue
        new_invitations.append(invite)

    if not removed:
        _log_org_event("organization_invite_cancel_error", reason="invite_not_found", organization_id=org_id, email=email)
        return jsonify({"status": "error", "error": _("Kutsua ei löytynyt.")}), 404

    # --- Update organization ---
    mongo.organizations.update_one(
        {"_id": ObjectId(org_id)},
        {"$set": {"invitations": new_invitations}},
    )
    _log_org_event("organization_invite_cancelled", organization_id=org_id, email=email)
    return jsonify({"status": "OK"}), 200


@admin_org_bp.route("/api/set_invite_role/", methods=["POST"])
@login_required
@admin_required
@permission_required("EDIT_ORGANIZATION")
def set_invite_role() -> Tuple[Response, int]:
    """
    Set or update the role for a pending invitation (by email) for an organization.

    API Endpoint
    ------------
    POST /api/set_invite_role/

    Request JSON
    ------------
    {
        "email": str,
            Email address of the invited user.
        "organization_id": str,
            The MongoDB ObjectId of the organization as a string.
        "role": str,
            Role assigned to the invited user. One of: "owner", "admin", "member".
    }

    Returns
    -------
    (flask.Response, int)
        JSON response with status code:
        
        - 200 OK:
            {"status": "OK"}
        - 400 Bad Request:
            {"status": "error", "error": "Missing required fields."}
            or {"status": "error", "error": "Invalid role."}
        - 404 Not Found:
            {"status": "error", "error": "Organization not found."}

    Notes
    -----
    - Invitations may be stored as:
        - dict: {"email": ..., "role": ...}
        - str: legacy format (email only)
    - If an invite already exists, its role is updated.
    - If no invite exists for the email, a new one is created.
    """
    # --- Parse input ---
    data, error = _validated_org_action_input("organization_id", email_required=True)
    if error:
        return error
    email: str | None = data.get("email")
    org_id: str | None = data.get("organization_id")
    role: str | None = data.get("role")

    if not email or not org_id or not role:
        _log_org_event("organization_invite_role_error", reason="missing_fields")
        return jsonify({"status": "error", "error": _("Pakollisia tietoja puuttuu.")}), 400

    if role not in ["owner", "admin", "member"]:
        _log_org_event("organization_invite_role_error", reason="invalid_role", role=role)
        return jsonify({"status": "error", "error": _("Virheellinen rooli.")}), 400

    # --- Fetch organization ---
    org = mongo.organizations.find_one({"_id": ObjectId(org_id)})
    if not org:
        _log_org_event("organization_invite_role_error", reason="organization_not_found", organization_id=org_id, email=email)
        return jsonify({"status": "error", "error": _("Organisaatiota ei löytynyt.")}), 404
    if not _can_invite_to_organization(current_user, org):
        _log_org_event("organization_invite_role_error", reason="forbidden", organization_id=org_id, email=email)
        return jsonify({"status": "error", "error": _("Sinulla ei ole oikeutta tähän toimintoon.")}), 403
    if not _can_grant_organization_role(current_user, org, role):
        _log_org_event("organization_invite_role_error", reason="role_forbidden", organization_id=org_id, email=email, role=role)
        return jsonify({"status": "error", "error": _("Sinulla ei ole oikeutta antaa tätä roolia.")}), 403

    if any(isinstance(i, dict) and i.get("recovery_request_id") and _invite_matches_email(i, email)
           for i in org.get("invitations", [])):
        # A decided access recovery changes only through Hallinto; it expires by itself.
        return jsonify({"status": "error", "error": _("Tämä kutsu on tehty Hallinnon päätöksellä, eikä sitä voi muuttaa täällä.")}), 403

    # --- Process invitations ---
    invitations = org.get("invitations", [])
    updated = False

    for invite in invitations:
        if isinstance(invite, dict) and _invite_matches_email(invite, email):
            invite["role"] = role
            invite["role_granted_by"] = current_user._id
            updated = True
            break

        # Legacy format: invite stored as just email string
        if isinstance(invite, str) and _invite_matches_email(invite, email):
            invitations[invitations.index(invite)] = {"email": email, "role": role, "role_granted_by": current_user._id, "invited_at": utcnow()}
            updated = True
            break

    if not updated:
        # No existing invite → add a new one
        invitations.append({"email": email, "role": role, "role_granted_by": current_user._id, "invited_at": utcnow()})

    # --- Update organization ---
    mongo.organizations.update_one(
        {"_id": ObjectId(org_id)},
        {"$set": {"invitations": invitations}},
    )
    _log_org_event(
        "organization_invite_role_set",
        organization_id=org_id,
        email=email,
        role=role,
        updated=updated,
    )
    return jsonify({"status": "OK"}), 200


_RIGHT_ERRORS = {
    "disabled": ("Hyväksymisoikeus ei ole vielä käytössä.", 404),
    "not_verified": ("Vain vahvistettu organisaatio voi pyytää hyväksymisoikeutta.", 409),
    "already_live": ("Organisaatiolla on jo hyväksymisoikeus.", 409),
    "frozen": ("Hyväksymisoikeus on jäädytetty. Uusi pyyntö on mahdollinen vasta Hallinnon uuden päätöksen jälkeen.", 409),
    "already_open": ("Pyyntö on jo käsiteltävänä.", 409),
    "bad_note": ("Huomautus saa olla enintään 300 merkkiä ja yksi rivi.", 400),
}


@admin_org_bp.route("/api/request_approval_right/", methods=["POST"])
@admin_required
def request_approval_right() -> Tuple[Response, int]:
    """An owner or admin asks Hallinto for the right to approve the organisation's own demos."""
    from mielenosoitukset_fi.admin import org_rights

    data, error = _validated_org_action_input("organization_id")
    if error:
        return error
    org_doc = mongo.organizations.find_one({"_id": ObjectId(data["organization_id"])})
    if not org_doc or current_user.role_in(org_doc["_id"]) not in ("owner", "admin"):
        return jsonify({"status": "error", "error": _("Sinulla ei ole oikeutta tähän toimintoon.")}), 403
    note = data.get("note")
    case_id, problem = org_rights.open_request(mongo, org_doc, current_user, note if isinstance(note, str) else "")
    if problem:
        message, status = _RIGHT_ERRORS[problem]
        return jsonify({"status": "error", "error": _(message)}), status
    _log_org_event("organization_approval_right_requested", organization_id=data["organization_id"], case_id=case_id)
    return jsonify({"status": "OK", "case_id": case_id}), 200


@admin_org_bp.route("/api/give_up_approval_right/", methods=["POST"])
@admin_required
def give_up_approval_right() -> Tuple[Response, int]:
    """An owner gives the organisation's approval right up."""
    from mielenosoitukset_fi.admin import org_rights

    data, error = _validated_org_action_input("organization_id")
    if error:
        return error
    org_doc = mongo.organizations.find_one({"_id": ObjectId(data["organization_id"])})
    if not org_doc or current_user.role_in(org_doc["_id"]) != "owner":
        return jsonify({"status": "error", "error": _("Vain omistaja voi luopua oikeudesta.")}), 403
    if not org_rights.give_up(mongo, org_doc):
        return jsonify({"status": "error", "error": _("Organisaatiolla ei ole voimassa olevaa oikeutta.")}), 409
    _log_org_event("organization_approval_right_given_up", organization_id=data["organization_id"])
    return jsonify({"status": "OK"}), 200


@admin_org_bp.route("/api/change_access_level/", methods=["POST"])
@admin_required
def change_access_level() -> Tuple[Response, int]:
    """
    Change a user's access level (role) within an organization.

    API Endpoint
    ------------
    POST /api/change_access_level/

    Request JSON
    ------------
    {
        "user_id": str,
            The ID of the user whose role is being updated.
        "organization_id": str,
            The MongoDB ObjectId of the organization.
        "role": str,
            The new role to assign. Must be one of: "member", "admin", "owner".
    }

    Returns
    -------
    (flask.Response, int)
        JSON response with status code:
        
        - 200 OK:
            {"status": "OK"}
        - 400 Bad Request:
            {"error": "Invalid role. Role must be one of these: 'member', 'admin', 'owner'"}
        - 404 / flash message:
            Flash message displayed if the user is not found in the organization.

    Notes
    -----
    - The account role is never changed; the organisation role lives in the
      membership only.
    - Organisation admins may grant member and admin. Only owners (or accounts
      with full rights) may change an owner's role, and the last owner cannot
      be demoted.
    - Silently ignores errors during user global role update, but organization
      update always proceeds.
    - Requires `@admin_required` decorator; only admins can change access levels.
    """

    # --- Parse input ---
    data, error = _validated_org_action_input("organization_id", "user_id")
    if error:
        return error
    user_id: str | None = data.get("user_id")
    organization_id: str | None = data.get("organization_id")
    role: str | None = data.get("role")

    # --- Validate role ---
    if role not in ["member", "admin", "owner"]:
        _log_org_event(
            "organization_access_change_error",
            reason="invalid_role",
            organization_id=organization_id,
            user_id=user_id,
            role=role,
        )
        return (
            jsonify({
                "error": _("Virheellinen rooli. Roolin on oltava 'member', 'admin' tai 'owner'.")
            }),
            400,
        )

    # --- Fetch organization ---
    org_doc = mongo.organizations.find_one({"_id": ObjectId(organization_id)})
    if not org_doc:
        _log_org_event(
            "organization_access_change_error",
            reason="organization_not_found",
            organization_id=organization_id,
            user_id=user_id,
        )
        flash_message("Organisaatiota ei löydy.", "error")
        return jsonify({"status": "error"}), 404
    if not _can_edit_organization(current_user, org_doc):
        _log_org_event(
            "organization_access_change_error",
            reason="city_admin_verified_org",
            organization_id=organization_id,
            user_id=user_id,
            role=role,
        )
        return jsonify({"status": "error", "error": _("Sinulla ei ole oikeutta tähän toimintoon.")}), 403

    target_membership = mongo.memberships.find_one(
        {"organization_id": org_doc["_id"], "user_id": {"$in": [_safe_oid(user_id), str(user_id)]}},
        {"role": 1},
    )
    if target_membership:
        allowed, reason = _can_manage_member(current_user, org_doc, target_membership.get("role"), role)
        if not allowed:
            _log_org_event(
                "organization_access_change_error",
                reason=reason,
                organization_id=organization_id,
                user_id=user_id,
                role=role,
            )
            return jsonify({"status": "error", "error": _(_MEMBER_GUARD_ERRORS.get(
                reason, "Sinulla ei ole oikeutta tähän toimintoon."))}), 403

    organization = Organization.from_dict(org_doc)

    # --- Update member in organization ---
    if target_membership and organization.is_member(None, user_id):
        organization.update_member(user_id, role)

        # Organisation roles live in the membership only; the account role is never raised.
        _log_org_event(
            "organization_access_changed",
            organization_id=organization_id,
            user_id=user_id,
            role=role,
        )
    else:
        flash_message("Ei käyttäjää.", "error")
        _log_org_event(
            "organization_access_change_error",
            reason="membership_not_found",
            organization_id=organization_id,
            user_id=user_id,
        )

    return jsonify({"status": "OK"}), 200
