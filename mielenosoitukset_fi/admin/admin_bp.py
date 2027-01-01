import os
import json
import re
import pytz
from mielenosoitukset_fi.background_jobs.labels import localize as localize_job, localize_run
from mielenosoitukset_fi.utils import job_changes as job_changes_store
from collections import defaultdict
from typing import Any, Dict
from mielenosoitukset_fi.utils.time_utils import utcnow
from mielenosoitukset_fi.utils.site_lock import site_locked
from datetime import datetime, timedelta, timezone, date
import requests
from flask_babel import _, get_locale
from werkzeug.exceptions import HTTPException

from bson.objectid import ObjectId
from flask import (
    Blueprint,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    session,
    send_file,
    url_for,
    stream_template,
    stream_with_context,
    jsonify,
    has_request_context,
)
from flask_login import (
    LoginManager,
    current_user,
    login_required,
    login_user,
    logout_user,
)

from mielenosoitukset_fi.users.models import User  # Import User model
from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.wrappers import (
    admin_required,
    global_permission_required,
    has_admin_access,
    has_global_permission,
    permission_required,
)
from mielenosoitukset_fi.utils.flashing import flash_message
from mielenosoitukset_fi.utils.city_assignment import NOT_ESCALATED_ASSIGNMENT_CLAUSE, CITY_ASSIGNMENT_FIELD
from mielenosoitukset_fi.utils.cities import normalize_city_key
from mielenosoitukset_fi.utils.variables import CITY_LIST
from mielenosoitukset_fi.utils.aggregate_analytics import bucket_keys
from mielenosoitukset_fi.utils.cache import cache
from mielenosoitukset_fi.utils.operational_metrics import collect_operational_metrics
from mielenosoitukset_fi.utils.ui_translation_catalog import (
    entry_state,
    get_catalog_entry,
    iter_catalog_entries,
    proposal_key,
    supported_ui_translation_locales,
    update_catalog_entry,
)
from mielenosoitukset_fi.utils.ui_translation_git_sync import (
    build_ui_translation_sync_branch_name,
)

from .pagination import build_admin_pagination, parse_admin_pagination
from .utils import AdminActParser, log_admin_action_V2, _ADMIN_TEMPLATE_FOLDER

# Timezone for rolling analytics into Helsinki-local buckets
HELSINKI_TZ = pytz.timezone("Europe/Helsinki")
# Constants
LOG_FILE_PATH = "app.log"

HELSINKI_TZ = pytz.timezone("Europe/Helsinki")


# Blueprint setup
admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

# Initialize MongoDB and Flask-Login
db_manager = DatabaseManager().get_instance()
mongo = db_manager.get_db()
ui_translation_proposals = mongo["ui_translation_proposals"]

login_manager = LoginManager()
login_manager.login_view = "users.auth.login"

from .utils import AdminActParser, log_admin_action_V2


def _get_job_manager_or_abort():
    job_manager = current_app.extensions.get("job_manager")
    if not job_manager:
        abort(503, _("Taustatehtävät eivät ole käytettävissä tässä ympäristössä."))
    return job_manager


def _is_limited_city_admin(user) -> bool:
    """Return whether the actor must stay in city-scoped admin surfaces."""
    if getattr(user, "role", None) in {"global_admin", "god"} or (
        hasattr(user, "has_site_wide_admin_reach") and user.has_site_wide_admin_reach()
    ):
        return False
    return bool(
        hasattr(user, "has_city_admin_scope_grants")
        and user.has_city_admin_scope_grants()
    )


def _admin_actor_context(user) -> dict | None:
    """Describe the authenticated actor's real administrative scope."""
    if not user or not getattr(user, "is_authenticated", False):
        return None

    role = getattr(user, "role", None)
    full_permission_check = getattr(user, "has_full_permissions", None)
    has_full_permissions = (
        full_permission_check()
        if callable(full_permission_check)
        else bool(full_permission_check)
    )
    if has_full_permissions:
        return {"kind": "global"}

    city_keys = []
    for grant in getattr(user, "admin_scope_grants", []) or []:
        if grant.get("scope_type") != "city" or not grant.get("permissions"):
            continue
        raw_keys = grant.get("scope_keys") or [grant.get("scope_key")]
        if isinstance(raw_keys, str):
            raw_keys = [raw_keys]
        city_keys.extend(
            key for key in (normalize_city_key(value) for value in raw_keys) if key
        )
    city_keys = list(dict.fromkeys(city_keys))
    if city_keys:
        city_names_by_key = {normalize_city_key(city): city for city in CITY_LIST}
        return {
            "kind": "city",
            "city_names": [
                city_names_by_key.get(key, key.replace("-", " ").title())
                for key in city_keys
            ],
        }

    translation_permissions = {
        "TRANSLATE_DEMO",
        "REVIEW_DEMO_TRANSLATIONS",
        "TRANSLATE_UI",
        "REVIEW_UI_TRANSLATIONS",
    }
    global_permissions = set(getattr(user, "global_permissions", []) or [])
    if role == "translator" or global_permissions.intersection(
        translation_permissions
    ):
        return {"kind": "translator"}

    organization_admin_memberships = [
        membership
        for membership in (getattr(user, "memberships", []) or [])
        if getattr(membership, "role", None) in {"admin", "owner"}
    ]
    if organization_admin_memberships:
        return {
            "kind": "organization",
            "organization_count": len(organization_admin_memberships),
        }

    return {"kind": "restricted"}


def _is_admin_shell_request() -> bool:
    """Return whether the current request serves the shared admin shell.

    The ``admin_actor_context`` value is only consumed by templates that extend
    the admin shell, and every admin shell route lives under the ``/admin`` URL
    prefix. Guarding here keeps public-page renders free of the lazy
    ``admin_scope_grants`` / ``memberships`` database lookups.
    """
    path = request.path
    return path == "/admin" or path.startswith("/admin/")


@admin_bp.app_context_processor
def inject_manual_help_link():
    """Link the admin sidebar to the manual section for the current view."""
    from . import manual_registry

    endpoint = request.endpoint or ""
    if not endpoint.startswith(("admin", "admin_")) or endpoint.startswith("admin.manual"):
        return {}
    target = manual_registry.help_target(endpoint)
    if not target:
        return {}
    try:
        return {"manual_help_url": manual_registry.page_url(*target)}
    except Exception:
        return {}


@admin_bp.app_context_processor
def inject_admin_actor_context():
    """Expose truthful role/scope context to the shared admin shell."""
    if (
        not has_request_context()
        or not getattr(current_user, "is_authenticated", False)
        or not _is_admin_shell_request()
    ):
        return {}
    return {
        "admin_actor_context": _admin_actor_context(current_user),
        "admin_locale": str(get_locale()),
        "can_view_volunteers": has_admin_access(current_user) and has_global_permission(current_user, "KAMPANJA"),
    }


@admin_bp.route("/language", methods=["POST"])
@login_required
def set_admin_language():
    locale = request.form.get("language")
    if locale not in current_app.config["BABEL_PUBLIC_LOCALES"]:
        abort(400)
    session["admin_locale"] = locale
    # Rebuild a registered admin GET route rather than redirecting to a form URL.
    path, _, query = request.form.get("next", "").partition("?")
    if path.startswith("/admin/") and not any(c in path + query for c in "\r\n\\"):
        try:
            endpoint, values = current_app.url_map.bind_to_environ(request.environ).match(path, method="GET")
        except HTTPException:
            pass
        else:
            location = url_for(endpoint, **values)
            if location.startswith("/admin/"):
                response = redirect(location, code=303)
                if query:
                    response.location += "?" + query
                return response
    return redirect(url_for("admin.admin_dashboard"), code=303)


def _require_global_admin_surface() -> None:
    if _is_limited_city_admin(current_user) or not current_user.has_site_wide_admin_reach():
        abort(403)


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


def _log_admin_event(event: str, **details):
    """Structured logging helper for admin blueprint actions."""
    payload = {
        "event": event,
        "module": "admin_bp",
    }
    if has_request_context():
        payload.update(
            {
                "path": request.path,
                "method": request.method,
                "endpoint": request.endpoint,
            }
        )

    try:
        actor_id = None
        actor_username = None
        actor_email = None
        if current_user and not getattr(current_user, "is_anonymous", True):
            actor_id = (
                getattr(current_user, "id", None)
                or getattr(current_user, "_id", None)
                or (current_user.get_id() if hasattr(current_user, "get_id") else None)
            )
            actor_username = getattr(current_user, "username", None)
            actor_email = getattr(current_user, "email", None)
        payload["actor"] = {
            "id": str(actor_id) if actor_id else None,
            "username": actor_username,
            "email": actor_email,
        }
    except Exception:
        payload["actor"] = {"id": None, "username": None}

    if details:
        payload["details"] = _json_safe(details)

    try:
        log_admin_action_V2(payload)
    except Exception:
        logger.exception("Failed to log admin event: %s", event)


def _can_translate_ui(user) -> bool:
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "global_admin", False):
        return True
    if getattr(user, "role", None) == "translator" or user.has_site_wide_admin_reach():
        return True
    return user.has_permission("TRANSLATE_UI")


def _can_review_ui_translations(user) -> bool:
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "global_admin", False):
        return True
    if getattr(user, "role", None) == "global_admin" or user.has_site_wide_admin_reach():
        return True
    return user.has_permission("REVIEW_UI_TRANSLATIONS")


def _ui_translation_language_names():
    return current_app.config.get("BABEL_LANGUAGES", {})


def _ui_translation_sync_enabled() -> bool:
    return bool(current_app.config.get("UI_TRANSLATION_SYNC_ENABLED", False))


def _redirect_ui_translation_action_target(locale: str, msgid: str = ""):
    if msgid:
        return redirect(url_for("admin.ui_translation_editor", locale=locale, msgid=msgid))
    return redirect(url_for("admin.ui_translation_dashboard", locale=locale))


def _normalize_ui_translation_rows(locale: str, search_query: str = "", state_filter: str = "pending"):
    normalized_search = (search_query or "").strip().casefold()
    proposals = {
        proposal["msgid"]: proposal
        for proposal in ui_translation_proposals.find({"locale": locale})
    }

    rows = []
    untranslated = 0
    fuzzy = 0
    translated = 0
    pending = 0
    for entry in iter_catalog_entries(locale):
        catalog_state = entry_state(entry)
        if catalog_state == "untranslated":
            untranslated += 1
        elif catalog_state == "fuzzy":
            fuzzy += 1
        else:
            translated += 1

        proposal = proposals.get(entry.msgid)
        effective_state = "pending" if proposal and proposal.get("status") == "pending" else catalog_state
        if effective_state == "pending":
            pending += 1

        if normalized_search and normalized_search not in entry.msgid.casefold() and normalized_search not in entry.msgstr.casefold():
            continue
        if state_filter not in {"all", "", None} and effective_state != state_filter:
            continue

        rows.append(
            {
                "msgid": entry.msgid,
                "msgstr": entry.msgstr,
                "flags": entry.flags,
                "locations": entry.locations,
                "catalog_state": catalog_state,
                "effective_state": effective_state,
                "proposal": proposal,
                "github_sync": (proposal or {}).get("github_sync") or {},
            }
        )

    return {
        "rows": rows,
        "counts": {
            "total": untranslated + fuzzy + translated,
            "untranslated": untranslated,
            "fuzzy": fuzzy,
            "translated": translated,
            "pending": pending,
        },
    }


