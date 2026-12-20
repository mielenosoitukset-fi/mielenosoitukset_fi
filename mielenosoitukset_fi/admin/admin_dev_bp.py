from bson.objectid import ObjectId
from flask import Blueprint, abort, render_template, request, url_for
from flask_login import login_required, current_user
from flask_babel import _
from datetime import datetime

from mielenosoitukset_fi.utils.wrappers import admin_required, global_permission_required
from .pagination import build_admin_pagination, parse_admin_pagination
from mielenosoitukset_fi.utils import developer_requests
from .utils import mongo, _ADMIN_TEMPLATE_FOLDER

admin_dev_bp = Blueprint("admin_dev", __name__, url_prefix="/admin/developer")


def _serialize_requested_at(value):
    """Return a stable display value for legacy and current request rows."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    return str(value)


@admin_dev_bp.route("/requests", methods=["GET"])
@login_required
@admin_required
@global_permission_required("EDIT_USER")
def list_requests():
    kind = (request.args.get("kind") or "access").strip().lower()
    if kind not in {"access", "scope"}:
        kind = "access"
    status = (request.args.get("status") or "").strip().lower()
    if status not in {"", "pending", "approved", "denied"}:
        status = ""
    page, per_page = parse_admin_pagination(request.args)

    collection = (
        mongo.api_token_requests
        if kind == "access"
        else mongo.developer_scope_requests
    )
    if status == "pending":
        query = {
            "$or": [
                {"status": "pending"},
                {"status": {"$exists": False}},
                {"status": None},
            ]
        }
    else:
        query = {"status": status} if status else {}
    filtered_count = collection.count_documents(query)
    total_count = collection.count_documents({})
    pagination = build_admin_pagination(
        "admin_dev.list_requests",
        total_count=filtered_count,
        page=page,
        per_page=per_page,
        query_args={"kind": kind, "status": status},
    )
    rows = list(
        collection.find(query)
        .sort([("requested_at", -1), ("_id", -1)])
        .skip(pagination["slice_start"])
        .limit(per_page)
    )

    user_ids = [row.get("user_id") for row in rows if row.get("user_id")]
    users = (
        {user["_id"]: user for user in mongo.users.find({"_id": {"$in": user_ids}})}
        if user_ids
        else {}
    )
    apps = {}
    if kind == "scope":
        app_ids = [row.get("app_id") for row in rows if row.get("app_id")]
        apps = (
            {app["_id"]: app for app in mongo.developer_apps.find({"_id": {"$in": app_ids}})}
            if app_ids
            else {}
        )

    for row in rows:
        if (row.get("status") or "pending") == "pending" and not row.get("case_id"):
            # Requests made before cases existed get their case when first listed.
            try:
                row["case_id"] = developer_requests.ensure_case(mongo, kind, row)
            except Exception:
                row["case_id"] = None
        row["case_id"] = str(row["case_id"]) if row.get("case_id") else None
        row["_id"] = str(row["_id"])
        row["user"] = users.get(row.get("user_id"), {})
        row["user_id"] = str(row.get("user_id")) if row.get("user_id") else None
        if kind == "scope":
            row["app"] = apps.get(row.get("app_id"), {})
            row["app_id"] = str(row.get("app_id")) if row.get("app_id") else None
        row["requested_at"] = _serialize_requested_at(row.get("requested_at"))

    active_filters = []
    if status:
        status_labels = {
            "pending": _("Odottaa"),
            "approved": _("Hyväksytty"),
            "denied": _("Hylätty"),
        }
        active_filters.append(
            {
                "label": _("Tila"),
                "value": status_labels[status],
                "remove_url": url_for(
                    "admin_dev.list_requests",
                    kind=kind,
                    per_page=per_page,
                    page=1,
                ),
            }
        )

    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}developer/requests.html",
        rows=rows,
        kind=kind,
        status=status,
        access_count=mongo.api_token_requests.count_documents({}),
        scope_count=mongo.developer_scope_requests.count_documents({}),
        total_count=total_count,
        filtered_count=filtered_count,
        filters_active=bool(active_filters),
        active_filters=active_filters,
        clear_filters_url=url_for(
            "admin_dev.list_requests", kind=kind, per_page=per_page
        ),
        **pagination,
    )


@admin_dev_bp.route("/user/<user_id>/apps", methods=["GET"])
@login_required
@admin_required
@global_permission_required("EDIT_USER")
def user_apps(user_id):
    if not ObjectId.is_valid(user_id):
        abort(404)
    owner_id = ObjectId(user_id)
    page, per_page = parse_admin_pagination(request.args)
    total_count = mongo.developer_apps.count_documents({"owner_id": owner_id})
    pagination = build_admin_pagination(
        "admin_dev.user_apps",
        total_count=total_count,
        page=page,
        per_page=per_page,
        query_args={"user_id": user_id},
    )
    apps = list(
        mongo.developer_apps.find({"owner_id": owner_id})
        .sort([("created_at", -1), ("_id", -1)])
        .skip(pagination["slice_start"])
        .limit(per_page)
    )
    for app in apps:
        app["_id"] = str(app["_id"])
        app["owner_id"] = str(app.get("owner_id"))
        app["allowed_scopes"] = app.get("allowed_scopes", ["read"])
        if app.get("created_at"):
            app["created_at"] = app["created_at"].isoformat()
    user_doc = mongo.users.find_one({"_id": owner_id}) or {}
    return render_template(
        f"{_ADMIN_TEMPLATE_FOLDER}developer/user_apps.html",
        apps=apps,
        user=user_doc,
        total_count=total_count,
        **pagination,
    )
