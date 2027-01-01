import base64
import imaplib
from io import BytesIO
from flask import send_file
from mielenosoitukset_fi.utils import ticket_files
import re
import sys
from functools import wraps
from mielenosoitukset_fi.utils.time_utils import utcnow
from datetime import datetime
import logging
from bson.objectid import ObjectId
from flask import Blueprint, jsonify, redirect, render_template, request, url_for, abort, current_app, g
from flask_login import current_user, login_required
from flask_babel import _

from itsdangerous import URLSafeTimedSerializer, SignatureExpired, BadSignature

from mielenosoitukset_fi.utils.classes import Demonstration, Organizer
from mielenosoitukset_fi.utils.s3 import upload_image_fileobj
from mielenosoitukset_fi.utils.admin.demonstration import collect_tags
from mielenosoitukset_fi.utils.database import DEMO_FILTER, stringify_object_ids
from mielenosoitukset_fi.utils.flashing import flash_message
from mielenosoitukset_fi.utils.variables import CITY_LIST
from mielenosoitukset_fi.utils.cities import normalize_city_key
from mielenosoitukset_fi.utils import case_reasons, moderation_rules, public_cache
from mielenosoitukset_fi.utils.wrappers import admin_required, permission_required, has_demo_approval_permission
from .utils import mongo, log_admin_action_V2, AdminActParser, _ADMIN_TEMPLATE_FOLDER
from mielenosoitukset_fi.utils.demo_cancellation import cancel_demo
from mielenosoitukset_fi.utils.case_access import (
    case_scope_query, can_access_case, global_case_permission, is_org_scope_only,
    managed_organization_ids,
)
from mielenosoitukset_fi.utils import city_admin_applications as applications
from mielenosoitukset_fi.utils import case_notifications, admin_alerts, sms_gateway
from mielenosoitukset_fi.utils import case_questions
from mielenosoitukset_fi.utils import developer_requests

from mielenosoitukset_fi.emailer.EmailSender import EmailSender
from mielenosoitukset_fi.utils.logger import logger

# --- init ---
email_sender = EmailSender()

admin_case_bp = Blueprint("admin_case", __name__, url_prefix="/admin/case")

@admin_case_bp.before_request
def log_request_info():
    """Fail closed if a new protected route omits its authorization contract."""
    view = current_app.view_functions.get(request.endpoint)
    if not getattr(view, "case_permissions", None):
        abort(403)


def _approves_new_demo(case_id):
    """True when the signed-in admin may approve the demonstration this new-demo case is about."""
    oid = _safe_objectid(case_id)
    if not oid:
        return False
    case_doc = mongo.cases.find_one({"_id": oid, "type": "new_demo"}, {"demo_id": 1})
    demo_oid = _safe_objectid((case_doc or {}).get("demo_id"))
    demo = mongo.demonstrations.find_one({"_id": demo_oid}) if demo_oid else None
    return bool(demo) and has_demo_approval_permission(current_user, demo)


def case_permission(permission, *, allow_city=False, approver=False, org_notes=False):
    """Declare capability, city boundary and target checks on the route itself."""
    def decorate(function):
        @wraps(function)
        def authorized(*args, **kwargs):
            required = permission.get(request.method) if isinstance(permission, dict) else permission
            if not required:
                abort(403)
            decides_only = request.endpoint != "admin_case.demo_action" or (
                (request.get_json(silent=True) or {}).get("action") in {"accept", "reject"}
            )
            if approver and decides_only and _approves_new_demo(kwargs.get("case_id")):
                # Whoever may decide the demonstration may open and decide its case.
                log_admin_action_V2(AdminActParser().log_request_info(request.__dict__, current_user))
                return function(*args, **kwargs)
            link = getattr(g, "case_link", None)
            if link and str(kwargs.get("case_id")) == link["case_id"]:
                # The email link of this very case: its routes check the demo
                # decision right themselves (``_link_gate``).
                log_admin_action_V2(AdminActParser().log_request_info(request.__dict__, current_user))
                return function(*args, **kwargs)
            scope = case_scope_query(current_user, required, org_notes=org_notes)
            if scope is None or (scope and not allow_city):
                abort(403)
            case_id = kwargs.get('case_id')
            if case_id:
                oid = _safe_objectid(case_id)
                if not oid:
                    abort(404)
                if mongo.cases.find_one({'$and': [scope, {'_id': oid}]}, {'_id': 1}) is None:
                    abort(403)
            log_admin_action_V2(AdminActParser().log_request_info(request.__dict__, current_user))
            return function(*args, **kwargs)
        authorized.case_permissions = permission
        return authorized
    return decorate


from mielenosoitukset_fi.utils.classes import Case


def _safe_objectid(value):
    try:
        return ObjectId(value) if value else None
    except Exception:
        return None


def _demo_is_approved(demo_doc):
    return bool((demo_doc or {}).get("approved") or (demo_doc or {}).get("accepted"))


def _demo_status_payload(demo_doc):
    demo_doc = demo_doc or {}
    approved = _demo_is_approved(demo_doc)
    rejected = bool(demo_doc.get("rejected"))
    cancelled = bool(demo_doc.get("cancelled"))

    if cancelled:
        return {"key": "cancelled", "label": _("Peruttu"), "tone": "warning"}
    if approved:
        return {"key": "approved", "label": _("Hyväksytty"), "tone": "success"}
    if rejected:
        return {"key": "rejected", "label": _("Hylätty"), "tone": "danger"}
    return {"key": "pending", "label": _("Odottaa käsittelyä"), "tone": "info"}


def _case_type_label(case_type):
    labels = {
        "new_demo": _("Uusi mielenosoitus"),
        "demo_error_report": _("Virheilmoitus"),
        "demo_edit_suggestion": _("Muutosehdotus"),
        "organization_edit_suggestion": _("Organisaation muutospyyntö"),
        "demo_cancellation_request": _("Peruutuspyyntö"),
        "demo_cancelled": _("Peruttu mielenosoitus"),
        "support_ticket": _("Tukipyyntö"),
        "city_admin_application": _("Kaupunkiadminhakemus"),
        "account_deletion_request": _("Tilin poistopyyntö"),
        "organization_right_request": _("Hyväksymisoikeuspyyntö"),
        "developer_access_request": _("Kehittäjäpyyntö"),
    }
    return labels.get(case_type, str(case_type).replace("_", " ").capitalize())


def _push_case_update(case_id, *, set_fields=None, history_entry=None, action_log=None):
    update_doc = {}
    if set_fields:
        update_doc["$set"] = set_fields
    if history_entry or action_log:
        update_doc["$push"] = {}
        if history_entry:
            update_doc["$push"]["case_history"] = history_entry
        if action_log:
            update_doc["$push"]["action_logs"] = action_log
    if update_doc:
        mongo.cases.update_one({"_id": _safe_objectid(case_id)}, update_doc)


def _can_take_down(demo):
    from mielenosoitukset_fi.utils.demo_takedown import can_take_down_demo

    return bool(demo) and can_take_down_demo(current_user, demo)


def _take_down_second_admin():
    from mielenosoitukset_fi.utils.demo_takedown import confirm_hours, second_admin_required

    return {"hours": confirm_hours()} if second_admin_required() else None


def _take_down_review(demo):
    from datetime import timezone
    from zoneinfo import ZoneInfo

    from mielenosoitukset_fi.utils.demo_takedown import REVIEW_FIELD, review_view

    if not demo or not demo.get("_id"):
        return None
    raw = mongo.demonstrations.find_one({"_id": ObjectId(str(demo["_id"]))}, {REVIEW_FIELD: 1})
    view = review_view(raw, current_user)
    if view:
        helsinki = ZoneInfo("Europe/Helsinki")
        for key in ("requested_at", "confirm_by"):
            if view.get(key):
                view[key + "_label"] = (
                    view[key].replace(tzinfo=timezone.utc).astimezone(helsinki).strftime("%d.%m.%Y %H:%M")
                )
    return view


def _undo_deadline(demo):
    """Deadline for the case's "Peru hyväksyntä" button, for approvers only."""
    from mielenosoitukset_fi.demonstrations.decisions import approval_undo_deadline
    from mielenosoitukset_fi.utils.wrappers import has_demo_approval_permission

    if not demo or not demo.get("_id") or not has_demo_approval_permission(current_user, demo):
        return None
    raw = mongo.demonstrations.find_one(
        {"_id": ObjectId(str(demo["_id"]))}, {"approved": 1, "moderation_decision": 1}
    )
    deadline = approval_undo_deadline(raw)
    if deadline is None:
        return None
    from datetime import timezone
    from zoneinfo import ZoneInfo

    # Stored times are naive UTC; admins read Helsinki time.
    return deadline.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Europe/Helsinki")).strftime("%H:%M")


def _latest_ai_precheck(case_obj):
    """The newest AI precheck note of a case, shaped for the banner, or None."""
    from mielenosoitukset_fi.utils import demo_ai_precheck as precheck

    if (case_obj.meta or {}).get("closed"):
        return None  # a decided or closed case no longer needs the suggestion on top
    for event in reversed(case_obj.case_history or []):
        if event.get("mech_action") != "ai_precheck":
            continue
        meta = event.get("metadata") or {}
        verdict = meta.get("verdict")
        flags = [precheck.ALL_FLAGS[f] for f in meta.get("flags") or [] if f in precheck.ALL_FLAGS]
        if meta.get("outcome") == "auto_approve":
            label, tone = _("Tekoäly hyväksyi"), "success"
        elif verdict == "reject":
            label, tone = _("Tekoäly ehdottaa hylkäämistä"), "danger"
        elif verdict == "approve" and not flags:
            label, tone = _("Tekoäly ehdottaa hyväksyntää"), "success"
        else:
            label, tone = _("Tekoäly pyytää tarkistusta"), "warning"
        detail = (_("Huomiot") + ": " + "; ".join(flags) + ". " if flags else "") + (meta.get("summary") or "")
        return {"label": label, "tone": tone, "flags": flags, "reason": detail.strip() or meta.get("reason") or "", "at": event.get("timestamp")}
    return None