def _normalize_ui_translation_sync_rows(
    locale_filter: str = "",
    sync_status_filter: str = "all",
    merge_status_filter: str = "all",
    search_query: str = "",
):
    normalized_search = (search_query or "").strip().casefold()
    query: Dict[str, Any] = {"github_sync": {"$exists": True, "$ne": {}}}
    if locale_filter:
        query["locale"] = locale_filter
    if sync_status_filter not in {"", "all", None}:
        query["github_sync.status"] = sync_status_filter
    if merge_status_filter not in {"", "all", None}:
        query["github_sync.merge_status"] = merge_status_filter
    if normalized_search:
        query["$or"] = [
            {"msgid": {"$regex": search_query, "$options": "i"}},
            {"proposed_text": {"$regex": search_query, "$options": "i"}},
            {"github_sync.branch_name": {"$regex": search_query, "$options": "i"}},
        ]

    rows = list(
        ui_translation_proposals.find(query).sort(
            [
                ("github_sync.queued_at", -1),
                ("reviewed_at", -1),
                ("submitted_at", -1),
                ("locale", 1),
                ("msgid", 1),
                ("_id", 1),
            ]
        )
    )

    status_counts = {
        "queued": 0,
        "running": 0,
        "retry": 0,
        "branch_pushed": 0,
        "pr_opened": 0,
        "committed_local_branch": 0,
        "noop": 0,
    }
    retryable_count = 0
    for row in rows:
        sync_status = ((row.get("github_sync") or {}).get("status") or "").strip()
        if sync_status in status_counts:
            status_counts[sync_status] += 1
        if sync_status in {"retry", "committed_local_branch"}:
            retryable_count += 1

    return {
        "rows": rows,
        "counts": {
            "total": len(rows),
            "retryable": retryable_count,
            **status_counts,
        },
    }


@admin_bp.before_request
def log_request_info():
    try:
        """Log request information before handling it."""
        if current_user and current_user is not None:
            log_admin_action_V2(
                AdminActParser().log_request_info(request.__dict__, current_user)
            )
        else:
            log_admin_action_V2(AdminActParser().log_request_info(request.__dict__, {}))
    except Exception as e:
        logger.error(e)
        pass


@admin_bp.route("/ui-translations")
@login_required
def ui_translation_dashboard():
    if not (_can_translate_ui(current_user) or _can_review_ui_translations(current_user)):
        abort(403)

    locales = supported_ui_translation_locales()
    selected_locale = (request.args.get("locale") or "").strip().lower()
    if selected_locale not in locales and locales:
        selected_locale = locales[0]

    search_query = (request.args.get("search") or "").strip()
    page, per_page = parse_admin_pagination(request.args)
    default_state = "untranslated"
    state_filter = (request.args.get("state") or default_state).strip().lower()
    if state_filter not in {"pending", "untranslated", "fuzzy", "translated", "all"}:
        state_filter = default_state

    locale_summaries = []
    selected_rows = []
    selected_filtered_count = 0
    selected_counts = {"total": 0, "untranslated": 0, "fuzzy": 0, "translated": 0, "pending": 0}
    for locale in locales:
        normalized = _normalize_ui_translation_rows(
            locale,
            search_query=search_query if locale == selected_locale else "",
            state_filter=state_filter if locale == selected_locale else "all",
        )
        locale_summaries.append(
            {
                "locale": locale,
                "label": _ui_translation_language_names().get(locale, locale),
                **normalized["counts"],
            }
        )
        if locale == selected_locale:
            selected_rows = normalized["rows"]
            selected_rows.sort(key=lambda row: row.get("msgid") or "")
            selected_filtered_count = len(selected_rows)
            selected_counts = normalized["counts"]

    pagination = build_admin_pagination(
        "admin.ui_translation_dashboard",
        total_count=selected_filtered_count,
        page=page,
        per_page=per_page,
        query_args={
            "locale": selected_locale,
            "search": search_query,
            "state": state_filter,
        },
    )
    selected_rows = selected_rows[
        pagination["slice_start"] : pagination["slice_end"]
    ]

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}ui_translations/dashboard.html",
        locales=locale_summaries,
        selected_locale=selected_locale,
        selected_rows=selected_rows,
        selected_counts=selected_counts,
        language_names=_ui_translation_language_names(),
        search_query=search_query,
        state_filter=state_filter,
        can_translate_ui=_can_translate_ui(current_user),
        can_review_ui_translations=_can_review_ui_translations(current_user),
        ui_translation_sync_enabled=_ui_translation_sync_enabled(),
        filtered_count=selected_filtered_count,
        **pagination,
    )


@admin_bp.route("/ui-translations/sync")
@login_required
def ui_translation_sync_dashboard():
    if not _can_review_ui_translations(current_user):
        abort(403)
    if not _ui_translation_sync_enabled():
        abort(404)

    locales = supported_ui_translation_locales()
    selected_locale = (request.args.get("locale") or "").strip().lower()
    if selected_locale not in locales:
        selected_locale = ""

    sync_status = (request.args.get("sync_status") or "all").strip().lower()
    if sync_status not in {"all", "queued", "running", "retry", "branch_pushed", "pr_opened", "committed_local_branch", "noop"}:
        sync_status = "all"

    merge_status = (request.args.get("merge_status") or "all").strip().lower()
    if merge_status not in {"all", "merged", "merge_blocked", "not_configured", "merge_unknown"}:
        merge_status = "all"

    search_query = (request.args.get("search") or "").strip()
    page, per_page = parse_admin_pagination(request.args)
    normalized = _normalize_ui_translation_sync_rows(
        locale_filter=selected_locale,
        sync_status_filter=sync_status,
        merge_status_filter=merge_status,
        search_query=search_query,
    )
    filtered_count = len(normalized["rows"])
    pagination = build_admin_pagination(
        "admin.ui_translation_sync_dashboard",
        total_count=filtered_count,
        page=page,
        per_page=per_page,
        query_args={
            "locale": selected_locale,
            "sync_status": sync_status,
            "merge_status": merge_status,
            "search": search_query,
        },
    )
    sync_rows = normalized["rows"][
        pagination["slice_start"] : pagination["slice_end"]
    ]

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}ui_translations/sync_dashboard.html",
        locales=locales,
        language_names=_ui_translation_language_names(),
        selected_locale=selected_locale,
        sync_status=sync_status,
        merge_status=merge_status,
        search_query=search_query,
        sync_rows=sync_rows,
        sync_counts=normalized["counts"],
        filtered_count=filtered_count,
        **pagination,
    )


@admin_bp.route("/ui-translations/<locale>/edit")
@login_required
def ui_translation_editor(locale):
    if not (_can_translate_ui(current_user) or _can_review_ui_translations(current_user)):
        abort(403)

    locale = (locale or "").strip().lower()
    if locale not in supported_ui_translation_locales():
        abort(404)

    msgid = (request.args.get("msgid") or "").strip()
    if not msgid:
        flash_message(_("Valitse käyttöliittymätekstirivi listasta avataksesi editorin."), "error")
        return redirect(url_for("admin.ui_translation_dashboard", locale=locale))

    try:
        entry = get_catalog_entry(locale, msgid)
    except FileNotFoundError:
        logger.exception("Missing UI translation catalog for locale %s.", locale)
        flash_message(_("Tämän kielen käyttöliittymäkatalogia ei löytynyt."), "error")
        return redirect(url_for("admin.ui_translation_dashboard", locale=locale))
    except Exception:
        logger.exception("Failed to load UI translation catalog entry for locale=%s msgid=%s", locale, msgid)
        flash_message(_("Käyttöliittymäkäännösriviä ei voitu avata juuri nyt."), "error")
        return redirect(url_for("admin.ui_translation_dashboard", locale=locale))

    if entry is None:
        flash_message(_("Pyydettyä käyttöliittymäkäännösriviä ei löytynyt tästä kielikatalogista."), "error")
        return redirect(url_for("admin.ui_translation_dashboard", locale=locale))

    proposal = ui_translation_proposals.find_one(
        {"_id": proposal_key(locale, msgid)}
    )

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}ui_translations/editor.html",
        locale=locale,
        locale_label=_ui_translation_language_names().get(locale, locale),
        entry=entry,
        proposal=proposal,
        can_translate_ui=_can_translate_ui(current_user),
        can_review_ui_translations=_can_review_ui_translations(current_user),
        ui_translation_sync_enabled=_ui_translation_sync_enabled(),
    )


@admin_bp.route("/ui-translations/<locale>/propose", methods=["POST"])
@login_required
def submit_ui_translation_proposal(locale):
    if not _can_translate_ui(current_user):
        abort(403)

    locale = (locale or "").strip().lower()
    if locale not in supported_ui_translation_locales():
        abort(404)

    msgid = request.form.get("msgid") or ""
    proposed_text = (request.form.get("proposed_text") or "").strip()
    notes = (request.form.get("notes") or "").strip()

    try:
        entry = get_catalog_entry(locale, msgid)
    except FileNotFoundError:
        abort(404)
    if entry is None:
        abort(404)
    if not proposed_text:
        flash_message(_("Syötä käännösehdotus ennen lähettämistä."), "error")
        return redirect(url_for("admin.ui_translation_editor", locale=locale, msgid=msgid))

    now = datetime.utcnow()
    ui_translation_proposals.update_one(
        {"_id": proposal_key(locale, msgid)},
        {
            "$set": {
                "locale": locale,
                "msgid": msgid,
                "current_msgstr": entry.msgstr,
                "proposed_text": proposed_text,
                "notes": notes,
                "status": "pending",
                "submitted_at": now,
                "submitted_by": str(getattr(current_user, "_id", "")),
                "submitted_by_name": getattr(current_user, "displayname", None) or getattr(current_user, "username", None),
                "reviewed_at": None,
                "reviewed_by": None,
                "reviewed_by_name": None,
                "review_notes": "",
                "locations": list(entry.locations),
            }
        },
        upsert=True,
    )
    flash_message(_("Käyttöliittymäkäännösehdotus tallennettiin tarkistettavaksi."), "success")
    return redirect(url_for("admin.ui_translation_editor", locale=locale, msgid=msgid))


@admin_bp.route("/ui-translations/<locale>/approve", methods=["GET", "POST"])
@login_required
def approve_ui_translation_proposal(locale):
    if not _can_review_ui_translations(current_user):
        abort(403)

    locale = (locale or "").strip().lower()
    if request.method == "GET":
        flash_message(
            _("Käyttöliittymäkäännöksen hyväksyntä tehdään lomakkeen kautta, ei suoralla linkillä."),
            "error",
        )
        return _redirect_ui_translation_action_target(locale, request.args.get("msgid") or "")
    msgid = request.form.get("msgid") or ""
    review_notes = (request.form.get("review_notes") or "").strip()
    proposal = ui_translation_proposals.find_one({"_id": proposal_key(locale, msgid)})
    if not proposal or proposal.get("status") != "pending":
        flash_message(_("Tälle käyttöliittymätekstille ei ole odottavaa käännösehdotusta."), "error")
        return _redirect_ui_translation_action_target(locale, msgid)

    sync_enabled = _ui_translation_sync_enabled()
    if not sync_enabled:
        update_catalog_entry(locale, msgid, proposal.get("proposed_text", ""))
    sync_metadata = {
        "status": "queued",
        "queued_at": datetime.utcnow(),
        "branch_name": build_ui_translation_sync_branch_name(locale, msgid),
        "pr_url": None,
        "pr_number": None,
        "commit_sha": None,
        "last_error": "",
        "message": "",
        "attempts": 0,
    }
    ui_translation_proposals.update_one(
        {"_id": proposal["_id"]},
        {
            "$set": {
                "status": "approved",
                "reviewed_at": datetime.utcnow(),
                "reviewed_by": str(getattr(current_user, "_id", "")),
                "reviewed_by_name": getattr(current_user, "displayname", None) or getattr(current_user, "username", None),
                "review_notes": review_notes,
                "github_sync": sync_metadata if sync_enabled else {},
            }
        },
    )
    if sync_enabled:
        flash_message(
            _("Käyttöliittymäkäännös hyväksyttiin ja jonotettiin GitHub-synkkiä varten."),
            "success",
        )
    else:
        flash_message(
            _("Käyttöliittymäkäännös hyväksyttiin ja kirjoitettiin kielikatalogiin."),
            "success",
        )
    if sync_enabled:
        job_manager = current_app.extensions.get("job_manager")
        if job_manager is not None:
            job_manager.run_job_now(
                "process_ui_translation_sync",
                triggered_by=f"admin:{current_user.get_id()}",
                metadata={
                    "proposal_id": str(proposal["_id"]),
                    "locale": locale,
                    "msgid": msgid,
                },
            )
            flash_message(
                _("Hyväksytty käännös jonotettiin GitHub-synkkiä varten."),
                "info",
            )
    return _redirect_ui_translation_action_target(locale, msgid)


