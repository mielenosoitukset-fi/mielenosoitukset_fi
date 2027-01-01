"""Admin dashboard for the built-in first-party site analytics.

Reads only pre-aggregated counters (see ``utils/site_analytics.py``) and
renders the site-wide overview plus per-demonstration analytics pages. All
routes are restricted to the existing ``VIEW_ANALYTICS`` permission.
"""

from datetime import timedelta

from bson.objectid import ObjectId
from flask import Blueprint, abort, jsonify, render_template, request
from flask_babel import _
from flask_login import login_required

from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.campaign_analytics import get_campaign_report
from mielenosoitukset_fi.utils.analytics_log_recovery import get_recovered_pages
from mielenosoitukset_fi.utils.site_analytics import (
    DEVICE_LABELS,
    EVENT_LABELS,
    GENERIC_PAGE_TITLES,
    LANGUAGE_LABELS,
    PAGE_TYPE_LABELS,
    REFERRER_LABELS,
    get_breakdown,
    get_demonstration_analytics,
    get_demonstration_identifiers,
    get_event_totals,
    get_overview,
    get_top_event_resources,
    get_top_pages,
    get_traffic_series,
    get_visitor_overview,
    get_visitor_series,
    get_web_vitals_explorer,
    _match_window,
)
from mielenosoitukset_fi.utils.wrappers import (
    admin_required,
    global_permission_required,
    permission_required,
)
from mielenosoitukset_fi.admin.utils import _ADMIN_TEMPLATE_FOLDER, log_admin_action_V2

admin_site_analytics_bp = Blueprint(
    "admin_site_analytics",
    __name__,
    url_prefix="/admin/analytics",
)

_VALID_RANGES = {"7", "14", "30", "90"}


def _parse_range(*, allow_year=False):
    """Read the ?range=days query parameter (default 30 days)."""
    raw = str(request.args.get("range", "30"))
    if raw not in _VALID_RANGES and not (allow_year and raw == "365"):
        return 30
    return int(raw)


def _helsinki_label(value):
    """Format a stored UTC ISO time as Helsinki "11.12.2026 klo 9.05"."""
    from datetime import datetime, timezone

    import pytz

    moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    local = moment.astimezone(pytz.timezone("Europe/Helsinki"))
    return f"{local.day}.{local.month}.{local.year} klo {local.hour}.{local.minute:02d}"


def _parse_days(requested):
    return max(1, min(int(requested or 30), 365))


def _demo_title(page_type, resource_id):
    """Resolve a demonstration id/slug to its title for top-page listings."""
    if page_type != "demonstration" or not resource_id:
        return None
    identifiers = list(get_demonstration_identifiers(resource_id))
    object_id_candidates = [value for value in identifiers if ObjectId.is_valid(value)]
    query = {"$or": [{"slug": {"$in": identifiers}}]}
    if object_id_candidates:
        from bson import ObjectId as _ObjectId

        query["$or"].append({"_id": {"$in": [_ObjectId(v) for v in object_id_candidates]}})
    doc = (
        DatabaseManager().get_instance().get_db().demonstrations.find_one(
            query, {"title": 1}
        )
    )
    return doc.get("title") if doc else None


def _org_title(page_type, resource_id):
    if page_type != "organization" or not resource_id:
        return None
    if not ObjectId.is_valid(str(resource_id)):
        return None
    doc = (
        DatabaseManager().get_instance().get_db().organizations.find_one(
            {"_id": ObjectId(str(resource_id))}, {"name": 1}
        )
    )
    return doc.get("name") if doc else None


def _resolve_titles(rows):
    """Attach known page names and demonstration/organization titles."""
    for row in rows:
        page_type = row.get("page_type")
        resource_id = row.get("resource_id")
        if page_type == "page" and resource_id in GENERIC_PAGE_TITLES:
            row["title"] = GENERIC_PAGE_TITLES[resource_id]
        elif page_type == "campaign" and resource_id == "pride-nakyvaksi":
            row["title"] = "Pride näkyväksi"
        elif page_type == "demonstration":
            row["title"] = _demo_title(page_type, resource_id) or row["title"]
        elif page_type == "organization":
            row["title"] = _org_title(page_type, resource_id) or row["title"]
    return rows


def _page_views_endpoint(page_type, resource_id):
    """Public URL for a top-page row, when it can be built safely."""
    from flask import url_for

    if not resource_id:
        return None
    try:
        if page_type == "page" and resource_id in GENERIC_PAGE_TITLES:
            return resource_id
        if page_type == "demonstration":
            return url_for("demonstration_detail", demo_id=resource_id)
        if page_type == "organization":
            return url_for("org", org_id=resource_id)
    except Exception:
        return None
    return None