def _stringify_demo(demo):
    if not demo:
        return {}
    payload = stringify_object_ids(demo)
    payload["status"] = _demo_status_payload(payload)
    payload["approved"] = _demo_is_approved(payload)
    return payload


def _suggestion_for_case(case_obj, projection=None):
    """The demo suggestion behind a demo_edit_suggestion case (same _id)."""
    suggestion_id = (case_obj.meta or {}).get("suggestion_id") or case_obj._id
    return mongo.demo_suggestions.find_one({"_id": _safe_objectid(suggestion_id)}, projection)


def _can_edit_suggested_demo(demo_doc):
    """Suggestion details (reporter e-mail, comment) follow demo edit rights.

    Before suggestions became cases only EDIT_DEMO holders saw them, so an
    admin with case rights but no edit right for the demo's city sees the
    case without those details.
    """
    if current_user.has_full_permissions() or "EDIT_DEMO" in (current_user.global_permissions or []):
        return True
    if not demo_doc:
        return False
    city_key = demo_doc.get("city_key") or normalize_city_key(demo_doc.get("city") or "")
    return bool(city_key) and city_key in current_user.scoped_city_keys_for("EDIT_DEMO")


def _hide_suggestion_reporter(case_obj):
    case_obj.submitter = {}


def _build_case_row(case_obj, demo_doc=None, org_doc=None):
    submitter = case_obj.submitter or {}
    urgency = (case_obj.meta or {}).get("urgency")
    closed = bool((case_obj.meta or {}).get("closed"))
    escalated = bool((case_obj.meta or {}).get("superior_needed"))

    # Support tickets: map the URGENT keyword flag to the high-urgency badge
    # so the "Kriittiset" filter catches them, not just the escalation chip.
    if case_obj.case_type == "support_ticket" and (case_obj.meta or {}).get("urgent"):
        urgency = urgency or "high"

    if case_obj.case_type == "new_demo":
        title = (demo_doc or {}).get("title") or _("Uusi mielenosoitus")
        description = (demo_doc or {}).get("address") or _("Ei lisätietoja")
        meta_line = " · ".join(part for part in [(demo_doc or {}).get("city"), (demo_doc or {}).get("date")] if part)
    elif case_obj.case_type in {"demo_cancellation_request", "demo_cancelled"}:
        title = _("Peruutuspyyntö")
        description = (demo_doc or {}).get("title") or _("Liittyvää mielenosoitusta ei löytynyt")
        meta_line = " · ".join(
            part
            for part in [
                (demo_doc or {}).get("city"),
                (demo_doc or {}).get("date"),
                (case_obj.meta or {}).get("source"),
            ]
            if part
        )
    elif case_obj.case_type == "demo_error_report" and (case_obj.meta or {}).get("recurring_parent_id"):
        title = _("Toistuvan mielenosoituksen tiedot puutteelliset")
        description = (case_obj.error_report or {}).get("error") or _("Ei lisätietoja")
        meta_line = (case_obj.meta or {}).get("recurring_parent_title") or _("Toistuva mielenosoitus")
    elif case_obj.case_type == "demo_error_report":
        title = _("Virheilmoitus")
        description = (case_obj.error_report or {}).get("error") or _("Ei lisätietoja")
        meta_line = (demo_doc or {}).get("title") or _("Demoa ei löytynyt")
    elif case_obj.case_type == "demo_edit_suggestion":
        title = (demo_doc or {}).get("title") or _("Liittyvää mielenosoitusta ei löytynyt")
        fields = (case_obj.meta or {}).get("fields") or []
        description = (
            _("Ehdotetut kentät") + ": " + ", ".join(fields) if fields else _("Ei kenttämuutoksia")
        )
        meta_line = " · ".join(part for part in [(demo_doc or {}).get("city"), (demo_doc or {}).get("date")] if part)
    elif case_obj.case_type == "organization_edit_suggestion":
        title = (org_doc or {}).get("name") or _("Organisaation muutospyyntö")
        description = _("Organisaation tiedoista ehdotetaan muutoksia.")
        meta_line = (submitter.get("submitter_name") or submitter.get("email") or _("Ei ilmoittajaa"))
    elif case_obj.case_type == "support_ticket":
        ticket_subject = (case_obj.suggestion or {}).get("subject") or (case_obj.meta or {}).get("ticket", {}).get("subject") or _("Tukipyyntö")
        description = (case_obj.suggestion or {}).get("message") or _("Ei viestiä")
        meta_line = submitter.get("submitter_email") or submitter.get("email") or _("Ei ilmoittajaa")
        title = _("Tukipyyntö: {subject}").format(subject=ticket_subject[:100]) if ticket_subject else _("Tukipyyntö")
    elif case_obj.case_type == "city_admin_application":
        title = _("Kaupunkiadminhakemus")
        description = ", ".join(applications.city_names((case_obj.meta or {}).get("city_keys")))
        meta_line = submitter.get("submitter_name") or ""
    elif case_obj.case_type == "organization_right_request":
        org_doc = mongo.organizations.find_one({"_id": _safe_objectid(case_obj.organization_id)}, {"name": 1}) if case_obj.organization_id else None
        title = _("Hyväksymisoikeuspyyntö: {name}").format(name=(org_doc or {}).get("name") or "")
        description = (case_obj.meta or {}).get("note") or _("Organisaatio pyytää oikeutta hyväksyä omat mielenosoituksensa.")
        meta_line = submitter.get("submitter_name") or ""
    elif case_obj.case_type == developer_requests.CASE_TYPE:
        kind = (case_obj.meta or {}).get("kind")
        title = _("API-avainten käyttöpyyntö") if kind == "access" else _("Scope-pyyntö")
        description = _("Kehittäjäpyyntö odottaa päätöstä.") if not closed else _("Kehittäjäpyyntö on käsitelty.")
        submitter = {"submitter_name": _account_owner_label(case_obj.submitter_id)}
        meta_line = submitter["submitter_name"]
    elif case_obj.case_type == "account_deletion_request":
        title = _("Tilin poistopyyntö")
        description = ((case_obj.meta or {}).get("reason") or _("Ei perustelua"))[:200]
        meta_line = ""
        submitter = {"submitter_name": _account_owner_label(case_obj.submitter_id)}
    else:
        title = _case_type_label(case_obj.case_type)
        description = _("Ei lisätietoja")
        meta_line = ""

    return {
        "id": str(case_obj._id),
        "running_num": case_obj.running_num,
        "type_label": _case_type_label(case_obj.case_type),
        "title": title,
        "description": description,
        "meta_line": meta_line,
        "created_at": case_obj.created_at,
        "submitter_label": submitter.get("submitter_name") or submitter.get("submitter_email") or submitter.get("email") or _("Ei tiedossa"),
        "urgency": urgency,
        "closed": closed,
        "escalated": escalated,
        "status_label": _("Suljettu") if closed else _("Avoin"),
    }


def _account_owner_label(submitter_id):
    """Name the account behind a self-service request; it has no submitter record."""
    user = mongo.users.find_one({"_id": _safe_objectid(submitter_id)}, {"username": 1}) if submitter_id else None
    return (user or {}).get("username") or _("Tilin omistaja")

CASE_LIST_PAGE_SIZE = 50
CASE_LIST_STATES = ("open", "closed", "escalated", "high", "all")
_OPEN = {"meta.closed": {"$ne": True}}
_HIGH = {"$or": [{"meta.urgency": "high"}, {"type": "support_ticket", "meta.urgent": True}]}


def _case_state_clause(state):
    return {
        "open": _OPEN,
        "closed": {"meta.closed": True},
        "escalated": {"meta.superior_needed": True},
        "high": _HIGH,
    }.get(state, {})


def _case_search_clause(text):
    """Match case number, reporter, ticket text, or the linked demo/organisation name."""
    pattern = {"$regex": re.escape(text), "$options": "i"}
    clauses = [
        {"suggestion.subject": pattern},
        {"error_report.error": pattern},
    ]
    if text.lstrip("#").isdigit():
        clauses.append({"running_num": int(text.lstrip("#"))})
    reporter = [{"submitter.submitter_name": pattern}, {"submitter.submitter_email": pattern}, {"submitter.email": pattern}]
    if current_user.has_full_permissions() or "EDIT_DEMO" in (current_user.global_permissions or []):
        clauses.extend(reporter)
    else:
        # Suggestion reporters are hidden from admins without demo edit rights,
        # so searching by them must not reveal which case they are behind.
        clauses.append({"type": {"$ne": "demo_edit_suggestion"}, "$or": reporter})
    demo_ids = mongo.demonstrations.distinct("_id", {"title": pattern})[:500]
    if demo_ids:
        clauses.append({"demo_id": {"$in": demo_ids + [str(value) for value in demo_ids]}})
    org_ids = mongo.organizations.distinct("_id", {"name": pattern})[:200]
    if org_ids:
        clauses.append({"organization_id": {"$in": org_ids + [str(value) for value in org_ids]}})
    return {"$or": clauses}


def _and(*clauses):
    parts = [clause for clause in clauses if clause]
    if not parts:
        return {}
    return parts[0] if len(parts) == 1 else {"$and": parts}


from mielenosoitukset_fi.utils import case_escalation as _esc  # noqa: E402