@admin_bp.route("/ui-translations/<locale>/reject", methods=["GET", "POST"])
@login_required
def reject_ui_translation_proposal(locale):
    if not _can_review_ui_translations(current_user):
        abort(403)

    locale = (locale or "").strip().lower()
    if request.method == "GET":
        flash_message(
            _("Käyttöliittymäkäännöksen hylkäys tehdään lomakkeen kautta, ei suoralla linkillä."),
            "error",
        )
        return _redirect_ui_translation_action_target(locale, request.args.get("msgid") or "")
    msgid = request.form.get("msgid") or ""
    review_notes = (request.form.get("review_notes") or "").strip()
    proposal = ui_translation_proposals.find_one({"_id": proposal_key(locale, msgid)})
    if not proposal or proposal.get("status") != "pending":
        flash_message(_("Tälle käyttöliittymätekstille ei ole odottavaa käännösehdotusta."), "error")
        return _redirect_ui_translation_action_target(locale, msgid)

    ui_translation_proposals.update_one(
        {"_id": proposal["_id"]},
        {
            "$set": {
                "status": "rejected",
                "reviewed_at": datetime.utcnow(),
                "reviewed_by": str(getattr(current_user, "_id", "")),
                "reviewed_by_name": getattr(current_user, "displayname", None) or getattr(current_user, "username", None),
                "review_notes": review_notes,
            }
        },
    )
    flash_message(_("Käyttöliittymäkäännösehdotus hylättiin."), "success")
    return _redirect_ui_translation_action_target(locale, msgid)


@admin_bp.route("/ui-translations/<locale>/requeue-sync", methods=["GET", "POST"])
@login_required
def requeue_ui_translation_sync(locale):
    if not _can_review_ui_translations(current_user):
        abort(403)

    locale = (locale or "").strip().lower()
    if request.method == "GET":
        flash_message(
            _("GitHub-synkin uudelleenjonotus tehdään lomakkeen kautta, ei suoralla linkillä."),
            "error",
        )
        return _redirect_ui_translation_action_target(locale, request.args.get("msgid") or "")
    msgid = request.form.get("msgid") or ""
    proposal = ui_translation_proposals.find_one({"_id": proposal_key(locale, msgid)})
    if not proposal or proposal.get("status") != "approved":
        flash_message(_("Tälle käyttöliittymätekstille ei ole hyväksyttyä käännöstä synkattavaksi."), "error")
        return _redirect_ui_translation_action_target(locale, msgid)

    ui_translation_proposals.update_one(
        {"_id": proposal["_id"]},
        {
            "$set": {
                "github_sync.status": "queued",
                "github_sync.queued_at": datetime.utcnow(),
                "github_sync.branch_name": build_ui_translation_sync_branch_name(locale, msgid),
                "github_sync.last_error": "",
                "github_sync.message": "",
            }
        },
    )

    job_manager = current_app.extensions.get("job_manager")
    if job_manager is not None:
        job_manager.run_job_now(
            "process_ui_translation_sync",
            triggered_by=f"admin:{current_user.get_id()}",
            metadata={
                "proposal_id": str(proposal["_id"]),
                "locale": locale,
                "msgid": msgid,
                "requeued": True,
            },
        )

    flash_message(_("GitHub-synkki jonotettiin uudelleen hyväksytylle käyttöliittymäkäännökselle."), "success")
    return _redirect_ui_translation_action_target(locale, msgid)


@admin_bp.route("/ui-translations/sync/requeue", methods=["POST"])
@login_required
def bulk_requeue_ui_translation_sync():
    if not _can_review_ui_translations(current_user):
        abort(403)
    if not _ui_translation_sync_enabled():
        abort(404)

    selected_ids = [value for value in request.form.getlist("proposal_ids") if value]
    if not selected_ids:
        flash_message(_("Valitse vähintään yksi käyttöliittymäkäännössynkki uudelleenjonotettavaksi."), "error")
        return redirect(url_for("admin.ui_translation_sync_dashboard"))

    updated = 0
    requeued_ids = []
    for proposal in ui_translation_proposals.find({"_id": {"$in": selected_ids}}):
        github_sync = proposal.get("github_sync") or {}
        sync_status = (github_sync.get("status") or "").strip()
        merge_status = (github_sync.get("merge_status") or "").strip()
        requeueable = sync_status in {"retry", "committed_local_branch"} or merge_status in {
            "merge_blocked",
            "merge_unknown",
        }
        if proposal.get("status") != "approved" or not requeueable:
            continue
        ui_translation_proposals.update_one(
            {"_id": proposal["_id"]},
            {
                "$set": {
                    "github_sync.status": "queued",
                    "github_sync.queued_at": datetime.utcnow(),
                    "github_sync.last_error": "",
                    "github_sync.message": "",
                }
            },
        )
        updated += 1
        requeued_ids.append(str(proposal["_id"]))

    if updated:
        job_manager = current_app.extensions.get("job_manager")
        if job_manager is not None:
            job_manager.run_job_now(
                "process_ui_translation_sync",
                triggered_by=f"admin:{current_user.get_id()}",
                metadata={
                    "proposal_ids": requeued_ids,
                    "bulk_requeue": True,
                },
            )
        flash_message(
            _("Valitut käyttöliittymäkäännössynkit jonotettiin uudelleen GitHub-synkkiä varten."),
            "success",
        )
    else:
        flash_message(
            _("Valituista riveistä yksikään ei ollut uudelleenjonotettavassa GitHub-synkin tilassa."),
            "error",
        )

    return redirect(url_for("admin.ui_translation_sync_dashboard"))


class DemoViewCount:
    """ """

    def __init__(self, demo_id, count):
        self.id = str(demo_id)
        self.views = count

    def __repr__(self):
        return f"DemoViewCount({self.id}, {self.views})"

    def __str__(self):
        return f"Demo ID: {self.id}, Count: {self.views}"


def count_per_demo(data):
    """

    Parameters
    ----------
    data :


    Returns
    -------


    """
    demo_count = {}
    for view in data:
        demo_id = view.get("demo_id")
        if demo_id in demo_count:
            demo_count[demo_id] += 1
        else:
            demo_count[demo_id] = 1

    demo_count = [
        DemoViewCount(demo_id, count) for demo_id, count in demo_count.items()
    ]
    return demo_count


def _rollup_demo_analytics_on_demand(demo_id: ObjectId):
    """Build d_analytics doc for a demo from raw analytics if missing."""
    events = list(
        mongo["analytics"].find({"demo_id": demo_id}, {"timestamp": 1})
    )
    if not events:
        return None

    rolled = {}
    max_event_id = None
    for ev in events:
        ev_id = ev.get("_id")
        if ev_id is not None:
            max_event_id = ev_id if max_event_id is None else max(max_event_id, ev_id)
        keys = bucket_keys(ev.get("timestamp"), ev_id)
        if keys is None:
            continue
        day_key, hour_key, minute_key = keys
        day_bucket = rolled.setdefault(day_key, {})
        hour_bucket = day_bucket.setdefault(hour_key, {})
        hour_bucket[minute_key] = hour_bucket.get(minute_key, 0) + 1

    doc = {"_id": demo_id, "analytics": rolled}
    if max_event_id is not None:
        # Recorded so the live rollup skips the range this rebuild already
        # counted instead of adding it a second time.
        doc["last_event_id"] = max_event_id
    # Insert only: a rollup or rebuild document is authoritative and must not be
    # overwritten, and the write never races the pruning of a full rebuild
    # because pruning keeps documents newer than its snapshot.
    inserted = mongo["d_analytics"].update_one(
        {"_id": demo_id}, {"$setOnInsert": {k: v for k, v in doc.items() if k != "_id"}}, upsert=True
    ).upserted_id is not None
    # The marker only goes with a document this call inserted, so it never hides
    # events from a document another writer built.
    if inserted and max_event_id is not None:
        mongo["_meta"].update_one(
            {"_id": "analytics_rollup"},
            {"$max": {f"on_demand_max_ids.{str(demo_id)}": max_event_id}},
            upsert=True,
        )
    return doc

def get_per_demo_anal(demo_id):
    analytics = mongo["d_analytics"].find_one({"_id": ObjectId(demo_id)})
    if analytics:
        return analytics
    return _rollup_demo_analytics_on_demand(ObjectId(demo_id))


# User loader function
@login_manager.user_loader
def load_user(user_id):
    """Load a user from the database using their ID.

    Parameters
    ----------
    user_id :


    Returns
    -------


    """
    user_doc = mongo.users.find_one({"_id": ObjectId(user_id)})
    return User.from_db(user_doc) if user_doc else None


# Admin dashboard

# Route to view dashboard
# Any authenticated user may open the dashboard; the template only renders
# admin-only widgets for users with admin access (role-filtered view).
@admin_bp.route("/dashboard")
@login_required
def admin_dashboard():
    """Render the admin dashboard (role-filtered for all authenticated users)."""
    from mielenosoitukset_fi.utils.moderation_inbox import moderation_inbox

    inbox = moderation_inbox(mongo, current_user, request.args, utcnow(), logger)
    if _is_limited_city_admin(current_user):
        from datetime import timezone
        from mielenosoitukset_fi.utils.city_review_dashboard import city_review_queue

        now = utcnow().replace(tzinfo=timezone.utc)
        queue = city_review_queue(mongo, current_user, request.args.get("page", 1), now)
        return render_template(
            f"{_ADMIN_TEMPLATE_FOLDER}cities/review_dashboard.html",
            inbox=inbox, queue=queue, server_now=now.isoformat(),
            can_list_demos=bool(current_user.scoped_city_keys_for("LIST_DEMOS")),
        )
    # Load current panic mode
    panic_mode = site_locked(mongo)
    is_admin_user = has_admin_access(current_user)
    if is_admin_user:
        _log_admin_event("dashboard_view", panic_mode=panic_mode)
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}dashboard.html",
        inbox=inbox, panic_mode=panic_mode,
        is_admin_user=is_admin_user,
        can_open_security=_can_open_security_cases(),
    )


def _can_open_security_cases() -> bool:
    """Whether the lockdown page (governance security cases) would open for this user.

    Panic mode is changed only there, with a second admin; the dashboard links
    to it only for users the page lets in, so nobody is sent to a 403.
    """
    from mielenosoitukset_fi.utils.security_cases import actor_access

    try:
        actor_access(mongo, current_user)
    except PermissionError:
        return False
    except Exception:
        logger.exception("Could not check security case access for the dashboard")
        return False
    return True


@admin_bp.route("/")
@login_required
def admin_root():
    """``/admin/`` opens the dashboard instead of a 404."""
    return redirect(url_for("admin.admin_dashboard"))


# Route to activate panic mode
@admin_bp.route("/dashboard/panic/activate", methods=["POST"])
@login_required
@admin_required
def activate_panic():
    """Activate global panic mode."""
    # Keep the old URL, but never retain an unreviewed single-super-admin bypass.
    _require_global_admin_surface()
    return redirect(url_for("admin_governance.security"), code=303)


# Route to deactivate panic mode
@admin_bp.route("/dashboard/panic/deactivate", methods=["POST"])
@login_required
@admin_required
def deactivate_panic():
    """Deactivate global panic mode."""
    _require_global_admin_surface()
    return redirect(url_for("admin_governance.security"), code=303)