@admin_site_analytics_bp.route("/")
@login_required
@admin_required
@global_permission_required("VIEW_ANALYTICS")
def site_overview():
    """Site-wide analytics dashboard built from aggregate counters.

    Needs a global VIEW_ANALYTICS grant: an organization membership's
    analytics right covers only that organization's demonstrations.
    """
    days = _parse_range()
    try:
        overview = get_overview(days=days)
        series = get_traffic_series(days=days)
        visitors = get_visitor_overview(days=days)
        visitor_series = get_visitor_series(days=days)
        top_pages = _resolve_titles(
            get_top_pages(days=days, limit=10, title_resolver=lambda t, r: None)
        )
        top_demos = _resolve_titles(
            get_top_pages(page_type="demonstration", days=days, limit=10, title_resolver=lambda t, r: None)
        )
        languages = get_breakdown("language", days=days)
        devices = get_breakdown("device", days=days)
        referrers = get_breakdown("referrer", days=days)
        events = get_event_totals(days=days)
        search_terms = get_top_event_resources("demo_search", days=days, limit=8)
    except Exception:
        logger.exception("Failed to build site analytics overview")
        abort(503)

    vitals_page = request.args.get("vitals_page", "")
    if vitals_page not in PAGE_TYPE_LABELS:
        vitals_page = ""
    vitals_metric = request.args.get("vitals_metric", "TTFB")
    if vitals_metric not in {"TTFB", "LCP", "INP", "CLS"}:
        vitals_metric = "TTFB"
    vitals_explorer = None
    try:
        vitals_explorer = get_web_vitals_explorer(days=days, metric=vitals_metric)
    except Exception:
        logger.exception("Failed to read Web Vitals page trends")

    from mielenosoitukset_fi.utils import web_vitals_report

    vitals_window = request.args.get("vitals_window", "28d")
    if vitals_window not in web_vitals_report.WINDOWS:
        vitals_window = "28d"
    field_report = field_quality = None
    try:
        field_report = web_vitals_report.field_report(page_type=vitals_page or None)
        field_quality = web_vitals_report.data_quality(days=28)
        for release in field_quality["releases"]:
            release["first_seen_local"] = _helsinki_label(release["first_seen"])
    except Exception:
        logger.exception("Failed to read the Web Vitals field report")
        field_report = field_quality = None

    campaign_error = False
    try:
        campaigns = get_campaign_report(days=days)
    except Exception:
        logger.exception("Failed to read campaign analytics")
        campaigns = []
        campaign_error = True

    recovery_error = False
    try:
        _, start, end = _match_window(days=days)
        recovered_pages = get_recovered_pages(
            DatabaseManager.get_instance().get_db(),
            start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"),
        )
    except Exception:
        logger.exception("Failed to read recovered page requests")
        recovered_pages = None
        recovery_error = True

    rows = [
        {**row, "url": _page_views_endpoint(row["page_type"], row["resource_id"])}
        for row in top_pages
    ]
    demo_rows = [
        {**row, "url": _page_views_endpoint("demonstration", row["resource_id"])}
        for row in top_demos
    ]

    log_admin_action_V2(
        "VIEW_SITE_ANALYTICS",
        None,
    )

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}site_analytics.html",
        range_days=days,
        overview=overview,
        series=series,
        visitors=visitors,
        visitor_series=visitor_series,
        top_pages=rows,
        top_demos=demo_rows,
        languages=languages,
        devices=devices,
        referrers=referrers,
        events=events,
        search_terms=search_terms,
        vitals_page=vitals_page,
        vitals_metric=vitals_metric,
        vitals_explorer=vitals_explorer,
        vitals_window=vitals_window,
        field_report=field_report,
        field_quality=field_quality,
        campaigns=campaigns,
        campaign_error=campaign_error,
        recovered_pages=recovered_pages,
        recovery_error=recovery_error,
        language_labels=LANGUAGE_LABELS,
        device_labels=DEVICE_LABELS,
        referrer_labels=REFERRER_LABELS,
        event_labels=EVENT_LABELS,
        page_type_labels=PAGE_TYPE_LABELS,
    )


@admin_site_analytics_bp.route("/vitals/export.json")
@login_required
@admin_required
@global_permission_required("VIEW_ANALYTICS")
def web_vitals_export():
    """Aggregate Web Vitals field data as JSON for the VELOCITY field report.

    Needs a global VIEW_ANALYTICS grant, because the export covers the whole
    site. The response holds only the daily histogram aggregates and pageview
    counters the dashboard already reads.
    """
    from mielenosoitukset_fi.utils import web_vitals_report

    try:
        days = max(1, min(int(request.args.get("days", 28)), web_vitals_report.EXPORT_MAX_DAYS))
    except (TypeError, ValueError):
        days = 28
    try:
        payload = web_vitals_report.export(days=days)
    except Exception:
        logger.exception("Failed to export Web Vitals field data")
        abort(503)
    log_admin_action_V2("EXPORT_WEB_VITALS", None)
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Disposition"] = 'attachment; filename="web-vitals-field.json"'
    return response


@admin_site_analytics_bp.route("/demonstration/<demo_id>")
@login_required
@admin_required
@permission_required("VIEW_ANALYTICS", _type="DEMONSTRATION")
def site_demo_analytics(demo_id):
    """Analytics for a single demonstration (built-in counters)."""
    days = _parse_range(allow_year=True)
    mongo = DatabaseManager().get_instance().get_db()
    identifiers = get_demonstration_identifiers(demo_id)
    demo_doc = None
    for value in identifiers:
        if ObjectId.is_valid(value):
            demo_doc = mongo.demonstrations.find_one({"_id": ObjectId(value)})
            if demo_doc:
                break
    if not demo_doc:
        abort(404)

    from mielenosoitukset_fi.utils.classes import Demonstration

    try:
        data = get_demonstration_analytics(demo_id, days=days)
    except Exception:
        logger.exception("Failed to build demonstration analytics for %s", demo_id)
        abort(503)

    demo = Demonstration.from_dict(demo_doc)
    log_admin_action_V2(
        "VIEW_DEMO_SITE_ANALYTICS",
        str(demo_doc["_id"]),
    )

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}site_demo_analytics.html",
        range_days=days,
        demo=demo,
        demo_id=str(demo_doc["_id"]),
        data=data,
        language_labels=LANGUAGE_LABELS,
        device_labels=DEVICE_LABELS,
        referrer_labels=REFERRER_LABELS,
    )