@admin_case_bp.route("/")
@login_required
@case_permission("LIST_CASES", allow_city=True)
def cases():
    """List cases: open ones first by default, with search, type filter and pages.

    Reading the list never changes cases. Cases whose subject was handled
    elsewhere are closed by the auto_close_cases background job.
    """
    scope = case_scope_query(current_user, "LIST_CASES")
    has_org_scope = bool(scope) and bool(managed_organization_ids(current_user))
    state = request.args.get("tila", "open")
    if state not in CASE_LIST_STATES:
        state = "open"
    case_type = request.args.get("tyyppi", "")
    query_text = (request.args.get("q") or "").strip()[:100]
    try:
        page = max(1, int(request.args.get("sivu", 1)))
    except (TypeError, ValueError):
        page = 1

    counts = {key: mongo.cases.count_documents(_and(scope, _case_state_clause(key))) for key in ("open", "closed", "escalated")}
    counts["all"] = counts["open"] + counts["closed"]
    type_keys = sorted(key for key in mongo.cases.distinct("type", scope) if key)
    type_options = [(key, _case_type_label(key)) for key in type_keys]
    if case_type not in type_keys:
        case_type = ""

    query = _and(
        scope,
        _case_state_clause(state),
        {"type": case_type} if case_type else None,
        _case_search_clause(query_text) if query_text else None,
    )
    total = mongo.cases.count_documents(query)
    pages = max(1, -(-total // CASE_LIST_PAGE_SIZE))
    page = min(page, pages)

    case_rows = []
    cursor = (
        mongo.cases.find(query, sort=[("created_at", -1), ("_id", -1)])
        .skip((page - 1) * CASE_LIST_PAGE_SIZE)
        .limit(CASE_LIST_PAGE_SIZE)
    )
    for doc in cursor:
        case = Case.from_dict(doc)
        demo_doc = None
        org_doc = None
        if case.case_type in {"new_demo", "demo_cancellation_request", "demo_cancelled", "demo_error_report", "demo_edit_suggestion"} and case.demo_id:
            demo_doc = mongo.demonstrations.find_one(
                {"_id": _safe_objectid(case.demo_id)},
                {"approved": 1, "accepted": 1, "rejected": 1, "cancelled": 1, "title": 1, "date": 1, "city": 1, "city_key": 1, "address": 1},
            )
        if case.case_type == "organization_edit_suggestion" and case.organization_id:
            org_doc = mongo.organizations.find_one({"_id": _safe_objectid(case.organization_id)}, {"name": 1, "updated_at": 1})
        if case.case_type == "demo_edit_suggestion" and not _can_edit_suggested_demo(demo_doc):
            _hide_suggestion_reporter(case)
        org_view = has_org_scope and is_org_scope_only(current_user, "LIST_CASES", case._id)
        if org_view:
            _hide_suggestion_reporter(case)
        row = _build_case_row(case, demo_doc=demo_doc, org_doc=org_doc)
        if org_view:
            row["submitter_label"] = _("Piilotettu")
            if case.case_type in {"organization_edit_suggestion", "organization_right_request"}:
                row["meta_line"] = ""
        case_rows.append(row)

    def page_url(number):
        args = {"tila": state, "tyyppi": case_type or None, "q": query_text or None, "sivu": number if number > 1 else None}
        return url_for("admin_case.cases", **{key: value for key, value in args.items() if value})

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}cases/all.html",
        case_rows=case_rows,
        counts=counts,
        state=state,
        case_type=case_type,
        type_options=type_options,
        query_text=query_text,
        total=total,
        page=page,
        pages=pages,
        prev_url=page_url(page - 1) if page > 1 else None,
        next_url=page_url(page + 1) if page < pages else None,
        state_url=lambda key: url_for("admin_case.cases", tila=key, tyyppi=case_type or None, q=query_text or None),
    )

@admin_case_bp.route("/email_notices/", methods=["POST"])
@login_required
@case_permission("LIST_CASES", allow_city=True)
def email_notices():
    """Let an admin with city-scoped case rights opt in or out of case e-mails.

    Admins with case rights everywhere always get them (maintainer decision
    20 Nov 2026), so the choice only matters for city-scoped admins.
    """
    enabled = request.form.get("enabled") == "1"
    mongo.users.update_one({"_id": _safe_objectid(current_user.id)}, {"$set": {"case_notice_emails": enabled}})
    flash_message(
        _("Saat jatkossa sähköpostin uusista tapauksista.") if enabled
        else _("Et saa enää sähköpostia uusista tapauksista."),
        "success",
    )
    return redirect(url_for("admin_case.notification_settings"))


@admin_case_bp.route("/bark_alerts/", methods=["POST"])
@login_required
@case_permission("LIST_CASES", allow_city=True)
def bark_alerts():
    """Save or remove the admin's own Bark device key for new-case pushes.

    The key is a credential: it is stored on the admin's own account only, is
    never echoed back and never logged. Removing it switches the push off.
    """
    if not admin_alerts.is_enabled():
        abort(404)
    user_id = _safe_objectid(current_user.id)
    if request.form.get("action") == "remove":
        mongo.users.update_one({"_id": user_id}, {"$unset": {"bark_key": "", "bark_case_alerts": ""}})
        flash_message(_("Bark-ilmoitukset poistettu käytöstä."), "success")
        return redirect(url_for("admin_case.notification_settings"))
    key = (request.form.get("bark_key") or "").strip()
    if not admin_alerts.valid_key(key):
        flash_message(_("Bark-avain ei kelpaa. Kopioi se Bark-sovelluksesta sellaisenaan."), "error")
        return redirect(url_for("admin_case.notification_settings"))
    mongo.users.update_one({"_id": user_id}, {"$set": {"bark_key": key, "bark_case_alerts": True}})
    flash_message(_("Saat jatkossa Bark-ilmoituksen uusista tapauksista."), "success")
    return redirect(url_for("admin_case.notification_settings"))


@admin_case_bp.route("/notifications/", methods=["GET"])
@login_required
@case_permission("LIST_CASES", allow_city=True)
def notification_settings():
    """One page for an admin's own waiting-work alerts: e-mail, Bark and SMS."""
    user_doc = mongo.users.find_one(
        {"_id": _safe_objectid(current_user.id)},
        {"case_notice_emails": 1, "bark_key": 1, "bark_case_alerts": 1, "phone": 1, "phone_pending": 1, "sms_case_notices": 1},
    ) or {}
    phone = user_doc.get("phone") or {}
    pending = user_doc.get("phone_pending") or {}
    pending_live = bool(pending) and pending.get("expires_at") is not None and pending["expires_at"] > utcnow()
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}cases/notifications.html",
        email_always=global_case_permission(current_user, "VIEW_CASE"),
        email_available=case_notifications.is_enabled() and case_notifications.emails_enabled(),
        email_opt_in=user_doc.get("case_notice_emails") is True,
        bark_available=admin_alerts.is_enabled(),
        bark_active=admin_alerts.wants_bark(user_doc),
        sms_available=sms_gateway.is_enabled(),
        sms_number=sms_gateway.mask(phone.get("number")) if phone.get("number") else None,
        sms_pending=pending_live,
        sms_pending_number=sms_gateway.mask(pending.get("number")) if pending_live else None,
        sms_opt_in=user_doc.get("sms_case_notices") is True,
    )


@admin_case_bp.route("/notifications/sms/", methods=["POST"])
@login_required
@case_permission("LIST_CASES", allow_city=True)
def sms_settings():
    """Verify, enable, disable or remove the admin's own SMS number.

    Only the signed-in admin's own account is touched. The number is shown
    masked, the code is checked against a keyed hash and nothing is logged.
    """
    if not sms_gateway.is_enabled():
        abort(404)
    user_id = _safe_objectid(current_user.id)
    user_doc = mongo.users.find_one({"_id": user_id}) or {}
    action = request.form.get("action")
    back = redirect(url_for("admin_case.notification_settings"))
    if action == "start":
        if sms_gateway.start_verification(mongo, user_doc, request.form.get("number")):
            flash_message(_("Vahvistuskoodi lähetettiin tekstiviestillä."), "success")
        else:
            flash_message(_("Numero ei kelpaa tai koodia ei voitu lähettää juuri nyt."), "error")
    elif action == "confirm":
        if sms_gateway.confirm_verification(mongo, user_doc, request.form.get("code")):
            mongo.users.update_one({"_id": user_id}, {"$set": {"sms_case_notices": True}})
            flash_message(_("Numero vahvistettu. Saat jatkossa tekstiviestin uusista tapauksista."), "success")
        else:
            flash_message(_("Koodi ei kelpaa tai se on vanhentunut."), "error")
    elif action == "toggle" and (user_doc.get("phone") or {}).get("number"):
        enabled = request.form.get("enabled") == "1"
        mongo.users.update_one({"_id": user_id}, {"$set": {"sms_case_notices": enabled}})
        flash_message(
            _("Saat jatkossa tekstiviestin uusista tapauksista.") if enabled
            else _("Et saa enää tekstiviestiä uusista tapauksista."),
            "success",
        )
    elif action == "remove":
        sms_gateway.remove_number(mongo, user_id)
        flash_message(_("Puhelinnumero poistettu."), "success")
    return back


@admin_case_bp.route("/demo_search/", methods=["GET"])
@login_required
@admin_required
@case_permission("VIEW_CASE")
def demo_search():
    """Simple AJAX lookup for linking a support ticket to an existing demo."""
    q = (request.args.get("q", "") or "").strip()
    if not q:
        return jsonify([])
    demos = list(
        mongo.demonstrations.find(
            {"title": {"$regex": re.escape(q), "$options": "i"}},
            {"title": 1, "city": 1, "cancelled": 1},
        ).sort("title", 1).limit(10)
    )
    return jsonify([
        {
            "id": str(d.get("_id")),
            "title": d.get("title", ""),
            "city": d.get("city", ""),
            "cancelled": bool(d.get("cancelled")),
        }
        for d in demos
    ])


@admin_case_bp.route("/org_search/", methods=["GET"])
@login_required
@admin_required
@case_permission("VIEW_CASE")
def org_search():
    """Simple AJAX lookup for linking a support ticket to an organization."""
    q = (request.args.get("q", "") or "").strip()
    if not q:
        return jsonify([])
    orgs = list(
        mongo.organizations.find(
            {"name": {"$regex": re.escape(q), "$options": "i"}},
            {"name": 1},
        ).sort("name", 1).limit(10)
    )
    return jsonify([
        {"id": str(o.get("_id")), "name": o.get("name", "")}
        for o in orgs
    ])