# Optional: route to get current status as JSON (useful for AJAX)
@admin_bp.route("/dashboard/panic/status", methods=["GET"])
@login_required
@admin_required
def panic_status():
    """Return current panic mode status as JSON."""
    _require_global_admin_surface()
    panic_mode = site_locked(mongo)
    _log_admin_event("panic_status_requested", panic_mode=panic_mode)
    return jsonify({"panic_mode": panic_mode})


@admin_bp.route("/dashboard/cache/clear", methods=["POST"])
@login_required
@admin_required
def clear_cache():
    """Allow admins to purge the application cache from the dashboard."""
    _require_global_admin_surface()
    try:
        cache.clear()
        _log_admin_event("cache_cleared", status="success")
        flash_message("Välimuisti tyhjennettiin.", "success")
    except Exception as exc:
        logger.exception("Failed to clear cache via admin dashboard")
        _log_admin_event("cache_cleared", status="error", reason=str(exc))
        flash_message("Välimuistin tyhjennys epäonnistui.", "danger")
    return redirect(url_for("admin.admin_dashboard"))


def _serialize_login_log(doc: dict) -> dict:
    """Normalize a login log document for JSON responses."""
    timestamp = doc.get("timestamp")
    if isinstance(timestamp, datetime):
        timestamp_str = timestamp.replace(tzinfo=timezone.utc).isoformat()
        time_ago = utcnow() - timestamp
        minutes_ago = max(int(time_ago.total_seconds() // 60), 0)
    else:
        timestamp_str = ""
        minutes_ago = None

    return {
        "id": str(doc.get("_id")),
        "username": doc.get("username") or "unknown",
        "ip": doc.get("ip") or "—",
        "user_agent": doc.get("user_agent") or "",
        "reason": doc.get("reason") or "",
        "success": bool(doc.get("success")),
        "status": "success" if doc.get("success") else "failure",
        "user_id": str(doc.get("user_id")) if doc.get("user_id") else None,
        "timestamp": timestamp_str,
        "minutes_ago": minutes_ago,
    }


def _calculate_dashboard_snapshot() -> dict:
    """Aggregate lightweight metrics for the dashboard."""
    now = utcnow()
    last_hour = now - timedelta(hours=1)
    last_day = now - timedelta(days=1)

    login_coll = mongo.login_logs
    demos_coll = mongo.demonstrations

    total_users = mongo.users.count_documents({})
    confirmed_users = mongo.users.count_documents({"confirmed": True})
    pending_users = mongo.users.count_documents({"confirmed": False})
    admin_users = mongo.users.count_documents({"role": {"$in": ["admin", "global_admin", "moderator"]}})

    active_orgs = mongo.organizations.count_documents({"archived": {"$ne": True}})
    cases_open = mongo.cases.count_documents({"$or": [{"meta.closed": {"$ne": True}}, {"meta": {"$exists": False}}]})

    # Every number on the dashboard has one plain meaning (maintainer, 20 Nov
    # 2026): "published" is what the public site shows, "waiting" is what
    # nobody has decided yet (not approved, not rejected, not cancelled).
    from mielenosoitukset_fi.utils.database import DEMO_FILTER

    not_past = {"$or": [{"in_past": {"$exists": False}}, {"in_past": False}]}
    published_upcoming = demos_coll.count_documents({**DEMO_FILTER, "$and": DEMO_FILTER["$and"] + [not_past]})
    published_total = demos_coll.count_documents(DEMO_FILTER)
    undecided = {
        "approved": {"$ne": True},
        "rejected": {"$ne": True},
        "cancelled": {"$ne": True},
        "hide": {"$ne": True},
    }
    past = {"in_past": True}
    # Undecided demos whose date has passed are not waiting for anyone; they
    # are shown separately as "Vanhentuneet" (maintainer, 20 Nov 2026).
    undecided_past = demos_coll.count_documents({**undecided, **past})
    undecided = {**undecided, **not_past}
    waiting_demos = demos_coll.count_documents(undecided)
    city_pending = demos_coll.count_documents(
        {**undecided, CITY_ASSIGNMENT_FIELD: {"$exists": True}, "city_assignment.escalated": {"$ne": True}}
    )
    escalated_pending = demos_coll.count_documents(
        {**undecided, CITY_ASSIGNMENT_FIELD: {"$exists": True}, "city_assignment.escalated": True}
    )

    logins_last_hour = login_coll.count_documents({"timestamp": {"$gte": last_hour}})
    failed_logins_last_hour = login_coll.count_documents({"timestamp": {"$gte": last_hour}, "success": False})
    logins_last_day = login_coll.count_documents({"timestamp": {"$gte": last_day}})

    success_rate = 0
    if logins_last_hour:
        success_rate = round(((logins_last_hour - failed_logins_last_hour) / logins_last_hour) * 100)

    return {
        "users": {
            "total": total_users,
            "confirmed": confirmed_users,
            "pending": pending_users,
            "admins": admin_users,
        },
        "organizations": {"active": active_orgs},
        "demos": {
            "published_upcoming": published_upcoming,
            "published_total": published_total,
            "waiting": waiting_demos,
            "undecided_past": undecided_past,
            "city_pending": city_pending,
            "escalated_pending": escalated_pending,
        },
        "cases": {"open": cases_open},
        "logins": {
            "last_hour": logins_last_hour,
            "failed_last_hour": failed_logins_last_hour,
            "last_day": logins_last_day,
            "success_rate": success_rate,
        },
        "panic_mode": site_locked(mongo),
        "generated_at": now.replace(tzinfo=timezone.utc).isoformat(),
    }


@admin_bp.route("/dashboard/data")
@login_required
@admin_required
def dashboard_data():
    """Return aggregated dashboard metrics for polling."""
    _require_global_admin_surface()
    snapshot = _calculate_dashboard_snapshot()
    _log_admin_event("dashboard_snapshot_requested")
    return jsonify(snapshot)


@admin_bp.route("/dashboard/login-feed")
@login_required
@admin_required
def dashboard_login_feed():
    """Return the most recent login attempts for the realtime feed."""
    _require_global_admin_surface()
    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        limit = 20

    limit = max(5, min(limit, 100))

    logs_cursor = mongo.login_logs.find({}).sort("_id", -1).limit(limit)
    logs = [_serialize_login_log(doc) for doc in logs_cursor]
    _log_admin_event("login_feed_requested", limit=limit, returned=len(logs))
    return jsonify({"logs": logs})


@admin_bp.route("/retention-preview")
@login_required
@admin_required
@permission_required("VIEW_BACKGROUND_JOBS")
def retention_preview():
    """Read-only counts of what the retention jobs would remove. Global admins only.

    Runs the jobs' own dry-run code, so the numbers match what a real run would
    do, and changes nothing.
    """
    if not getattr(current_user, "global_admin", False):
        abort(403)
    from mielenosoitukset_fi.scripts import purge_personal_logs

    db = DatabaseManager().get_instance().get_db()
    result = purge_personal_logs.purge(db, dry_run=True)
    rows = []
    for key, count in result["counts"].items():
        collection, days, *action = key.split(":")
        rows.append({
            "collection": collection,
            "days": int(days),
            "pseudonymise": bool(action),
            "count": count,
            "total": db[collection].estimated_document_count(),
        })
    from mielenosoitukset_fi.utils import inactive_accounts

    inactive = inactive_accounts.run(db, dry_run=True)["counts"]
    _log_admin_event("retention_preview_view", counts=result["counts"], inactive_accounts=inactive)
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}retention_preview.html",
        rows=rows,
        protected_users=result["protected_users"],
        enabled=purge_personal_logs.is_enabled(),
        inactive=inactive,
        inactive_enabled=inactive_accounts.is_enabled(),
    )


@admin_bp.route("/pseudonym-lookup", methods=["GET", "POST"])
@login_required
@admin_required
@permission_required("VIEW_BACKGROUND_JOBS")
def pseudonym_lookup():
    """Find old security records of one IP address or email, even after pseudonymisation.

    Global admins only. The value is sent by POST (never in the URL), turned into
    the same keyed token the retention job writes, and matched against raw values
    (recent rows) and tokens (old rows). Read-only; every search is audit-logged
    with the token, never the raw value.
    """
    import hmac as _hmac
    from mielenosoitukset_fi.admin.board_compliance import governance_csrf_token
    from mielenosoitukset_fi.utils import pseudonym

    if not getattr(current_user, "global_admin", False):
        abort(403)
    result = None
    error = None
    if request.method == "POST":
        expected = session.get("governance_csrf_token", "")
        if not expected or not _hmac.compare_digest(expected, request.form.get("csrf_token", "")):
            abort(400)
        raw = (request.form.get("value") or "").strip()[:254]
        kind = "email" if "@" in raw else "ip"
        canonical = pseudonym.normalise(kind, raw)
        tok = pseudonym.token(kind, raw)
        if not canonical:
            error = _("Anna kelvollinen IP-osoite tai sähköpostiosoite.")
        elif not tok:
            error = _("Pseudonymisointiavainta ei ole asetettu, joten vanhoja rivejä ei voi hakea. Uudet rivit voi silti etsiä käsin.")
        else:
            db = DatabaseManager().get_instance().get_db()
            fields = {"ip": (("login_logs", "ip", "timestamp"), ("malicious_reports", "ip", "reported_at"), ("reports", "ip", "date")),
                      "email": (("malicious_reports", "user_email", "reported_at"), ("reports", "reporter_email", "date"))}[kind]
            rows = []
            for collection, field, date_field in fields:
                query = {"$or": [{field: canonical}, {f"{field}_token": tok}]}
                count = db[collection].count_documents(query)
                latest = db[collection].find(query, {date_field: 1}).sort(date_field, -1).limit(1)
                last = next(iter(latest), {}).get(date_field)
                rows.append({"collection": collection, "count": count, "last": last})
            result = {"kind": kind, "rows": rows}
            _log_admin_event("pseudonym_lookup", kind=kind, token=tok, matches=sum(r["count"] for r in rows))
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}pseudonym_lookup.html",
        result=result,
        error=error,
        key_ready=pseudonym.available(),
        governance_csrf_token=governance_csrf_token(),
    )


@admin_bp.route("/background-jobs")
@login_required
@admin_required
@global_permission_required("VIEW_BACKGROUND_JOBS")
def background_jobs():
    """Dashboard for observing and controlling background jobs."""
    job_manager = _get_job_manager_or_abort()
    jobs = sorted(
        (localize_job(job) for job in job_manager.list_jobs()),
        key=lambda job: job["name"].lower(),
    )
    selected_job = request.args.get("job")
    job_keys = {job["key"] for job in jobs}
    if selected_job not in job_keys:
        selected_job = None

    try:
        limit = min(max(int(request.args.get("limit", 50)), 10), 200)
    except (TypeError, ValueError):
        limit = 50

    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1

    total_runs = job_manager.count_runs(selected_job)
    total_pages = max(1, (total_runs + limit - 1) // limit)
    page = min(page, total_pages)
    skip = (page - 1) * limit
    runs = [localize_run(run) for run in job_manager.get_recent_runs(selected_job, limit=limit, skip=skip)]
    result_start = skip + 1 if total_runs else 0
    result_end = skip + len(runs)

    _log_admin_event(
        "background_jobs_view",
        selected_job=selected_job,
        limit=limit,
        page=page,
        total_jobs=len(jobs),
    )
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}background_jobs.html",
        jobs=jobs,
        runs=runs,
        selected_job=selected_job,
        limit=limit,
        page=page,
        total_pages=total_pages,
        total_runs=total_runs,
        result_start=result_start,
        result_end=result_end,
        scheduler_disabled=current_app.config.get("DISABLE_BACKGROUND_JOBS", False),
        can_manage=current_user.has_permission("MANAGE_BACKGROUND_JOBS"),
    )


