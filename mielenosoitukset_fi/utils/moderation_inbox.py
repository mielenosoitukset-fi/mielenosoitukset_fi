"""Read-only, permission-scoped dashboard. Counts and rows share one snapshot."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from pymongo.errors import PyMongoError

from mielenosoitukset_fi.utils.case_access import case_scope_query, ORG_DEMO_CASE_TYPES
from mielenosoitukset_fi.utils.case_escalation import current_level, LEVEL_NAMES
from mielenosoitukset_fi.utils.city_assignment import city_review_hours
from mielenosoitukset_fi.utils.city_review_dashboard import review_deadline_expression

PAGE_SIZE = 10
HELSINKI = ZoneInfo("Europe/Helsinki")


def _local(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC).astimezone(HELSINKI).strftime("%-d.%-m.%Y %H.%M %Z")


def _pipeline(scope, now, state, page):
    # The focused views overlap. A late submission can also have a reply.
    filters = {
        "work": {"closed": False, "awaiting": False},
        "overdue": {"overdue": True},
        "answered": {"answered": True},
        "awaiting": {"awaiting": True},
        "escalated": {"escalated": True},
        "closed": {"closed": True},
    }
    if state not in filters:
        state = "work"
    ordering = {"activity": -1, "_id": -1}
    if state in ("work", "overdue"):
        ordering = {"overdue": -1, "urgent": -1, "answered": -1, "has_deadline": -1,
                    "deadline": 1, **ordering}
    facets = {key: [{"$match": query}, {"$count": "n"}] for key, query in filters.items()}
    facets["rows"] = [
        {"$match": filters[state]}, {"$sort": ordering},
        {"$skip": (page - 1) * PAGE_SIZE}, {"$limit": PAGE_SIZE},
    ]
    open_case = {"$ne": ["$meta.closed", True]}
    since = now - timedelta(days=7)
    pipeline = [
        {"$match": {"$and": [scope, {"$or": [
            {"meta.closed": {"$ne": True}},
            {"meta.closed_at": {"$gte": since}},
            # Older handlers saved only updated_at on closure.
            {"meta.closed_at": None, "updated_at": {"$gte": since}},
        ]}]}},
        # Keep message bodies, notes and contact information out of the dashboard.
        {"$project": {
            "type": 1, "running_num": 1, "created_at": 1, "updated_at": 1,
            "meta.closed": 1, "meta.closed_at": 1, "meta.info_state": 1,
            "meta.info_answered_at": 1, "meta.superior_needed": 1, "meta.escalation_level": 1,
            "meta.urgent": 1, "meta.urgency": 1,
            "last_mail": {"$cond": [{"$isArray": "$suggestion.messages"},
                                    {"$last": "$suggestion.messages"}, None]},
            "subject": {"$cond": [{"$eq": ["$type", "support_ticket"]},
                                  {"$ifNull": ["$suggestion.subject", "$meta.ticket.subject"]}, None]},
            "demo": {"$cond": [{"$in": ["$type", list(ORG_DEMO_CASE_TYPES)]},
                               {"$convert": {"input": "$demo_id", "to": "objectId",
                                             "onError": None, "onNull": None}}, None]},
        }},
        # Support follow-ups have no direction field. Only a later outgoing
        # message supersedes one. The initial request lives outside messages.
        {"$set": {"support_reply": {"$and": [
            {"$eq": ["$type", "support_ticket"]},
            {"$eq": [{"$type": "$last_mail.timestamp"}, "date"]},
            {"$ne": ["$last_mail.direction", "out"]},
        ]}}},
        {"$set": {"last_mail": "$last_mail.timestamp"}},
        {"$lookup": {
            "from": "demonstrations", "localField": "demo", "foreignField": "_id",
            "pipeline": [{"$project": {
                "title": 1, "city": 1, "approved": 1, "accepted": 1, "rejected": 1, "cancelled": 1,
                "city_assignment.escalated": 1,
                "deadline": review_deadline_expression(city_review_hours()),
            }}], "as": "linked",
        }},
        {"$set": {"demo": {"$first": "$linked"}}},
        {"$project": {
            "type": 1, "running_num": 1, "level": "$meta.escalation_level", "city": "$demo.city",
            "title": {"$ifNull": ["$demo.title", "$subject"]},
            "closed": {"$eq": ["$meta.closed", True]},
            "awaiting": {"$and": [open_case, {"$eq": ["$meta.info_state", "awaiting"]}]},
            "answered": {"$and": [open_case, {"$or": [
                "$support_reply", {"$eq": ["$meta.info_state", "answered"]},
            ]}]},
            "urgent": {"$and": [open_case, {"$or": [{"$eq": ["$meta.urgent", True]},
                                                     {"$eq": ["$meta.urgency", "high"]}]}]},
            "escalated": {"$and": [open_case, {"$eq": ["$meta.superior_needed", True]}]},
            "city_owned": {"$and": [
                open_case, {"$eq": ["$type", "new_demo"]},
                {"$eq": [{"$type": "$demo.city_assignment"}, "object"]},
                {"$ne": ["$demo.city_assignment.escalated", True]},
                *[{"$ne": ["$demo." + flag, True]} for flag in ("approved", "accepted", "rejected", "cancelled")],
            ]},
            "due": "$demo.deadline",
            "activity": {"$switch": {"branches": [
                {"case": {"$eq": ["$meta.closed", True]}, "then": {"$ifNull": ["$meta.closed_at", "$updated_at"]}},
                {"case": "$support_reply", "then": "$last_mail"},
                {"case": {"$eq": ["$meta.info_state", "answered"]},
                 "then": {"$ifNull": ["$meta.info_answered_at", "$updated_at"]}},
            ], "default": {"$ifNull": ["$updated_at", "$created_at"]}}},
        }},
        {"$set": {"deadline": {"$cond": ["$city_owned", "$due", None]}}},
        {"$set": {"has_deadline": {"$ne": ["$deadline", None]},
                  "overdue": {"$and": [{"$ne": ["$deadline", None]}, {"$lte": ["$deadline", now]}]}}},
        {"$facet": facets},
    ]
    return state, pipeline


def moderation_inbox(db, user, args, now, logger):
    from mielenosoitukset_fi.admin.admin_case_bp import _case_type_label

    try:
        # Only handlers may read the conversation. A list-only grant or an
        # organisation membership must not reveal replies, even in counts.
        scopes = []
        for permission in ("EDIT_CASE", "LIST_CASES", "VIEW_CASE"):
            scope = case_scope_query(user, permission)
            if scope is None:
                return None
            if scope and scope not in scopes:
                scopes.append(scope)
        page = min(1000000, max(1, args.get("inbox_page", 1, type=int)))
        state, pipeline = _pipeline({"$and": scopes} if scopes else {}, now, args.get("inbox"), page)
        result = next(db.cases.aggregate(pipeline, maxTimeMS=5000))
    except PyMongoError:
        logger.exception("Could not load moderation inbox")
        return {"error": True}

    rows = result.pop("rows")
    for row in rows:
        if row["escalated"]:
            level = current_level({"escalation_level": row.get("level"), "superior_needed": True})
            row["team"] = LEVEL_NAMES[level]
        row["label"] = _case_type_label(row.get("type"))
        row["deadline"] = _local(row.get("deadline"))
        row["activity"] = _local(row.get("activity"))
    counts = {key: value[0]["n"] if value else 0 for key, value in result.items()}
    return {"state": state, "rows": rows, "counts": counts, "page": page,
            "pages": max(1, (counts[state] + PAGE_SIZE - 1) // PAGE_SIZE)}