@admin_case_bp.route("/blocklist/", methods=["GET", "POST"])
@login_required
@admin_required
@case_permission({"GET": "VIEW_CASE", "HEAD": "VIEW_CASE", "POST": "EDIT_CASE"})
def blocklist():
    """Manage the support-ticket sender blocklist.

    Supports exact addresses (``user@example.com``) and whole domains with
    their subdomains (``example.com`` or ``*@example.com``).
    """
    if request.method == "POST":
        pattern = (request.form.get("pattern", "") or "").strip().lower()
        if pattern:
            existing = mongo.support_ticket_blocklist.find_one({"pattern": pattern})
            if not existing:
                mongo.support_ticket_blocklist.insert_one(
                    {
                        "pattern": pattern,
                        "added_by": current_user.username,
                        "added_at": utcnow(),
                    }
                )
                log_admin_action_V2(
                    f"{current_user.username} lisäsi tukilippujen estolistalle: {pattern}",
                    None,
                )
                flash_message(_("Esto lisätty: %(pattern)s") % {"pattern": pattern}, "success")
            else:
                flash_message(_("Esto on jo listalla."), "warning")
        else:
            flash_message(_("Anna sähköpostiosoite tai verkkotunnus."), "warning")
        return redirect(url_for("admin_case.blocklist"))

    blocked = list(
        mongo.support_ticket_blocklist.find({}).sort("added_at", -1)
    )
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}cases/blocklist.html",
        blocked=blocked,
        case_type_label=_("Tukilippujen estolista"),
    )


@admin_case_bp.route("/blocklist/<block_id>/remove", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE")
def blocklist_remove(block_id):
    if not ObjectId.is_valid(block_id):
        abort(404)
    doc = mongo.support_ticket_blocklist.find_one({"_id": ObjectId(block_id)})
    if doc:
        mongo.support_ticket_blocklist.delete_one({"_id": ObjectId(block_id)})
        log_admin_action_V2(
            f"{current_user.username} poisti tukilippujen estolistalta: {doc.get('pattern')}",
            None,
        )
        flash_message(_("Esto poistettu: %(pattern)s") % {"pattern": doc.get("pattern")}, "success")
    return redirect(url_for("admin_case.blocklist"))


@admin_case_bp.post("/<case_id>/mailbox/<int:index>")
@login_required
@case_permission("VIEW_CASE", allow_city=True)
def mailbox_files(case_id, index):
    """Read one verified legacy message without importing or mutating case data."""
    from mielenosoitukset_fi.scripts.recover_ticket_files import lookup_message

    if (getattr(g, "case_link", None) or request.headers.get("X-Requested-With") != "XMLHttpRequest"
            or request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"):
        abort(403)
    doc = mongo.cases.find_one({"_id": ObjectId(case_id), "type": "support_ticket"})
    if not doc:
        abort(404)
    try:
        match = lookup_message(doc, index)
    except LookupError:
        abort(404)
    except (imaplib.IMAP4.error, OSError, RuntimeError, ValueError):
        return jsonify(error="mailbox_unavailable"), 503
    if not match:
        return jsonify(error="unverified"), 404

    def encode(item, blob):
        item["content"] = base64.b64encode(blob["data"]).decode("ascii")
        if "preview" in blob:
            item["preview"] = base64.b64encode(blob["preview"]).decode("ascii")

    files = ticket_files.read_files(*match, on_file=encode)
    response = jsonify(files=files)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@admin_case_bp.get("/<case_id>/attachments/<file_id>")
@login_required
@case_permission("VIEW_CASE", allow_city=True)
def ticket_attachment(case_id, file_id):
    if getattr(g, "case_link", None):
        abort(403)
    doc = mongo.cases.find_one({"_id": ObjectId(case_id)})
    try:
        item, data = ticket_files.retrieve(mongo, doc, file_id, preview=request.args.get("preview") == "1")
    except LookupError:
        abort(404)
    preview = request.args.get("preview") == "1" and item["type"].startswith("image/")
    response = send_file(BytesIO(data), mimetype=item["type"], download_name=item["filename"],
                         as_attachment=not preview, conditional=True)
    response.headers.update({
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
        "X-Frame-Options": "DENY",
        "Cross-Origin-Resource-Policy": "same-origin",
    })
    return response


@admin_case_bp.route("/<case_id>/")
@login_required
@case_permission("VIEW_CASE", allow_city=True, approver=True)
def single_case(case_id):
    case = Case.get(case_id)
    if not case:
        abort(404)

    case_data = {
        "type_label": _case_type_label(case.case_type),
        "submitter_label": (case.submitter or {}).get("submitter_name")
        or (case.submitter or {}).get("submitter_email")
        or (case.submitter or {}).get("email")
        or _("Ei tiedossa"),
    }
    if case.case_type in {"account_deletion_request", developer_requests.CASE_TYPE}:
        case_data["submitter_label"] = _account_owner_label(case.submitter_id)

    # Handle different case types
    if case.case_type == "new_demo" and case.demo_id:
        demo = mongo.demonstrations.find_one({"_id": _safe_objectid(case.demo_id)})
        submitter = mongo.submitters.find_one({"demonstration_id": _safe_objectid(case.demo_id)})
        case_data["demo"] = _stringify_demo(demo)
        case_data["submitter"] = stringify_object_ids(submitter) if submitter else {}

    elif case.case_type == "demo_error_report":
        demo = mongo.demonstrations.find_one({"_id": _safe_objectid(case.demo_id)}) if case.demo_id else None
        case_data["demo"] = _stringify_demo(demo)
        case_data["error_report"] = stringify_object_ids(case.error_report or {})

    elif case.case_type == "demo_edit_suggestion":
        demo = mongo.demonstrations.find_one({"_id": _safe_objectid(case.demo_id)}) if case.demo_id else None
        case_data["demo"] = _stringify_demo(demo)
        suggestion = _suggestion_for_case(case) or {}
        status = suggestion.get("status") or "new"
        can_edit_demo = _can_edit_suggested_demo(demo)
        if not can_edit_demo:
            _hide_suggestion_reporter(case)
            case_data["submitter_label"] = _("Ei tiedossa")
        case_data["demo_suggestion"] = {
            "can_edit_demo": can_edit_demo,
            "found": bool(suggestion),
            "id": str(suggestion.get("_id") or ""),
            "fields": sorted((suggestion.get("suggested_fields") or {}).keys()),
            "comment": (suggestion.get("reporter_comment") or "") if can_edit_demo else "",
            "reporter_email": (suggestion.get("reporter_email") or "") if can_edit_demo else "",
            "created_at": suggestion.get("created_at"),
            "status": status,
            "status_label": {
                "applied": _("Hyväksytty"),
                "rejected": _("Hylätty"),
                "closed": _("Suljettu"),
            }.get(status, _("Odottaa käsittelyä")),
        }

    elif case.case_type == "organization_edit_suggestion":
        from mielenosoitukset_fi.admin.admin_org_bp import _can_edit_organization
        from mielenosoitukset_fi.utils.content_formatting import safe_href
        from mielenosoitukset_fi.utils import org_suggestion_cases

        suggestion = org_suggestion_cases.suggestion_for_case(mongo, case) or {}
        org_id = case.organization_id or suggestion.get("organization_id")
        org = mongo.organizations.find_one({"_id": _safe_objectid(org_id)}) if org_id else None
        labels = {"name": _("Nimi"), "description": _("Kuvaus"), "website": _("Verkkosivusto"),
                  "email": _("Sähköposti"), "logo": _("Logo"), "social_media_links": _("Sosiaalinen media")}

        def _shown(value):
            if isinstance(value, dict):
                return ", ".join(f"{key}: {safe_href(url) or '-'}" for key, url in value.items())
            return value

        changes = []
        for key, new_val in (suggestion.get("fields") or {}).items():
            old_val = (org or {}).get(key)
            if new_val != old_val:
                changes.append({"field": labels.get(key, key), "old": _shown(old_val), "new": _shown(new_val)})
        state = (suggestion.get("status") or {}).get("state") or "pending"
        case_data["organization"] = stringify_object_ids(org) if org else {}
        case_data["changes"] = changes
        case_data["org_suggestion"] = {
            "found": bool(suggestion),
            "id": str(suggestion.get("_id") or ""),
            "org_id": str(org_id or ""),
            "state": state,
            "state_label": {
                "applied": _("Hyväksytty"),
                "partially_applied": _("Osittain hyväksytty"),
                "rejected": _("Hylätty"),
                "in_review": _("Käsittelyssä"),
            }.get(state, _("Odottaa käsittelyä")),
            "decided": state in org_suggestion_cases.DECIDED_STATES,
            "can_review": bool(org) and _can_edit_organization(current_user, org),
        }

    elif case.case_type in {"demo_cancellation_request", "demo_cancelled"} and case.demo_id:
        demo = mongo.demonstrations.find_one({"_id": _safe_objectid(case.demo_id)})
        case_data["demo"] = _stringify_demo(demo)
        case_data["cancellation"] = {
            "reason": (case.meta or {}).get("reason")
            or (demo or {}).get("cancellation_reason"),
            "requested_at": (demo or {}).get("cancellation_requested_at"),
            "requested_by": (demo or {}).get("cancellation_requested_by")
            or (case.meta or {}).get("requested_by"),
            "source": (demo or {}).get("cancellation_request_source")
            or (case.meta or {}).get("source")
            or ((case.meta or {}).get("cancelled_by") or {}).get("source"),
            "cancelled": bool((demo or {}).get("cancelled")),
            "cancelled_at": (demo or {}).get("cancelled_at"),
        }

    elif case.case_type == "support_ticket":
        from copy import deepcopy
        suggestion = deepcopy(case.suggestion or {})
        ticket_files.annotate(mongo, {"type": case.case_type, "meta": case.meta, "suggestion": suggestion})
        ticket_meta = (case.meta or {}).get("ticket", {})
        messages = suggestion.get("messages") or []
        case_data["support_ticket"] = {
            "subject": ticket_meta.get("subject") or suggestion.get("subject") or _("(ei aihetta)"),
            "message": suggestion.get("message") or _("(ei viestiä)"),
            "attachments": suggestion.get("attachments", []),
            "html_message": suggestion.get("html_message") or "",
            "received_at": case.created_at,
            "source": ticket_meta.get("source", "email"),
            "message_id": ticket_meta.get("message_id"),
            "from_wrapper": ticket_meta.get("from_wrapper", False),
            "submitter_email": (case.submitter or {}).get("submitter_email"),
            "followups": [message for message in messages if message.get("direction") != "out"],
            "outgoing_replies": [message for message in reversed(messages) if message.get("direction") == "out"],
        }
        case_data["urgent"] = bool((case.meta or {}).get("urgent"))
        # Linked objects: when an admin acts on the request (e.g. creates a
        # demo), the created entity is linked back to the ticket.
        if case.demo_id:
            demo = mongo.demonstrations.find_one({"_id": _safe_objectid(case.demo_id)})
            case_data["demo"] = _stringify_demo(demo)
        if case.organization_id:
            org = mongo.organizations.find_one({"_id": _safe_objectid(case.organization_id)})
            case_data["organization"] = stringify_object_ids(org) if org else {}

    elif case.case_type == applications.CASE_TYPE:
        application = mongo.city_admin_applications.find_one({"_id": _safe_objectid((case.meta or {}).get("application_id"))})
        if application:
            activism = application.get("activism") or {}
            case_data["application"] = {
                "status": application.get("status"),
                "status_label": applications.STATUS_LABELS.get(application.get("status"), application.get("status")),
                "cities": applications.city_names(application.get("city_keys")),
                "about": application.get("about") or "",
                "active_cities": applications.city_names(activism.get("cities")),
                "organizations": activism.get("organizations") or "",
                "experience": applications.EXPERIENCE_LABELS.get(activism.get("experience"), "-"),
                "experience_details": activism.get("experience_details") or "",
                "references": application.get("references") or "",
                "created_at": application.get("created_at"),
                "user_id": str(application.get("user_id") or ""),
                "decision_statuses": [(key, applications.STATUS_LABELS[key]) for key in applications.DECISION_STATUSES],
            }

    elif case.case_type == developer_requests.CASE_TYPE:
        kind = (case.meta or {}).get("kind")
        collection = developer_requests.COLLECTIONS.get(kind)
        req = mongo[collection].find_one({"_id": _safe_objectid((case.meta or {}).get("request_id"))}) if collection else None
        if req:
            user_doc = mongo.users.find_one({"_id": req.get("user_id")}, {"username": 1}) or {}
            app_doc = mongo.developer_apps.find_one({"_id": req.get("app_id")}, {"name": 1}) if kind == "scope" and req.get("app_id") else None
            case_data["developer_request"] = {
                "kind": kind,
                "status": req.get("status") or "pending",
                "reason": req.get("reason") or "",
                "scopes": req.get("scopes") or [],
                "current_scopes": req.get("current_scopes") or [],
                "app_name": (app_doc or {}).get("name") or "",
                "username": user_doc.get("username") or "",
                "user_id": str(req.get("user_id") or ""),
                "requested_at": req.get("requested_at"),
                "decision_reason": req.get("decision_reason") or "",
            }

    notice_doc = mongo.cases.find_one({"_id": case._id}, {"notified_users": 1, "notified_at": 1}) or {}
    case_data["notified_users"] = notice_doc.get("notified_users") or []
    case_data["notified_at"] = notice_doc.get("notified_at")
    try:
        from mielenosoitukset_fi.emailer.open_tracking import opens_for_case
        opens = opens_for_case(mongo, case._id)
    except Exception:
        opens = {}
    for notified in case_data["notified_users"]:
        notified["opened"] = opens.get(str(notified.get("user_id")))

    link = getattr(g, "case_link", None)
    demo_for_rights = mongo.demonstrations.find_one({"_id": _safe_objectid(case.demo_id)}) if case.demo_id else None
    can_decide_demo = bool(
        case.case_type == "new_demo" and demo_for_rights
        and has_demo_approval_permission(current_user, demo_for_rights)
    )
    link_factor = None
    # The email link, and an approver without case rights, see what is needed to
    # decide: no submitter contact details, notes, history or other admins.
    restricted = bool(link) or not can_access_case(current_user, "VIEW_CASE", case._id)
    # An organisation admin reads its own cases without other people's contact
    # details: submitter, reporters and the notified admins stay hidden.
    org_view = not restricted and is_org_scope_only(current_user, "VIEW_CASE", case._id)
    if restricted or org_view:
        case_data["submitter"] = {}
        case_data["submitter_label"] = _("Piilotettu")
    if org_view:
        case_data["notified_users"] = []
        case_data["notified_at"] = None
        _hide_suggestion_reporter(case)
        if case_data.get("demo_suggestion"):
            case_data["demo_suggestion"]["reporter_email"] = ""
            case_data["demo_suggestion"]["comment"] = ""
        if case_data.get("error_report"):
            case_data["error_report"] = {
                key: value for key, value in case_data["error_report"].items()
                if key not in {"user", "ip", "reporter_email", "email", "user_agent"}
            }
        if case_data.get("cancellation"):
            case_data["cancellation"]["requested_by"] = None
        # Moderators' internal notes and names stay with moderators; the
        # organisation sees its own notes and what happened, not who did it.
        case.action_logs = [entry for entry in (case.action_logs or []) if entry.get("org_note")]
        case.case_history = [{**event, "user": None} for event in (case.case_history or [])]
    submitter_questions = None
    if (case.case_type in case_questions.TYPE_LABELS and case.case_type not in case_questions.EXCLUDED_TYPES and not link and not restricted and not org_view
            and can_access_case(current_user, "EDIT_CASE", case._id)):
        raw = mongo.cases.find_one({"_id": case._id}) or {}
        active = case_questions.active_link(mongo, case._id)
        submitter_questions = {
            "enabled": case_questions.is_enabled(),
            "can_ask": case_questions.can_ask(raw) and bool(case_questions.submitter_email(mongo, raw)),
            "state": (raw.get("meta") or {}).get("info_state"),
            "link_expires_at": (active or {}).get("expires_at"),
            "max_length": case_questions.MAX_BODY,
            "messages": list(reversed(list(mongo.case_questions.find({"case_id": case._id}).sort([("created_at", -1), ("_id", -1)]).limit(200)))),
        }
    if link:
        from mielenosoitukset_fi.utils import case_links

        link_factor = case_links.second_factor(mongo, current_user)
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}cases/case.html",
        case=case,
        case_data=case_data,
        submitter_questions=submitter_questions,
        case_link_mode=bool(link),
        restricted_view=restricted,
        link_factor=link_factor,
        link_ended=bool(link and link["ended"]),
        can_decide_demo=can_decide_demo,
        can_edit_case=False if link else can_access_case(current_user, "EDIT_CASE", case._id),
        can_add_note=False if link else can_access_case(current_user, "EDIT_CASE", case._id, org_notes=True),
        org_view=org_view,
        global_case_controls=False if link else global_case_permission(current_user, "EDIT_CASE"),
        escalation_level=_esc.current_level(case.meta),
        escalation_name=_esc.LEVEL_NAMES[_esc.current_level(case.meta)],
        escalate_label=_esc.ask_label(mongo, case.meta),
        can_escalate_case=_esc.can_escalate(case.meta, current_user),
        can_take_down=_can_take_down(case_data.get("demo")),
        undo_deadline=_undo_deadline(case_data.get("demo")),
        take_down_review=_take_down_review(case_data.get("demo")),
        take_down_second_admin=_take_down_second_admin(),
        reject_reasons=case_reasons.reject_choices(
            mongo, mongo.demonstrations.find_one({"_id": ObjectId(str(case.demo_id))}) if case.demo_id and ObjectId.is_valid(str(case.demo_id)) else None),
        close_reasons=case_reasons.choices(case_reasons.CLOSE_KEYS),
        can_read_rules=moderation_rules.can_read(current_user),
        rule_choices=moderation_rules.choices(mongo) if not link and moderation_rules.can_read(current_user) else [],
        ai_precheck=None if link or restricted else _latest_ai_precheck(case),
    )