@admin_bp.route("/background-jobs/<job_key>")
@login_required
@admin_required
@global_permission_required("VIEW_BACKGROUND_JOBS")
def background_job_detail(job_key):
    job_manager = _get_job_manager_or_abort()
    try:
        job = localize_job(job_manager.get_job_info(job_key))
    except KeyError:
        abort(404)

    total_runs = job_manager.count_runs(job_key)
    selected_run_id = request.args.get("run_id")
    pagination_args = request.args.copy()
    if "per_page" not in pagination_args and pagination_args.get("limit"):
        pagination_args["per_page"] = pagination_args["limit"]
    page, per_page = parse_admin_pagination(
        pagination_args, default_per_page=20
    )
    pagination = build_admin_pagination(
        "admin.background_job_detail",
        total_count=total_runs,
        page=page,
        per_page=per_page,
        query_args={
            "job_key": job_key,
            "run_id": selected_run_id,
        },
    )
    page = pagination["current_page"]
    runs = [
        localize_run(run)
        for run in job_manager.get_recent_runs(
            job_key,
            limit=per_page,
            skip=pagination["slice_start"],
        )
    ]
    selected_run = None
    if selected_run_id and not any(
        run.get("id") == selected_run_id for run in runs
    ):
        selected_run = job_manager.get_run(job_key, selected_run_id)

    changes_query: Dict[str, Any] = {"details.job_key": job_key}
    if selected_run_id:
        changes_query["details.job_run_id"] = selected_run_id

    change_logs = list(
        mongo.demo_audit_logs.find(changes_query)
        .sort([("timestamp", -1), ("_id", -1)])
        .limit(100)
    )

    # Everything the job wrote, with the stored values before and after
    # (utils/job_changes.py). Kept in full, no expiry.
    try:
        changes_limit = min(max(int(request.args.get("changes", 50)), 50), 1000)
    except ValueError:
        changes_limit = 50
    job_changes_query: Dict[str, Any] = {"job_key": job_key}
    if selected_run_id:
        job_changes_query["run_id"] = selected_run_id
    change_collection = (request.args.get("collection") or "").strip()
    if change_collection:
        job_changes_query["collection"] = change_collection
    # Field values before and after can hold anything a job touches, so only
    # admins who may manage jobs read them; viewers see the per-run counts.
    can_read_changes = current_user.has_permission("MANAGE_BACKGROUND_JOBS")
    job_changes_total = 0
    job_changes = []
    job_change_collections = []
    try:
        if can_read_changes:
            store = mongo[job_changes_store.JOB_CHANGES_COLLECTION]
            job_changes_total = store.count_documents(job_changes_query)
            job_changes = list(
                store.find(job_changes_query)
                .sort([("at", -1), ("_id", -1)])
                .limit(changes_limit)
            )
            job_change_collections = sorted(
                store.distinct(
                    "collection", {k: v for k, v in job_changes_query.items() if k != "collection"}
                )
            )
        run_change_counts = job_changes_store.summarize(
            mongo, job_key, [run.get("id") for run in runs] + ([selected_run_id] if selected_run_id else [])
        )
    except Exception:
        logger.exception("Could not load job change records for %s", job_key)
        run_change_counts = {}
    for run in runs:
        run["changes"] = run_change_counts.get(run.get("id"))

    _log_admin_event(
        "background_job_detail_view",
        job_key=job_key,
        page=page,
        limit=per_page,
        selected_run_id=selected_run_id,
    )
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}background_job_detail.html",
        can_read_changes=can_read_changes,
        job_changes=job_changes,
        job_changes_total=job_changes_total,
        changes_limit=changes_limit,
        job_change_collections=job_change_collections,
        change_collection=change_collection,
        job=job,
        runs=runs,
        page=page,
        limit=per_page,
        total_runs=total_runs,
        can_manage=current_user.has_permission("MANAGE_BACKGROUND_JOBS"),
        change_logs=change_logs,
        selected_run_id=selected_run_id,
        selected_run=selected_run,
        **pagination,
    )


@admin_bp.route("/background-jobs/<job_key>/run", methods=["POST"])
@login_required
@admin_required
@global_permission_required("MANAGE_BACKGROUND_JOBS")
def run_background_job(job_key):
    """Trigger a background job to run immediately."""
    job_manager = _get_job_manager_or_abort()
    job = job_manager.get_job(job_key)

    if not job.get("allow_manual_trigger", True):
        flash_message("Tätä taustatyötä ei voi suorittaa manuaalisesti.", "danger")
        _log_admin_event("background_job_run_now", job_key=job_key, status="forbidden")
        return redirect(url_for("admin.background_jobs", job=job_key))

    triggered_by = f"admin:{current_user.get_id()}"
    metadata = {
        "user_id": str(getattr(current_user, "id", current_user.get_id())),
        "username": getattr(current_user, "username", None),
        "email": getattr(current_user, "email", None),
    }
    job_manager.run_job_now(job_key, triggered_by=triggered_by, metadata=metadata)
    _log_admin_event(
        "background_job_run_now",
        job_key=job_key,
        triggered_by=triggered_by,
        status="queued",
    )
    flash_message("Taustatyö lisättiin suoritettavaksi jonoon.", "success")
    return redirect(url_for("admin.background_jobs", job=job_key))


@admin_bp.route("/background-jobs/<job_key>/toggle", methods=["POST"])
@login_required
@admin_required
@global_permission_required("MANAGE_BACKGROUND_JOBS")
def toggle_background_job(job_key):
    """Enable or disable a background job."""
    job_manager = _get_job_manager_or_abort()
    enabled = request.form.get("enabled") == "1"
    job_manager.set_job_enabled(job_key, enabled)
    _log_admin_event("background_job_toggle", job_key=job_key, enabled=enabled)
    if enabled:
        flash_message("Taustatyö otettiin käyttöön.", "success")
    else:
        flash_message("Taustatyö poistettiin käytöstä.", "success")
    return redirect(url_for("admin.background_jobs", job=job_key))


@admin_bp.route("/background-jobs/<job_key>/schedule", methods=["POST"])
@login_required
@admin_required
@global_permission_required("MANAGE_BACKGROUND_JOBS")
def update_background_job_schedule(job_key):
    """Update the interval schedule for a job."""
    job_manager = _get_job_manager_or_abort()
    interval_value = request.form.get("interval_value")
    interval_unit = request.form.get("interval_unit")

    try:
        job_manager.update_interval(job_key, int(interval_value), interval_unit)
        _log_admin_event(
            "background_job_schedule_update",
            job_key=job_key,
            interval_value=interval_value,
            interval_unit=interval_unit,
            status="success",
        )
        flash_message("Taustatyön ajastus päivitettiin.", "success")
    except Exception as exc:  # pragma: no cover - defensive
        _log_admin_event(
            "background_job_schedule_update",
            job_key=job_key,
            interval_value=interval_value,
            interval_unit=interval_unit,
            status="error",
            reason=str(exc),
        )
        flash_message(
            "Taustatyön ajastuksen päivitys epäonnistui: %(error)s",
            "danger",
            error=str(exc),
        )

    return redirect(url_for("admin.background_jobs", job=job_key))


def _build_logs_query(filters: Dict[str, Any]) -> Dict[str, Any]:
    """Construct a MongoDB query for admin logs based on filter parameters."""
    clauses = []

    user_filter = filters.get("user")
    if user_filter:
        try:
            clauses.append({
                "$or": [
                    {"user._id": ObjectId(user_filter)},
                    {"actor.id": user_filter},
                    {"actor._id": user_filter},
                ]
            })
        except Exception:
            pass

    timestamp_range = {}
    start_date = filters.get("start_date")
    if start_date:
        try:
            timestamp_range["$gte"] = datetime.strptime(start_date, "%Y-%m-%d")
        except ValueError:
            pass
    end_date = filters.get("end_date")
    if end_date:
        try:
            timestamp_range["$lt"] = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
        except ValueError:
            pass
    if timestamp_range:
        clauses.append({"timestamp": timestamp_range})

    action_type = filters.get("action_type")
    if action_type:
        clauses.append({
            "$or": [
                {"request.method": action_type},
                {"action.method": action_type},
            ]
        })

    category = filters.get("category")
    if category == "read":
        clauses.append({
            "$or": [
                {"request.method": "GET"},
                {"action.method": "GET"},
            ]
        })
    elif category == "change":
        clauses.append({
            "$or": [
                {"request.method": {"$in": ["POST", "PUT", "PATCH", "DELETE"]}},
                {"action.method": {"$in": ["POST", "PUT", "PATCH", "DELETE"]}},
            ]
        })
    elif category == "security":
        clauses.append({
            "$or": [
                {"event": {"$regex": "login|auth|permission|token|clearance|mfa|security", "$options": "i"}},
                {"message": {"$regex": "login|auth|permission|token|clearance|mfa|security", "$options": "i"}},
            ]
        })

    search = (filters.get("q") or "").strip()
    if search:
        pattern = re.escape(search)
        clauses.append({
            "$or": [
                {"event": {"$regex": pattern, "$options": "i"}},
                {"message": {"$regex": pattern, "$options": "i"}},
                {"details": {"$regex": pattern, "$options": "i"}},
                {"request.path": {"$regex": pattern, "$options": "i"}},
                {"action.path": {"$regex": pattern, "$options": "i"}},
                {"user.username": {"$regex": pattern, "$options": "i"}},
                {"user.displayname": {"$regex": pattern, "$options": "i"}},
                {"actor.username": {"$regex": pattern, "$options": "i"}},
                {"entity_id": {"$regex": pattern, "$options": "i"}},
                {"related_id": {"$regex": pattern, "$options": "i"}},
            ]
        })

    if not clauses:
        return {}
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def _format_log_entry(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a raw admin log entry into a UI friendly payload."""
    request_data = doc.get("request") or doc.get("action") or {}
    legacy_action = None
    if not isinstance(request_data, dict):
        legacy_action = str(request_data)
        request_data = {}
    environ = request_data.get("environ") or {}
    headers = request_data.get("headers")

    def _extract_user_agent():
        ua = request_data.get("user_agent") or environ.get("HTTP_USER_AGENT")
        if ua:
            return ua
        if isinstance(headers, dict):
            return headers.get("User-Agent") or headers.get("user-agent")
        if isinstance(headers, str) and "User-Agent" in headers:
            try:
                return headers.split("User-Agent:")[1].split("\\r")[0].strip()
            except Exception:
                return headers
        return "—"

    method = request_data.get("method") or environ.get("REQUEST_METHOD") or "—"
    path = (
        request_data.get("path")
        or request_data.get("full_path")
        or request_data.get("url")
        or environ.get("PATH_INFO")
        or "—"
    )
    if legacy_action and method == "—":
        method = "ACTION"
    if legacy_action and path == "—":
        path = legacy_action
    remote_addr = request_data.get("remote_addr") or environ.get("REMOTE_ADDR") or "—"

    timestamp = doc.get("timestamp")
    if isinstance(timestamp, datetime):
        timestamp_display = timestamp.strftime("%Y-%m-%d %H:%M:%S")
        timestamp_iso = timestamp.replace(tzinfo=timezone.utc).isoformat()
        rel_minutes = max(int((utcnow() - timestamp).total_seconds() // 60), 0)
    else:
        timestamp_display = str(timestamp) if timestamp else "—"
        timestamp_iso = timestamp_display
        rel_minutes = None

    user_doc = doc.get("user") or doc.get("actor") or {}
    if not isinstance(user_doc, dict):
        user_doc = {"username": str(user_doc), "displayname": str(user_doc)}
    by = {
        "id": str(user_doc.get("_id") or user_doc.get("id")) if (user_doc.get("_id") or user_doc.get("id")) else None,
        "username": user_doc.get("username") or _("Tuntematon"),
        "displayname": user_doc.get("displayname") or user_doc.get("username") or _("Tuntematon"),
        "profile_picture": user_doc.get("profile_picture"),
        "email": user_doc.get("email"),
    }

    session_info = doc.get("session") or {}
    session_id = (
        session_info.get("sid")
        or session_info.get("session_id")
        or doc.get("session_id")
        or "—"
    )

    sensitive_keys = ("password", "passwd", "token", "secret", "authorization", "cookie", "csrf")

    def _redact_payload(value):
        if isinstance(value, dict):
            return {
                key: "[REDACTED]" if any(part in str(key).lower() for part in sensitive_keys) else _redact_payload(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [_redact_payload(item) for item in value]
        return value

    def _stringify_payload(value):
        if value in (None, "", {}, []):
            return ""
        value = _redact_payload(value)
        if isinstance(value, (dict, list)):
            try:
                return json.dumps(value, ensure_ascii=False, default=str)
            except Exception:
                return str(value)
        return str(value)

    request_meta = {
        "endpoint": request_data.get("endpoint") or request_data.get("url_rule"),
        "blueprint": request_data.get("blueprint"),
        "full_path": request_data.get("full_path") or request_data.get("url"),
        "referrer": request_data.get("referrer")
        or (headers.get("Referer") if isinstance(headers, dict) else None),
        "view_args": _stringify_payload(request_data.get("view_args")),
        "args": _stringify_payload(request_data.get("args")),
        "form": _stringify_payload(request_data.get("form")),
        "json": _stringify_payload(request_data.get("json")),
    }

    details_text = _redact_payload(doc.get("details"))
    if isinstance(details_text, (dict, list)):
        try:
            details_text = json.dumps(details_text, ensure_ascii=False, default=str)
        except Exception:
            details_text = str(details_text)
    elif details_text is not None:
        details_text = str(details_text)

    event = doc.get("event") or doc.get("message") or legacy_action or ""
    event_lc = str(event).lower()
    if any(term in event_lc for term in ("login", "auth", "permission", "token", "clearance", "mfa", "security")):
        category = "security"
    elif method in ("POST", "PUT", "PATCH", "DELETE"):
        category = "change"
    elif method == "GET":
        category = "read"
    else:
        category = "system"

    entity_doc = doc.get("entity") if isinstance(doc.get("entity"), dict) else {}

    return {
        "id": str(doc.get("_id")),
        "timestamp": timestamp_display,
        "timestamp_iso": timestamp_iso,
        "relative_minutes": rel_minutes,
        "event": str(event),
        "category": category,
        "action": {
            "method": method,
            "path": path,
            "remote_addr": remote_addr,
            "user_agent": _extract_user_agent(),
        },
        "by": by,
        "session_id": session_id,
        "details": details_text,
        "request_meta": request_meta,
        "entity": {
            "type": doc.get("entity_type") or entity_doc.get("type"),
            "id": doc.get("entity_id") or doc.get("demo_id") or doc.get("related_id") or entity_doc.get("id"),
        },
    }

def get_admin_activity(page=1, per_page=20, query=None):
    """Return formatted admin activity logs with pagination."""
    skip = (page - 1) * per_page
    cursor = (
        mongo.admin_logs.find(query or {})
        .sort([("timestamp", -1), ("_id", -1)])
        .skip(skip)
        .limit(per_page)
    )
    return [_format_log_entry(doc) for doc in cursor]


# Admin statistics page
from math import ceil
from flask import request, render_template

STATS_PERIODS = (1, 7, 30, 90)


def _registration_stats(db, days, now):
    """Count accounts and distinct submitted demos over Helsinki calendar days."""
    today = now.astimezone(HELSINKI_TZ).date()
    first = today - timedelta(days=days - 1)
    start = HELSINKI_TZ.localize(datetime.combine(first, datetime.min.time()))
    # Registration inserts an ObjectId without a separate creation timestamp.
    # ObjectIds have second precision, so include the current second.
    accounts = db.users.count_documents({"_id": {
        "$gte": ObjectId.from_datetime(start),
        "$lt": ObjectId.from_datetime(now + timedelta(seconds=1)),
    }})
    # Both Go and Flask write submitted_at. Recurring occurrences generated
    # by the scheduler are not new submissions. Merged entries share a demo ID.
    submissions = db.submitters.aggregate([
        {"$match": {"submitted_at": {"$gte": start, "$lte": now}, "demonstration_id": {"$ne": None}}},
        {"$group": {"_id": "$demonstration_id"}},
        {"$count": "count"},
    ])
    return {
        "days": days,
        "new_accounts": accounts,
        "submitted_demos": next(submissions, {}).get("count", 0),
    }


def _stats_period():
    days = request.args.get("days", type=int)
    return days if days in STATS_PERIODS else 30


@admin_bp.route("/stats")
@login_required
@admin_required
@permission_required("VIEW_ANALYTICS")
def stats():
    """Render statistics page with user, organization, and demo analytics."""
    try:
        page, per_page = parse_admin_pagination(request.args)
        include_past = (request.args.get("include_past") or "0").lower() in {
            "1",
            "true",
            "yes",
        }
        scope_query, has_global_scope = _analytics_demo_scope(current_user)
        (
            rows,
            analytics_count,
            total_views,
            visible_demo_count,
            future_demo_count,
            page,
        ) = _build_analytics_summary(
            include_past,
            page,
            per_page,
            scope_query=scope_query,
        )
        now = utcnow().replace(tzinfo=timezone.utc)
        days = _stats_period()
        pagination = build_admin_pagination(
            "admin.stats",
            total_count=analytics_count,
            page=page,
            per_page=per_page,
            query_args={"include_past": "1" if include_past else "", "days": days},
        )
        _log_admin_event(
            "stats_view",
            page=page,
            per_page=per_page,
            include_past=include_past,
        )
        return render_template(
            f"{_ADMIN_TEMPLATE_FOLDER}stats.html",
            rows=rows,
            analytics_count=analytics_count,
            total_views=total_views,
            avg_views=round(total_views / analytics_count, 2)
            if analytics_count
            else 0,
            visible_demo_count=visible_demo_count,
            future_demo_count=future_demo_count,
            include_past=include_past,
            show_global_counts=has_global_scope,
            total_users=mongo.users.count_documents({}) if has_global_scope else None,
            total_organizations=mongo.organizations.count_documents({})
            if has_global_scope
            else None,
            activity=_registration_stats(mongo, days, now) if has_global_scope else None,
            periods=STATS_PERIODS,
            last_updated=now.astimezone(HELSINKI_TZ).strftime("%H.%M"),
            **pagination,
        )
    except Exception as e:
        logger.error(f"Error rendering stats page: {e}")
        _log_admin_event("stats_view_error", reason=str(e))
        flash_message("Tilastojen lataaminen epäonnistui.", "danger")
        return redirect(url_for("admin.admin_dashboard"))


def _parse_demo_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, (date,)):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%fZ"):
            try:
                return datetime.strptime(value, fmt).date()
            except ValueError:
                continue
    return None


def _analytics_demo_scope(user) -> tuple[dict, bool]:
    """Return the demonstrations visible to the current analytics viewer."""
    has_full_permissions = getattr(user, "has_full_permissions", None)
    if getattr(user, "global_admin", False) or (
        callable(has_full_permissions) and has_full_permissions()
    ):
        return {}, True

    permission_scopes = list(user._perm_in("VIEW_ANALYTICS"))
    if "global" in {str(scope) for scope in permission_scopes}:
        return {}, True

    organization_ids = [
        ObjectId(scope)
        for scope in permission_scopes
        if ObjectId.is_valid(str(scope))
    ]
    city_keys = (
        user.scoped_city_keys_for("VIEW_ANALYTICS")
        if hasattr(user, "scoped_city_keys_for")
        else []
    )
    city_names = [
        city for city in CITY_LIST if normalize_city_key(city) in city_keys
    ]
    editor_ids = [user.id]
    if getattr(user, "_id", None) is not None:
        editor_ids.append(user._id)
    permission_filters = [{"editors": {"$in": editor_ids}}]
    if organization_ids:
        permission_filters.append(
            {
                "organizers": {
                    "$elemMatch": {"organization_id": {"$in": organization_ids}}
                }
            }
        )
    if city_keys:
        permission_filters.append(
            {
                "$or": [
                    {"city_key": {"$in": city_keys}},
                    {"city": {"$in": city_names}},
                ]
            }
        )
    return {"$or": permission_filters}, False


def _future_demo_ids(scope_query=None) -> set[ObjectId]:
    today = utcnow().date()
    ids: set[ObjectId] = set()
    cursor = mongo.demonstrations.find(
        {
            "$and": [scope_query or {}, {"date": {"$exists": True}}],
        }
        if scope_query
        else {"date": {"$exists": True}},
        {"_id": 1, "date": 1},
    )
    for doc in cursor:
        parsed = _parse_demo_date(doc.get("date"))
        if parsed and parsed >= today:
            ids.add(doc["_id"])
    return ids


def _build_analytics_summary(
    include_past: bool,
    page: int,
    per_page: int,
    *,
    scope_query=None,
):
    # Views come from the same counters as each demo's analytics page, so
    # the list and the page agree.
    from mielenosoitukset_fi.utils.site_analytics import get_demonstration_view_totals

    visible = {
        doc["_id"]: doc
        for doc in mongo.demonstrations.find(
            scope_query or {}, {"_id": 1, "slug": 1, "running_number": 1, "title": 1, "date": 1}
        )
    }
    visible_ids = set(visible)
    future_ids = _future_demo_ids(scope_query)
    selected_ids = visible_ids if include_past else (future_ids & visible_ids)
    totals = get_demonstration_view_totals(visible[did] for did in selected_ids)
    ranked = sorted(
        ((did, views) for did, views in totals.items() if views > 0),
        key=lambda item: (-item[1], str(item[0])),
    )
    total_count = len(ranked)
    total_views = sum(views for _, views in ranked)

    total_pages = max(1, (total_count + per_page - 1) // per_page)
    page = min(max(page, 1), total_pages)
    skip = (page - 1) * per_page
    rows = []
    for did, views in ranked[skip:skip + per_page]:
        info = visible.get(did, {})
        rows.append(
            {
                "id": str(did),
                "views": int(views),
                "title": info.get("title"),
                "date": info.get("date"),
            }
        )
    return (
        rows,
        total_count,
        total_views,
        len(visible_ids),
        len(future_ids),
        page,
    )


@admin_bp.route("/api/stats/summary")
@login_required
@admin_required
@permission_required("VIEW_ANALYTICS")
def stats_summary_api():
    """Return stats payload for the admin dashboard."""
    page, per_page = parse_admin_pagination(request.args)
    include_past = (request.args.get("include_past") or "0").lower() in {"1", "true", "yes"}
    scope_query, has_global_scope = _analytics_demo_scope(current_user)

    (
        rows,
        total_count,
        total_views,
        visible_demo_count,
        future_demo_count,
        page,
    ) = _build_analytics_summary(
        include_past,
        page,
        per_page,
        scope_query=scope_query,
    )
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    avg_views = round(total_views / total_count, 2) if total_count else 0

    return jsonify(
        {
            "summary": {
                "activity": _registration_stats(mongo, _stats_period(), utcnow().replace(tzinfo=timezone.utc))
                if has_global_scope else None,
                "total_users": mongo.users.count_documents({})
                if has_global_scope
                else None,
                "active_users": mongo.users.count_documents({"confirmed": True})
                if has_global_scope
                else None,
                "total_organizations": mongo.organizations.count_documents({})
                if has_global_scope
                else None,
                "total_demos": visible_demo_count,
                "total_demos_future": future_demo_count,
                "total_views": total_views,
                "avg_views": avg_views,
                "last_updated": utcnow().isoformat() + "Z",
            },
            "analytics": {
                "rows": rows,
                "page": page,
                "per_page": per_page,
                "total_pages": total_pages,
                "total_count": total_count,
                "include_past": include_past,
            },
        }
    )


def _bounded_int(value, *, default, low, high):
    """Parse a query value to an int clamped to ``low..high``; junk gives ``default``."""
    try:
        return min(max(int(value), low), high)
    except (TypeError, ValueError):
        return default


def _matomo_config():
    url = current_app.config.get("MATOMO_API_URL") or os.getenv("MATOMO_API_URL")
    token = current_app.config.get("MATOMO_API_TOKEN") or os.getenv("MATOMO_API_TOKEN")
    site_id = current_app.config.get("MATOMO_SITE_ID") or os.getenv("MATOMO_SITE_ID")
    if url and token and site_id:
        return {"url": url, "token": token, "site_id": site_id}
    return None


@admin_bp.route("/api/stats/matomo-live")
@login_required
@admin_required
@global_permission_required("VIEW_ANALYTICS")
def stats_matomo_live():
    cfg = _matomo_config()
    if not cfg:
        return jsonify({"enabled": False, "reason": "missing_config"})
    params = {
        "module": "API",
        "method": "Live.getLastVisitsDetails",
        "idSite": cfg["site_id"],
        "period": "day",
        "date": "today",
        "format": "JSON",
        "token_auth": cfg["token"],
        "filter_limit": _bounded_int(request.args.get("limit"), default=5, low=1, high=50),
    }
    try:
        resp = requests.get(cfg["url"], params=params, timeout=5)
        resp.raise_for_status()
        payload = resp.json()
        visits = []
        for visit in payload[: params["filter_limit"]]:
            visits.append(
                {
                    "id": visit.get("idVisit"),
                    "country": visit.get("country"),
                    "visitLocalTime": visit.get("visitLocalTime"),
                    "actions": len(visit.get("actionDetails", [])),
                    "deviceType": visit.get("deviceType"),
                }
            )
        return jsonify({"enabled": True, "visits": visits})
    except Exception as exc:
        logger.exception("Matomo live fetch failed")
        return jsonify({"enabled": False, "reason": str(exc)})


# ── Admin status dashboard ────────────────────────────────────────────────────

def _collect_infra_health() -> dict:
    """Collect infrastructure health checks."""
    services = []

    # MongoDB
    try:
        _t0 = __import__("time").monotonic()
        mongo.command("ping")
        ms = round((__import__("time").monotonic() - _t0) * 1000)
        db_stats = mongo.command("dbStats")
        services.append({
            "name": "MongoDB",
            "status": "ok",
            "message": f"Ping {ms} ms · {db_stats.get('collections', '?')} kokoelmat · {round(db_stats.get('dataSize', 0) / 1048576, 1)} MB",
        })
    except Exception as exc:
        services.append({"name": "MongoDB", "status": "err", "message": str(exc)})

    # Redis / cache
    try:
        _t0 = __import__("time").monotonic()
        cache.set("_admin_status_ping", True, timeout=5)
        ms = round((__import__("time").monotonic() - _t0) * 1000)
        services.append({"name": "Redis", "status": "ok", "message": f"Ping {ms} ms"})
    except Exception as exc:
        services.append({"name": "Redis", "status": "err", "message": str(exc)})

    # S3
    try:
        from botocore.exceptions import ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError
        from mielenosoitukset_fi.utils.s3 import s3_probe_client

        probe = s3_probe_client()
        if probe is None:
            raise RuntimeError("S3 client not initialised")
        try:
            probe.list_buckets()
        except (ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError):
            services.append({"name": "S3 / Tiedostovarasto", "status": "err", "message": _("S3 ei vastaa")})
        else:
            services.append({"name": "S3 / Tiedostovarasto", "status": "ok", "message": "Saavutettavissa"})
    except Exception as exc:
        services.append({"name": "S3 / Tiedostovarasto", "status": "err", "message": str(exc)})

    return {"services": services, "all_ok": all(s["status"] == "ok" for s in services)}


def _collect_server_stats() -> dict:
    """Collect OS-level and process stats."""
    import os, time as _time

    # Uptime
    try:
        uptime_s = _time.monotonic()
        days = int(uptime_s // 86400)
        hours = int((uptime_s % 86400) // 3600)
        mins = int((uptime_s % 3600) // 60)
        uptime_str = f"{days}d {hours}h {mins}m" if days else f"{hours}h {mins}m"
    except Exception:
        uptime_str = "—"

    # Memory (from /proc if available)
    mem = {"used_mb": 0, "total_mb": 0, "pct": 0}
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    mem["used_mb"] = round(int(line.split()[1]) / 1024)
    except Exception:
        pass

    # Disk
    try:
        st = os.statvfs("/var/www/mielenosoitukset_fi")
        total_gb = round((st.f_blocks * st.f_frsize) / (1024 ** 3), 1)
        free_gb  = round((st.f_bavail * st.f_frsize) / (1024 ** 3), 1)
        used_pct = round(((st.f_blocks - st.f_bavail) / st.f_blocks) * 100)
    except Exception:
        total_gb, free_gb, used_pct = 0, 0, 0

    # Gunicorn workers (count from filesystem)
    workers = 0
    try:
        import glob as _glob
        workers = len(_glob.glob("/tmp/gunicorn_*.pid"))
    except Exception:
        pass

    return {
        "uptime": uptime_str,
        "memory": mem,
        "disk": {"total_gb": total_gb, "free_gb": free_gb, "used_pct": used_pct},
        "workers": workers,
        "python": __import__("sys").version.split()[0],
    }


def _collect_collection_counts() -> dict:
    """Get document counts for key collections."""
    collections = {
        "users": "users",
        "organizations": "organizations",
        "demonstrations": "demonstrations",
        "cases": "cases",
        "admin_logs": "admin_logs",
        "login_logs": "login_logs",
        "demo_suggestions": "demo_suggestions",
    }
    counts = {}
    for label, coll_name in collections.items():
        try:
            counts[label] = mongo[coll_name].count_documents({})
        except Exception:
            counts[label] = "—"
    return counts


def _collect_recent_errors() -> list:
    """Fetch recent error-level log entries."""
    try:
        cursor = (
            mongo.admin_logs
            .find({"level": "error"})
            .sort("_id", -1)
            .limit(10)
        )
        errors = []
        for doc in cursor:
            ts = doc.get("timestamp")
            if hasattr(ts, "strftime"):
                ts = ts.strftime("%d.%m %H:%M")
            errors.append({
                "timestamp": str(ts) if ts else "—",
                "event": doc.get("event", "—"),
                "message": (doc.get("details") or {}).get("error", "")[:120],
            })
        return errors
    except Exception:
        return []


@admin_bp.route("/status")
@login_required
@admin_required
def admin_status():
    """Admin system status dashboard."""
    _require_global_admin_surface()
    from mielenosoitukset_fi.utils.time_utils import utcnow as _utcnow
    import time as _time

    start = _time.monotonic()

    infra = _collect_infra_health()
    server = _collect_server_stats()
    counts = _collect_collection_counts()
    recent_errors = _collect_recent_errors()
    dashboard = _calculate_dashboard_snapshot()
    try:
        operations = collect_operational_metrics(mongo)
    except Exception:
        logger.exception("Failed to collect operational status metrics")
        operations = None

    latency_ms = round((_time.monotonic() - start) * 1000)
    now = _utcnow().replace(tzinfo=timezone.utc).strftime("%d.%m.%Y %H:%M:%S UTC")

    _log_admin_event("admin_status_view")

    return render_template(
        "admin_V2/status.html",
        infra=infra,
        server=server,
        counts=counts,
        recent_errors=recent_errors,
        dashboard=dashboard,
        operations=operations,
        updated_at=now,
        latency_ms=latency_ms,
    )


def _render_manual(page):
    from . import manual_registry

    previous_page, next_page = manual_registry.neighbours(page)
    meta = manual_registry.PAGES[page]
    parent = manual_registry.PAGES.get(meta.get("parent") or "")
    return render_template(
        f"manuals/{page}.html",
        current_page=page,
        manual_page_meta=meta,
        manual_parent_title=parent["title"] if parent else None,
        manual_groups=manual_registry.nav_groups(),
        manual_search_index=manual_registry.search_index(),
        manual_tasks=manual_registry.tasks_for(current_user),
        manual_can_open=lambda access: manual_registry.can_open(current_user, access),
        manual_url=manual_registry.page_url,
        manual_previous=previous_page,
        manual_next=next_page,
    )


@admin_bp.route("/manual/")
@login_required
def manual():
    _log_admin_event("manual_index_view")
    return _render_manual("index")


@admin_bp.route("/manual/<path:page>")
@login_required
def manual_page(page):
    from . import manual_registry

    # Only listed pages are served; any other path is a 404 and never
    # reaches the template loader.
    if page not in manual_registry.PAGES:
        abort(404)
    if page == "index":
        return redirect(url_for("admin.manual"))
    _log_admin_event("manual_page_view", page=page)
    return _render_manual(page)

@admin_bp.route("/logs")
@login_required
@admin_required
@global_permission_required("VIEW_LOGS")
def logs():
    user_cursor = (
        mongo.users.find({}, {"displayname": 1, "username": 1})
        .sort([("username", 1), ("_id", 1)])
    )
    users = [
        {
            "id": str(doc["_id"]),
            "name": doc.get("displayname") or doc.get("username") or _("Tuntematon"),
        }
        for doc in user_cursor
    ]

    method_set = set(filter(None, mongo.admin_logs.distinct("request.method")))
    method_set.update(filter(None, mongo.admin_logs.distinct("action.method")))
    action_types = sorted(method_set)

    filters = {
        "user": (request.args.get("user") or "").strip(),
        "start_date": (request.args.get("start_date") or "").strip(),
        "end_date": (request.args.get("end_date") or "").strip(),
        "action_type": (request.args.get("action_type") or "").strip(),
        "category": (request.args.get("category") or "").strip(),
        "q": (request.args.get("q") or "").strip(),
    }
    query = _build_logs_query(filters)
    total_count = mongo.admin_logs.count_documents({})
    filtered_count = mongo.admin_logs.count_documents(query)
    page, per_page = parse_admin_pagination(request.args)
    pagination = build_admin_pagination(
        "admin.logs",
        total_count=filtered_count,
        page=page,
        per_page=per_page,
        query_args=filters,
    )
    entries = get_admin_activity(
        pagination["current_page"],
        per_page,
        query,
    )

    _log_admin_event("admin_logs_view")
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}logs.html",
        users=users,
        action_types=action_types,
        entries=entries,
        filters=filters,
        total_count=total_count,
        filtered_count=filtered_count,
        clear_filters_url=url_for("admin.logs"),
        **pagination,
    )


@admin_bp.route("/api/logs")
@login_required
@admin_required
@global_permission_required("VIEW_LOGS")
def api_logs():
    """API endpoint to fetch admin logs with pagination.

    Parameters
    ----------
    page : int, optional
        The page number to retrieve, by default 1
    per_page : int, optional
        The number of items per page: 20, 50 or 100, by default 20

    Returns
    -------
    dict
        A dictionary containing the logs and pagination info
    """
    # Same page-size allowlist as the HTML views; bad numbers fall back to
    # defaults instead of failing with a 500.
    page, per_page = parse_admin_pagination(request.args)
    filters = {
        "user": request.args.get("user"),
        "start_date": request.args.get("start_date"),
        "end_date": request.args.get("end_date"),
        "action_type": request.args.get("action_type"),
        "category": request.args.get("category"),
        "q": request.args.get("q"),
    }
    try:
        query = _build_logs_query(filters)
        logs = get_admin_activity(page, per_page, query)
        total_logs = mongo.admin_logs.count_documents(query)
        total_pages = (total_logs + per_page - 1) // per_page
    except Exception as e:
        logger.error(e)
        _log_admin_event("admin_logs_api_error", reason=str(e))
        raise

    _log_admin_event(
        "admin_logs_api",
        page=page,
        per_page=per_page,
        filters=_json_safe(filters),
    )
    return {
        "logs": logs,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
        "total_logs": total_logs,
    }, {"Content-Type": "application/json"}


def get_user_role_counts():
    """Fetch the count of users by role."""
    user_roles = mongo.users.aggregate(
        [{"$group": {"_id": "$role", "count": {"$sum": 1}}}]
    )
    return {role["_id"]: role["count"] for role in user_roles}

# Analytics live in one place: "Tilastot" lists the demos the admin may see,
# "Palvelun analytiikka" covers the whole site and each demo has one analytics
# page (admin_site_analytics.site_demo_analytics). The old pages redirect so
# bookmarks keep working.
@admin_bp.route("/demo_analytics")
@login_required
@admin_required
@permission_required("VIEW_ANALYTICS")
def admin_analytics():
    """Old "most viewed" list: the same list is on the Tilastot page."""
    return redirect(url_for("admin.stats", include_past=1), code=302)


@admin_bp.route("/per_demo_analytics/<demo_id>")
@login_required
@admin_required
@permission_required("VIEW_ANALYTICS", _type="DEMONSTRATION")
def demo_analytics(demo_id):
    """Old per-demo page: one analytics page per demo now."""
    if not ObjectId.is_valid(str(demo_id)):
        abort(404)
    return redirect(url_for("admin_site_analytics.site_demo_analytics", demo_id=str(demo_id)), code=302)


@admin_bp.app_template_global("analytics_has_global_scope")
def analytics_has_global_scope():
    """True when the admin may see site-wide analytics (not only own demos)."""
    try:
        return _analytics_demo_scope(current_user)[1]
    except Exception:
        return False


from datetime import datetime, timedelta, timezone
from collections import defaultdict
from bson.objectid import ObjectId
import math

def recommend_demos_no_user(top_n=5, weights=None):
    if weights is None:
        weights = {"trending": 0.5, "popularity": 0.3, "recency": 0.1, "category": 0.1}

    now_utc = datetime.now(timezone.utc)
    yesterday_utc = now_utc - timedelta(days=1)

    demo_scores = {}
    category_trending = defaultdict(int)

    # --- Step 1: Aggregate analytics and build category trending ---
    for doc in mongo["d_analytics"].find({}, {"analytics": 1}):
        demo_id = str(doc["_id"])
        analytics = doc.get("analytics", {})

        trending_views = 0
        total_views = 0

        for day_str, hours in analytics.items():
            for hour_str, minutes in hours.items():
                for minute_str, count in minutes.items():
                    try:
                        dt = datetime.strptime(f"{day_str} {hour_str}:{minute_str}", "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
                        total_views += count
                        if yesterday_utc <= dt <= now_utc:
                            trending_views += count
                    except Exception:
                        continue

        demo_scores[demo_id] = {"trending": trending_views, "popularity": total_views}

        # Fetch demo tags
        demo = mongo.demonstrations.find_one({"_id": ObjectId(demo_id)}, {"tags": 1, "created_at": 1})
        tags = demo.get("tags", []) if demo else []
        demo_scores[demo_id]["tags"] = tags
        demo_scores[demo_id]["created_at"] = demo.get("created_at", now_utc - timedelta(days=30)) if demo else now_utc - timedelta(days=30)

        for tag in tags:
            category_trending[tag] += trending_views

    # Normalize trending and popularity
    max_trending = max([v["trending"] for v in demo_scores.values()] + [1])
    max_popularity = max([v["popularity"] for v in demo_scores.values()] + [1])
    max_category = max(category_trending.values() or [1])

    for demo_id, scores in demo_scores.items():
        scores["trending"] /= max_trending
        scores["popularity"] /= max_popularity
        scores["recency"] = math.exp(-(now_utc - scores["created_at"]).days / 30)
        scores["category"] = sum(category_trending[tag] for tag in scores["tags"]) / max_category

        scores["final_score"] = sum(scores[k] * weights[k] for k in weights)

    # Sort demos by final score
    top_demos = sorted(demo_scores.items(), key=lambda x: x[1]["final_score"], reverse=True)[:top_n]

    # Return enriched results
    results = []
    for d_id, scores in top_demos:
        demo = mongo.demonstrations.find_one({"_id": ObjectId(d_id)}, {"title": 1})
        results.append({
            "demo_id": d_id,
            "title": demo.get("title", "Unknown") if demo else "Unknown",
            "score": scores["final_score"]
        })

    return results

# route that returns the result of the recommend demos thin

@admin_bp.route("/api/demos/recommendations")
@login_required
def api_demos_recommendations():
    """
    Get demo recommendations for a user.
    """
    recommendations = recommend_demos_no_user()
    _log_admin_event("recommendations_api_called", count=len(recommendations))
    return jsonify(recommendations)

from flask import jsonify
from datetime import datetime, timedelta, timezone
@admin_bp.route("/api/demos/nousussa")
@login_required
@admin_required
@global_permission_required("VIEW_ANALYTICS")
def api_demos_nousussa():
    """
    List demos that are 'nousussa' (rising) — sorted by views in the last 24 hours.
    Accepts optional query parameter:
      - limit: number of demos to return (default 5)
    """
    now_utc = datetime.now(timezone.utc)
    yesterday_utc = now_utc - timedelta(days=1)

    # Get limit from query string, default to 5
    try:
        limit = int(request.args.get("limit", 5))
        limit = max(1, min(limit, 50))  # optional: cap at 50 to prevent abuse
    except ValueError:
        limit = 5

    demo_views = []

    # Fetch all demos analytics
    for doc in mongo["d_analytics"].find({}, {"analytics": 1, "_id": 1}):
        demo_id = str(doc["_id"])
        analytics = doc.get("analytics", {})

        views_last_24h = 0

        for day_str, hours in analytics.items():
            for hour_str, minutes in hours.items():
                for minute_str, count in minutes.items():
                    try:
                        dt = datetime.strptime(f"{day_str} {hour_str}:{minute_str}", "%Y-%m-%d %H:%M")
                        dt = dt.replace(tzinfo=timezone.utc)
                        if yesterday_utc <= dt <= now_utc:
                            views_last_24h += count
                    except Exception:
                        continue

        if views_last_24h > 0:
            demo_views.append({
                "demo_id": demo_id,
                "views_last_24h": views_last_24h
            })

    # Sort demos descending by views_last_24h
    demo_views.sort(key=lambda x: x["views_last_24h"], reverse=True)

    # Limit results
    demo_views = demo_views[:limit]

    # Optionally, fetch demo names/titles
    for d in demo_views:
        demo_data = mongo["demonstrations"].find_one({"_id": ObjectId(d["demo_id"])}, {"title": 1})
        d["title"] = demo_data.get("title") if demo_data else "Unknown"

    _log_admin_event("demos_nousussa_requested", limit=limit, returned=len(demo_views))
    return jsonify({
        "demos": demo_views,
        "generated_at": now_utc.isoformat(),
        "limit": limit
    })


@admin_bp.route("/analytics/overall_24h")
@login_required
@admin_required
@global_permission_required("VIEW_ANALYTICS")
def analytics_overall_24h():
    now = datetime.now(HELSINKI_TZ).replace(second=0, microsecond=0)
    yesterday = now - timedelta(days=1)

    # ── 1️⃣  Interval from query string ──────────────────────────
    try:
        interval = int(request.args.get("interval", 5))
        assert interval in {1, 5, 15, 30, 60, 120}
    except (ValueError, AssertionError):
        interval = 5                                             # safe default

    # ── 2️⃣  Build empty timeline – keys are **bucket start** UTC ─
    timeline   = defaultdict(int)                               # minute‑bucket → views
    label_map  = {}                                              # bucket → pretty label

    cur = yesterday
    while cur <= now:
        key              = cur.strftime("%Y-%m-%d %H:%M")        # canonical key
        timeline[key]    = 0
        label_map[key]   = (cur.strftime("%Y-%m-%d %H:%M")
                            if cur.date() != now.date()
                            else cur.strftime("%H:%M"))
        cur += timedelta(minutes=interval)

    # ── 3️⃣  Aggregate all demos into those buckets ──────────────
    for doc in mongo["d_analytics"].find({}, {"analytics": 1}):
        analytics = doc.get("analytics", {})

        # only two days are relevant for a moving 24 h window
        for day_str in {yesterday.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")}:
            for hour_str, hour_data in analytics.get(day_str, {}).items():
                for minute_str, count in hour_data.items():
                    # zero‑pad minutes to guarantee “%M” matches
                    minute = f"{int(minute_str):02d}"
                    try:
                        ts = datetime.strptime(
                            f"{day_str} {hour_str}:{minute}", "%Y-%m-%d %H:%M"
                        )
                        ts = HELSINKI_TZ.localize(ts)
                    except ValueError:
                        continue

                    if not (yesterday <= ts <= now):
                        continue

                    # Bucket start for this interval
                    rounded = ts - timedelta(
                        minutes=ts.minute % interval,
                        seconds=ts.second,
                        microseconds=ts.microsecond
                    )

                    key = rounded.strftime("%Y-%m-%d %H:%M")
                    timeline[key] += count

    # ── 4️⃣  Prepare data for Chart.js ───────────────────────────
    sorted_keys = sorted(timeline.keys())

    # Always (re)generate label_map here to avoid KeyErrors
    label_map = {
        k: (datetime.strptime(k, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")
            if datetime.strptime(k, "%Y-%m-%d %H:%M").date() != now.date()
            else datetime.strptime(k, "%Y-%m-%d %H:%M").strftime("%H:%M"))
        for k in sorted_keys
    }

    labels = [label_map[k] for k in sorted_keys]
    data   = [timeline[k] for k in sorted_keys]


    _log_admin_event("analytics_overall_24h_view", interval=interval)
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}overall_24h_analytics.html",
        chart_labels = labels,
        chart_data   = data,
        interval     = interval          # so the template can show current setting / dropdown
    )


@admin_bp.route("/api/analytics/overall_24h")
@login_required
@admin_required
@global_permission_required("VIEW_ANALYTICS")
def analytics_overall_24h_api():
    now_hel = datetime.now(HELSINKI_TZ).replace(second=0, microsecond=0)
    yesterday_hel = now_hel - timedelta(days=1)

    try:
        interval = int(request.args.get("interval", 5))
        assert interval in {1,5,15,30,60,120}
    except Exception:
        interval = 5

    timeline = defaultdict(int)

    # Get all docs from d_analytics collection
    for doc in mongo["d_analytics"].find({}, {"analytics": 1}):
        analytics = doc.get("analytics", {})

        for day_str, hours in analytics.items():  # "2024-11-21"
            for hour_str, minutes in hours.items():  # "17"
                for minute_str, count in minutes.items():  # "53"
                    try:
                        dt_hel = datetime.strptime(
                            f"{day_str} {hour_str}:{minute_str}", "%Y-%m-%d %H:%M"
                        )
                        # attach Helsinki tz info
                        dt_hel = HELSINKI_TZ.localize(dt_hel)

                        # skip if outside last 24h window
                        if not (yesterday_hel <= dt_hel <= now_hel):
                            continue

                        # round down to interval
                        rounded = dt_hel - timedelta(
                            minutes=dt_hel.minute % interval,
                            seconds=dt_hel.second,
                            microseconds=dt_hel.microsecond
                        )
                        key = rounded.strftime("%Y-%m-%d %H:%M")
                        timeline[key] += count
                    except Exception:
                        continue

    # Prepare output arrays
    sorted_keys = sorted(timeline.keys())
    labels = []
    data = []

    for k in sorted_keys:
        dt = datetime.strptime(k, "%Y-%m-%d %H:%M").replace(tzinfo=HELSINKI_TZ)
        label = dt.strftime("%Y-%m-%d %H:%M") if dt.date() != now_hel.date() else dt.strftime("%H:%M")
        labels.append(label)
        data.append(timeline[k])

    _log_admin_event("analytics_overall_24h_api", interval=interval, data_points=len(labels))
    return jsonify({
        "labels": labels,
        "data": data,
        "interval": interval
    })