# --- Add internal note/action ---
@admin_case_bp.route("/<case_id>/add_action/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", allow_city=True, org_notes=True)
def add_action(case_id):
    case = Case.get(case_id)
    if not case:
        abort(404)

    action_type = request.form.get("action_type")
    reason = request.form.get("reason", "").strip()

    if not action_type or not reason:
        flash_message(_("Täytä kaikki kentät."), "warning")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    # Append action log to the case
    action_entry = {
        "user": current_user.username,
        "action_type": action_type,
        "reason": reason,
        "timestamp": utcnow()
    }
    rule_slug = request.form.get("rule_slug", "")
    if rule_slug:
        if not moderation_rules.can_read(current_user):
            abort(403)
        try:
            action_entry["rule"] = moderation_rules.rule_ref(mongo, rule_slug)
        except moderation_rules.RuleError as error:
            flash_message(str(error), "warning")
            return redirect(url_for("admin_case.single_case", case_id=case_id))
    if is_org_scope_only(current_user, "VIEW_CASE", ObjectId(case_id)):
        # Written by an organisation admin: shown to the organisation too.
        action_entry["org_note"] = True
        action_entry["organization_ids"] = [
            str(org_id) for org_id in managed_organization_ids(current_user)
        ]

    mongo.cases.update_one(
        {"_id": ObjectId(case_id)},
        {"$push": {"action_logs": action_entry}}
    )

    log_admin_action_V2(f"{current_user.username} lisäsi toimenpiteen: {action_type} ({reason})", case_id)
    flash_message(_("Merkintä lisätty!"), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


# --- Link ticket to action (demo / organization) ---
@admin_case_bp.route("/<case_id>/link_demo/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", allow_city=True)
def link_demo(case_id):
    case = Case.get(case_id)
    if not case:
        abort(404)

    demo_id = request.form.get("demo_id", "").strip()
    if not demo_id or not ObjectId.is_valid(demo_id):
        flash_message(_("Valitse tai kirjoita kelvollinen mielenosoituksen tunniste."), "warning")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    demo = mongo.demonstrations.find_one({"_id": ObjectId(demo_id)}, {"title": 1})
    if not demo:
        flash_message(_("Mielenosoitusta ei löytynyt annetulla tunnisteella."), "error")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    if not global_case_permission(current_user, "EDIT_CASE"):
        scoped_demo_ids = case_scope_query(current_user, "EDIT_CASE")["$or"][0]["demo_id"]["$in"]
        if ObjectId(demo_id) not in scoped_demo_ids:
            abort(403)

    case.demo_id = ObjectId(demo_id)
    case._touch()
    case._add_history_entry({
        "timestamp": utcnow(),
        "action": "Linked to demo",
        "user": current_user.username,
        "mech_action": "link_demo",
        "metadata": {"demo_id": demo_id, "demo_title": demo.get("title")},
    })
    case.add_action("link_demo", current_user.username,
                    note=_("Liitetty mielenosoitukseen: %(title)s") % {"title": demo.get("title")})

    log_admin_action_V2(f"{current_user.username} liitti tapauksen {case.running_num} mielenosoitukseen: {demo.get('title')} ({demo_id})", case_id)
    flash_message(_("Mielenosoitus liitetty tukipyyntöön."), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


@admin_case_bp.route("/<case_id>/unlink_demo/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE")
def unlink_demo(case_id):
    case = Case.get(case_id)
    if not case:
        abort(404)

    removed_id = case.demo_id
    case.demo_id = None
    case._touch()
    case._add_history_entry({
        "timestamp": utcnow(),
        "action": "Unlinked demo",
        "user": current_user.username,
        "mech_action": "unlink_demo",
        "metadata": {"demo_id": str(removed_id) if removed_id else None},
    })
    case.add_action("unlink_demo", current_user.username, note=_("Poistettu mielenosoituslinkki."))

    log_admin_action_V2(f"{current_user.username} poisti mielenosoituslinkin tapauksesta {case.running_num}", case_id)
    flash_message(_("Mielenosoituslinkki poistettu."), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


@admin_case_bp.route("/<case_id>/link_org/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE")
def link_org(case_id):
    case = Case.get(case_id)
    if not case:
        abort(404)

    org_id = request.form.get("organization_id", "").strip()
    if not org_id or not ObjectId.is_valid(org_id):
        flash_message(_("Valitse tai kirjoita kelvollinen organisaation tunniste."), "warning")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    org = mongo.organizations.find_one({"_id": ObjectId(org_id)}, {"name": 1})
    if not org:
        flash_message(_("Organisaatiota ei löytynyt annetulla tunnisteella."), "error")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    case.organization_id = ObjectId(org_id)
    case._touch()
    case._add_history_entry({
        "timestamp": utcnow(),
        "action": "Linked to organization",
        "user": current_user.username,
        "mech_action": "link_org",
        "metadata": {"organization_id": org_id, "organization_name": org.get("name")},
    })
    case.add_action("link_org", current_user.username,
                    note=_("Liitetty organisaatioon: %(name)s") % {"name": org.get("name")})

    log_admin_action_V2(f"{current_user.username} liitti tapauksen {case.running_num} organisaatioon: {org.get('name')} ({org_id})", case_id)
    flash_message(_("Organisaatio liitetty tukipyyntöön."), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


@admin_case_bp.route("/<case_id>/unlink_org/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE")
def unlink_org(case_id):
    case = Case.get(case_id)
    if not case:
        abort(404)

    removed_id = case.organization_id
    case.organization_id = None
    case._touch()
    case._add_history_entry({
        "timestamp": utcnow(),
        "action": "Unlinked organization",
        "user": current_user.username,
        "mech_action": "unlink_org",
        "metadata": {"organization_id": str(removed_id) if removed_id else None},
    })
    case.add_action("unlink_org", current_user.username, note=_("Poistettu organisaatiolinkki."))

    log_admin_action_V2(f"{current_user.username} poisti organisaatiolinkin tapauksesta {case.running_num}", case_id)
    flash_message(_("Organisaatiolinkki poistettu."), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


from flask import jsonify, request, abort
from flask_login import login_required, current_user
from bson import ObjectId
from datetime import datetime

@admin_case_bp.route("/<case_id>/reply/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", allow_city=True)
def reply_to_ticket(case_id):
    """Send an admin reply to a support ticket's submitter via email."""
    case = Case.get(case_id)
    if not case or case.case_type != "support_ticket":
        abort(404)

    from mielenosoitukset_fi.scripts.process_support_tickets import queue_admin_reply

    message = (request.form.get("reply_message") or "").strip()
    if not message:
        flash_message(_("Kirjoita vastaus ennen lähettämistä."), "warning")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    submitter = (case.submitter or {}).get("submitter_email") or ""
    if not submitter:
        flash_message(_("Tukipyynnöllä ei ole lähettäjän sähköpostiosoitetta."), "error")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    case_doc = mongo.cases.find_one({"_id": ObjectId(case_id)})
    if not case_doc:
        abort(404)

    admin_label = getattr(current_user, "username", None) or str(current_user)

    try:
        queue_admin_reply(
            email_sender,
            current_app.config,
            case_doc,
            reply_to=submitter,
            message=message,
            admin_label=admin_label,
            require_acknowledged=True,
        )
    except Exception:
        logger.exception("Failed to queue support ticket reply for case %s", case_id)
        flash_message(_("Vastauksen jonotusta tai kirjausta ei voitu vahvistaa. Älä lähetä vastausta uudelleen ennen kuin jonon ja tukipyynnön tila on tarkistettu."), "warning")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    log_admin_action_V2(f"{current_user.username} lisäsi vastauksen tukipyynnön {case.running_num} lähetysjonoon ({submitter})", case_id)
    flash_message(_("Vastaus lisätty lähetysjonoon. Toimitusta ei ole vielä vahvistettu."), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


@admin_case_bp.route("/<case_id>/ask_submitter/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", allow_city=True)
def ask_submitter(case_id):
    """Ask the submitter of a demonstration for more information (issue #976)."""
    if getattr(g, "case_link", None):
        # The e-mail link of a case only decides its demonstration; it never writes to the submitter.
        abort(403)
    back = redirect(url_for("admin_case.single_case", case_id=case_id) + "#submitter-questions")
    if not case_questions.is_enabled():
        abort(404)
    case_doc = mongo.cases.find_one({"_id": ObjectId(case_id)})
    if not case_doc:
        abort(404)
    author = {"id": current_user._id, "label": getattr(current_user, "username", None) or str(current_user)}
    messages = {
        "empty": _("Kirjoita viesti ennen lähettämistä."),
        "too_long": _("Viesti on liian pitkä."),
        "not_available": _("Tähän tapaukseen ei voi lähettää viestiä ilmoittajalle."),
        "no_recipient": _("Ilmoittajan sähköpostiosoitetta ei löydy."),
        "duplicate": _("Sama viesti lähetettiin juuri. Tarkista tapauksen tila ennen uutta yritystä."),
        "rate_limited": _("Tähän tapaukseen on lähetetty tänään jo enimmäismäärä viestejä. Yritä huomenna uudelleen."),
        "busy": _("Toinen viesti on juuri lähdössä tähän tapaukseen. Yritä hetken kuluttua uudelleen."),
        "queue_failed": _("Viestin jonotusta ei voitu vahvistaa. Mitään ei lähetetty."),
    }
    try:
        case_questions.ask(mongo, case_doc, author, request.form.get("question"), email_sender)
    except case_questions.QuestionError as error:
        flash_message(messages.get(error.code, _("Viestiä ei voitu lähettää.")), "warning")
        return back
    log_admin_action_V2(f"{current_user.username} esitti ilmoittajalle kysymyksen tapauksessa {case_doc.get('running_num')}", case_id)
    flash_message(_("Viesti lisätty lähetysjonoon. Toimitusta ei ole vielä vahvistettu."), "success")
    return back


@admin_case_bp.route("/<case_id>/revoke_submitter_link/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", allow_city=True)
def revoke_submitter_link(case_id):
    """End the submitter's access to the answer page."""
    if getattr(g, "case_link", None):
        abort(403)
    case_doc = mongo.cases.find_one({"_id": ObjectId(case_id)})
    if not case_doc:
        abort(404)
    author = {"id": current_user._id, "label": getattr(current_user, "username", None) or str(current_user)}
    if case_questions.revoke(mongo, case_doc, author):
        log_admin_action_V2(f"{current_user.username} peruutti ilmoittajan vastauslinkin tapauksessa {case_doc.get('running_num')}", case_id)
        flash_message(_("Vastauslinkki peruttu. Uusi viesti luo uuden linkin."), "success")
    else:
        flash_message(_("Voimassa olevaa vastauslinkkiä ei ole."), "info")
    return redirect(url_for("admin_case.single_case", case_id=case_id) + "#submitter-questions")


@admin_case_bp.route("/<case_id>/application_status/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", allow_city=True)
def set_application_status(case_id):
    """Record a decision. Local city admins can comment but only global admins decide."""
    if not global_case_permission(current_user, "EDIT_CASE"):
        abort(403)
    case = Case.get(case_id)
    if not case or case.case_type != applications.CASE_TYPE:
        abort(404)
    status = request.form.get("status", "")
    if status not in applications.DECISION_STATUSES:
        flash_message(_("Tuntematon tila."), "warning")
        return redirect(url_for("admin_case.single_case", case_id=case_id))
    if not applications.set_status(mongo, case._id, status, current_user.username):
        flash_message(_("Hakemusta ei löytynyt tai se on peruttu."), "error")
        return redirect(url_for("admin_case.single_case", case_id=case_id))
    log_admin_action_V2(f"{current_user.username} asetti kaupunkiadminhakemuksen tilaksi {status}", case_id)
    flash_message(_("Hakemuksen tila päivitetty."), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


@admin_case_bp.route("/<case_id>/developer_decision/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", allow_city=True)
def developer_decision(case_id):
    """Decide an API access or scope request. Only global user admins decide."""
    if not global_case_permission(current_user, "EDIT_CASE") or not current_user.has_permission("EDIT_USER"):
        abort(403)
    case_oid = _safe_objectid(case_id)
    ok, error = developer_requests.decide(
        mongo, case_oid, request.form.get("decision", ""), request.form.get("reason", ""),
        current_user.username, current_user._id,
    )
    if not ok:
        messages = {
            "unknown_decision": _("Tuntematon päätös."),
            "reason_required": _("Hylkäämiseen tarvitaan perustelu."),
            "already_decided": _("Pyyntö on jo käsitelty."),
            "not_found": _("Pyyntöä ei löytynyt."),
        }
        flash_message(messages.get(error, _("Päätöstä ei voitu tallentaa.")), "error")
        return redirect(url_for("admin_case.single_case", case_id=case_id))
    log_admin_action_V2(
        {"event": "developer_request_decision", "entity_type": "case", "entity_id": str(case_id),
         "decision": request.form.get("decision"), "reason": (request.form.get("reason") or "").strip()},
        case_id,
    )
    flash_message(_("Päätös tallennettu."), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


@admin_case_bp.route("/<case_id>/close/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", allow_city=True)
def close_case(case_id):
    case = Case.get(case_id)
    if not case:
        return jsonify({"success": False, "error": "Tapausta ei löydy."}), 404

    if case.meta.get("closed", False):
        return jsonify({"success": False, "error": "Tapaus on jo suljettu."}), 400
    try:
        metadata, schema = case_reasons.parse_reason(
            request.get_json(silent=True), case_reasons.CLOSE_KEYS, mongo, case_id=case._id,
            allow_rules=moderation_rules.can_read(current_user),
            can_view_case=lambda other_id: can_access_case(current_user, "VIEW_CASE", other_id),
        )
    except case_reasons.ReasonError as error:
        return jsonify({"success": False, "error": str(error)}), 400

    closed_at = utcnow()
    case._add_history_entry({
        "timestamp": closed_at,
        "action": "Tapaus suljettu",
        "user": current_user.username,
        "mech_action": "close_case",
        "metadata": {**metadata, "permitted_by": current_user.username},
        "meta_schema": {**schema, "permitted_by": "string"},
    })

    mongo.cases.update_one(
        {"_id": ObjectId(case_id)},
        {"$set": {"meta.closed": True, "meta.closed_reason": metadata["reason"],
                  "meta.closed_at": closed_at, "updated_at": closed_at}}
    )

    flash_message(_("Tapaus suljettu."), "success")

    return jsonify({"success": True, "message": "Tapaus suljettu onnistuneesti."})


@admin_case_bp.route("/<case_id>/reopen/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", allow_city=True)
def reopen_case(case_id):
    case = Case.get(case_id)
    if not case:
        return jsonify({"success": False, "error": "Tapausta ei löydy."}), 404

    reason = (request.json.get("reason") or "").strip()
    if not case.meta.get("closed", False):
        return jsonify({"success": False, "error": "Tapaus ei ole suljettu."}), 400
    if not reason:
        return jsonify({"success": False, "error": "Syytä ei annettu."}), 400

    case._add_history_entry({
        "timestamp": utcnow(),
        "action": "Tapaus avattu uudelleen",
        "user": current_user.username,
        "mech_action": "reopen_case",
        "metadata": {
            "reason": reason,
            "permitted_by": current_user.username
        },
        "meta_schema": {"reason": "string", "permitted_by": "string"}
    })

    mongo.cases.update_one(
        {"_id": ObjectId(case_id)},
        {"$set": {"meta.closed": False, "updated_at": utcnow()}, "$unset": {"meta.closed_reason": "", "meta.closed_at": ""}}
    )

    flash_message(_("Tapaus avattu uudelleen."), "success")

    return jsonify({"success": True, "message": "Tapaus avattu uudelleen onnistuneesti."})



# --- Update demo info ---
@admin_case_bp.route("/<case_id>/update_demo/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE")
def update_demo(case_id):
    case = Case.get(case_id)
    if not case or case.case_type != "new_demo" or not case.demo_id:
        abort(404)

    demo = mongo.demonstrations.find_one({"_id": ObjectId(case.demo_id)})
    if not demo:
        flash_message(_("Demoa ei löytynyt."), "danger")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    name = request.form.get("name", demo.get("name", ""))
    date = request.form.get("date", demo.get("date", ""))
    description = request.form.get("description", demo.get("description", ""))

    mongo.demonstrations.update_one(
        {"_id": ObjectId(case.demo_id)},
        {"$set": {"name": name, "date": date, "description": description, "updated_at": utcnow()}}
    )
    public_cache.invalidate_public_demo(case.demo_id)

    log_admin_action_V2(f"{current_user.username} päivitti demoa: {demo['_id']}", case_id)
    flash_message(_("Demo päivitetty!"), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


# --- Update organization suggestion ---
@admin_case_bp.route("/<case_id>/update_org_suggestion/", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE")
def update_org_suggestion(case_id):
    case = Case.get(case_id)
    if not case or case.case_type != "organization_edit_suggestion" or not case.organization_id:
        abort(404)

    suggestion = request.form.get("suggestion", "").strip()
    if not suggestion:
        flash_message(_("Täytä muutosluonnos."), "warning")
        return redirect(url_for("admin_case.single_case", case_id=case_id))

    mongo.cases.update_one(
        {"_id": ObjectId(case_id)},
        {"$set": {"suggestion": suggestion}}
    )

    log_admin_action_V2(f"{current_user.username} päivitti organisaation muutosluonnosta", case_id)
    flash_message(_("Muutosluonnos päivitetty!"), "success")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


# --- Delete an action note ---
@admin_case_bp.route("/<case_id>/delete_action/<action_idx>/", methods=["POST"])
@login_required
@admin_required
@case_permission("DELETE_CASE")
def delete_action(case_id, action_idx):
    case = Case.get(case_id)
    if not case or not case.action_logs:
        abort(404)

    try:
        action_idx = int(action_idx)
        if 0 <= action_idx < len(case.action_logs):
            removed = case.action_logs[action_idx]
            mongo.cases.update_one(
                {"_id": ObjectId(case_id)},
                {"$pull": {"action_logs": removed}}
            )
            log_admin_action_V2(f"{current_user.username} poisti merkinnän: {removed}", case_id)
            flash_message(_("Merkintä poistettu."), "success")
    except (ValueError, IndexError):
        flash_message(_("Virheellinen indeksi."), "danger")

    return redirect(url_for("admin_case.single_case", case_id=case_id))



def _link_gate(demo, *, actions=None, action=None):
    """Extra checks when the request comes through the case's email link.

    Returns ``(json, status)`` to refuse, or ``None`` to go on. The link may
    only approve, reject or escalate its own pending demonstration, the same
    way as before; two-factor accounts give their code, passkey-only accounts
    log in. A login session is not affected.
    """
    link = getattr(g, "case_link", None)
    if not link:
        return None
    from mielenosoitukset_fi.admin.admin_demo_bp import _CASE_LINK_ERRORS
    from mielenosoitukset_fi.utils import case_links

    if actions is not None and action not in actions:
        return {"error": _("Tämä toiminto vaatii kirjautumisen.")}, 403
    if not has_demo_approval_permission(current_user, demo):
        return {"error": _(_CASE_LINK_ERRORS["no_rights"][1])}, 403
    try:
        case_links.require_second_factor(mongo, link, current_user)
        if case_links.second_factor(mongo, current_user) == "totp":
            payload = request.get_json(silent=True) or {}
            case_links.check_code(mongo, link["doc"], current_user, payload.get("code"))
    except case_links.CaseLinkError as exc:
        code, message = _CASE_LINK_ERRORS.get(exc.code, (400, "Vahvistus epäonnistui."))
        return {"error": _(message)}, code
    return None


def _decision_failed(result):
    """The decision routes answer with an error status when nothing was decided."""
    response = result[0] if isinstance(result, tuple) else result
    status = result[1] if isinstance(result, tuple) else getattr(response, "status_code", 200)
    return (response, status) if status >= 400 else None


def _link_done():
    """A decision ends the link; the page stays readable, the buttons stay away."""
    link = getattr(g, "case_link", None)
    if link:
        mongo.magic_links.update_one({"_id": link["doc"]["_id"]}, {"$set": {"used_at": utcnow()}})

@admin_case_bp.route("/<case_id>/demo_action", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", approver=True)
def demo_action(case_id):
    from mielenosoitukset_fi.admin.admin_demo_bp import approve_demo, reject_demo
    
    case = Case.get(case_id)
    if not case or case.case_type != "new_demo" or not case.demo_id:
        abort(404)

    data = request.get_json()
    if not data or "action" not in data:
        return jsonify({"error": _("Virheellinen pyyntö.")}), 400

    demo = mongo.demonstrations.find_one({"_id": ObjectId(case.demo_id)})
    if not demo:
        return jsonify({"error": _("Mielenosoitusta ei löytynyt.")}), 404

    refused = _link_gate(demo, actions={"accept", "reject"}, action=data["action"])
    if refused:
        return jsonify(refused[0]), refused[1]
    if data["action"] in {"accept", "reject"}:
        from mielenosoitukset_fi.utils import case_escalation as esc

        if esc.current_level(case.meta) >= 1 and not getattr(current_user, "global_admin", False):
            return jsonify({"error": _("Tapaus on siirretty ylemmälle tasolle. Päätöksen tekee se taso.")}), 403

    response_status = ""
    # A decision made only because of the organisations' approval right is marked in the case history.
    right_names = []
    if data["action"] in {"accept", "reject", "undo_approval"}:
        from mielenosoitukset_fi.utils import org_approval_right
        from mielenosoitukset_fi.utils.wrappers import has_site_demo_approval_permission

        if not has_site_demo_approval_permission(current_user, demo):
            right_names = org_approval_right.approving_names(current_user, demo)

    if data["action"] == "accept":
        failed = _decision_failed(approve_demo(demo_id=case.demo_id))
        if failed:
            return failed
        _link_done()
        response_status = "accepted"

    elif data["action"] == "reject":
        try:
            metadata, schema = case_reasons.parse_reason(
                data, case_reasons.REJECT_KEYS, mongo, demo_id=case.demo_id,
                allow_rules=moderation_rules.can_read(current_user),
            )
        except case_reasons.ReasonError as error:
            return jsonify({"error": str(error)}), 400

        failed = _decision_failed(reject_demo(demo_id=case.demo_id))
        if failed:
            return failed
        _link_done()
        response_status = "rejected"
        now = utcnow()
        mongo.cases.update_one(
            {"_id": case._id},
            {
                "$push": {
                    "action_logs": {
                        "user": current_user.username,
                        "action_type": "reject_reason",
                        "reason": metadata["reason"],
                        "timestamp": now,
                        **({"rule": metadata["rule"]} if metadata.get("rule") else {}),
                    },
                    "case_history": {
                        "timestamp": now,
                        "action": "Mielenosoitus hylätty",
                        "user": current_user.username,
                        "mech_action": "reject_demo",
                        "metadata": metadata,
                        "meta_schema": schema,
                    },
                },
                "$set": {"updated_at": now},
            },
        )

    elif data["action"] in {"take_down", "confirm_take_down", "cancel_take_down"}:
        from mielenosoitukset_fi.admin.admin_demo_bp import _take_down_action

        body, code = _take_down_action(case.demo_id, data, source="case_take_down")
        if code != 200:
            return jsonify(body), code
        flash_message(body["message"], "success")
        return jsonify({"success": True, "status": body["status"]})

    elif data["action"] == "undo_approval":
        from mielenosoitukset_fi.demonstrations.decisions import UndoWindowClosed, undo_demo_approval
        from mielenosoitukset_fi.admin.utils import capture_actor_context
        from mielenosoitukset_fi.utils.wrappers import has_demo_approval_permission

        if not has_demo_approval_permission(current_user, demo):
            return jsonify({"error": _("Käyttöoikeutesi eivät riitä perumaan hyväksyntää.")}), 403
        try:
            undo_demo_approval(mongo, case.demo_id, actor=capture_actor_context(), source="case_undo_approval")
        except UndoWindowClosed:
            return jsonify({"error": _("Hyväksyntää ei voi enää perua. Käytä tarvittaessa Poista julkaisusta.")}), 409
        response_status = "pending"

    else:
        return jsonify({"error": _("Tuntematon toiminto.")}), 400
    if right_names:
        mongo.cases.update_one({"_id": case._id}, {"$push": {"case_history": {
            "timestamp": utcnow(),
            "action": "Päätös tehty organisaation " + ", ".join(right_names) + " hyväksymisoikeudella",
            "user": current_user.username, "mech_action": "org_right_decision",
            "metadata": {"organizations": right_names}, "meta_schema": {"organizations": "list"}}}})
    flash_message(_("Mielenosoituksen tila päivitettiin."), "success")
    return jsonify({"success": True, "status": response_status})


@admin_case_bp.route("/<case_id>/approve_cancellation", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE")
def approve_cancellation(case_id):
    case = Case.get(case_id)
    if not case or case.case_type != "demo_cancellation_request" or not case.demo_id:
        abort(404)

    demo = mongo.demonstrations.find_one({"_id": ObjectId(case.demo_id)})
    if not demo:
        return jsonify({"success": False, "error": "Mielenosoitusta ei löydy."}), 404

    if demo.get("cancelled"):
        return jsonify({"success": True, "status": "already_cancelled"})

    payload = request.get_json(silent=True) or {}
    reason = (payload.get("reason") or demo.get("cancellation_reason") or case.meta.get("reason"))

    try:
        cancel_demo(
            demo,
            cancelled_by={
                "user": current_user.username,
                "source": "admin_case",
                "official_contact": True,
            },
            reason=reason,
            create_case=False,
        )
    except Exception:
        logger.exception("Failed to approve cancellation for case %s", case_id)
        return jsonify({"success": False, "error": "Peruutuksen hyväksyntä epäonnistui."}), 500

    timestamp = utcnow()
    mongo.cases.update_one(
        {"_id": case._id},
        {
            "$set": {
                "meta.closed": True,
                "meta.cancellation_status": "accepted",
                "meta.closed_at": timestamp,
                "meta.resolved_by": current_user.username,
                "updated_at": timestamp,
            },
            "$push": {
                "case_history": {
                    "timestamp": timestamp,
                    "action": "cancellation_accepted",
                    "mech_action": "approve_cancellation",
                    "user": current_user.username,
                    "metadata": {"reason": reason},
                },
                "action_logs": {
                    "user": current_user.username,
                    "action_type": "approve_cancellation",
                    "reason": reason or "Hyväksytty ilman erillistä perustetta",
                    "timestamp": timestamp,
                },
            },
        },
    )

    flash_message(_("Peruutus hyväksytty ja mielenosoitus merkitty perutuksi."), "success")
    return jsonify({"success": True, "status": "cancelled"})

@admin_case_bp.route("/<case_id>/decline_cancellation", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE")
def decline_cancellation(case_id):
    """Keep the demo and close the cancellation request with the admin's reason."""
    case = Case.get(case_id)
    if not case or case.case_type != "demo_cancellation_request":
        abort(404)
    reason = (request.form.get("reason") or "").strip()[:1000]
    if not reason:
        flash_message(_("Kirjoita syy, miksi peruutuspyyntö hylätään."), "warning")
        return redirect(url_for("admin_case.single_case", case_id=case_id))
    timestamp = utcnow()
    result = mongo.cases.update_one(
        {"_id": case._id, "meta.closed": {"$ne": True}},
        {
            "$set": {
                "meta.closed": True,
                "meta.closed_reason": "Peruutuspyyntö hylätty",
                "meta.closed_at": timestamp,
                "meta.cancellation_status": "declined",
                "meta.resolved_by": current_user.username,
                "updated_at": timestamp,
            },
            "$push": {
                "case_history": {
                    "timestamp": timestamp,
                    "action": "Peruutuspyyntö hylätty",
                    "mech_action": "decline_cancellation",
                    "user": current_user.username,
                    "metadata": {"reason": reason},
                    "meta_schema": {"reason": "string"},
                },
                "action_logs": {
                    "timestamp": timestamp,
                    "admin": current_user.username,
                    "action_type": "decline_cancellation",
                    "note": reason,
                },
            },
        },
    )
    if result.modified_count:
        flash_message(_("Peruutuspyyntö hylätty. Mielenosoitus pysyy julkaistuna."), "success")
    else:
        flash_message(_("Tapaus on jo suljettu."), "info")
    return redirect(url_for("admin_case.single_case", case_id=case_id))


@admin_case_bp.route("/<case_id>/demo_escalate", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE", approver=True)
def demo_escalate(case_id):
    case = Case.get(case_id)
    if not case or case.case_type != "new_demo" or not case.demo_id:
        abort(404)

    demo = mongo.demonstrations.find_one({"_id": ObjectId(case.demo_id)})
    if not demo:
        return jsonify({"error": _("Mielenosoitusta ei löytynyt.")}), 404

    # Escalation only asks the next level to decide (second reviewer, then
    # Johtoryhmä). It must not change the demo's status: approve and reject go
    # through the decision service, and an already decided demo is not
    # silently returned to the pending queue.
    if demo.get("approved") or demo.get("rejected"):
        return jsonify({
            "error": _("Mielenosoituksesta on jo tehty päätös, joten sitä ei voi eskaloida."),
        }), 409

    from mielenosoitukset_fi.utils import case_escalation as esc

    refused = _link_gate(demo)
    if refused:
        return jsonify(refused[0]), refused[1]
    payload = request.get_json(silent=True) or {}
    try:
        reason = esc.clean_reason(payload.get("reason"))
    except esc.EscalationError:
        return jsonify({"error": _("Kirjoita lyhyt syy (5–500 merkkiä).")}), 400
    case_doc = mongo.cases.find_one({"_id": ObjectId(case_id)})
    try:
        link = getattr(g, "case_link", None)
        if link:
            from mielenosoitukset_fi.utils import case_links

            level = esc.escalate(
                mongo, case_doc, current_user, reason, authentication="case_link",
                second_factor=case_links.second_factor(mongo, current_user) or "none",
            )
        else:
            level = esc.escalate(mongo, case_doc, current_user, reason, authentication="login")
    except esc.EscalationError as exc:
        messages = {
            "top_level": _("Tapaus on jo Johtoryhmän arvioitavana. Ylempää tasoa ei ole."),
            "not_allowed": _("Vain täysi ylläpitäjä voi siirtää tapausta ylemmälle tasolle."),
            "changed": _("Tapauksen taso ehti muuttua. Lataa sivu uudelleen."),
        }
        return jsonify({"error": messages.get(exc.code, _("Eskalointi ei onnistunut."))}), 409

    flash_message(_("Tapaus siirretty eteenpäin: %(name)s.", name=esc.LEVEL_NAMES[level]), "warning")
    return jsonify({"success": True})

@admin_case_bp.route("/<case_id>/deescalate", methods=["POST"])
@login_required
@admin_required
@case_permission("EDIT_CASE")
def deescalate_case(case_id):
    """De-escalate a case back to normal processing with proper action log."""

    case = mongo.cases.find_one({"_id": ObjectId(case_id)})
    if not case:
        return jsonify({"success": False, "error": _("Tapausta ei löytynyt.")}), 404

    try:
        timestamp = utcnow()

        # Update the case: remove superior_needed and append logs
        mongo.cases.update_one(
            {"_id": ObjectId(case_id)},
            {
                "$set": {"meta.superior_needed": False, "meta.escalation_level": 0, "updated_at": timestamp},
                "$push": {
                    "case_history": {
                        "timestamp": timestamp,
                        "action": "Eskalointi poistettu",
                        "user": current_user.username,
                        "metadata": {},
                    },
                    "action_logs": {
                        "user": current_user.username,
                        "action_type": "deescalate",
                        "reason": "Case de-escalated by superior",
                        "timestamp": timestamp
                    }
                }
            }
        )

        #log_admin_action_V2(
        #    f"{current_user.username} de-escalated case {case_id}", case_id
        #)

        return jsonify({"success": True, "message": "Case de-escalated successfully."}), 200

    except Exception as e:
        logger.error(f"De-escalation failed for case {case_id}: {e}")
        return jsonify({"success": False, "error": _("Palvelimella tapahtui virhe.")}), 500
