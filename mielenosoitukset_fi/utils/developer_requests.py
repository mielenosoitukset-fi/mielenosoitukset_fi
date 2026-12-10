"""API access and scope requests are decided inside a case.

A user asks for API token access (``api_token_requests``) or for more scopes on
a developer app (``developer_scope_requests``). The request opens one case of
type ``developer_access_request``; the decision, its reason and the effects
(token access on or off, scopes added, the approval mail) are made only there
and are written to the case history.
"""
from __future__ import annotations

import smtplib
from email.mime.text import MIMEText

from bson import ObjectId

from mielenosoitukset_fi.utils.time_utils import utcnow

CASE_TYPE = "developer_access_request"
KINDS = ("access", "scope")
COLLECTIONS = {"access": "api_token_requests", "scope": "developer_scope_requests"}
DECISIONS = ("approve", "deny")


def _requests(db, kind):
    return db[COLLECTIONS[kind]]


def ensure_case(db, kind, request_doc):
    """Return the case id of ``request_doc``, opening the case if it has none."""
    existing = request_doc.get("case_id")
    if existing:
        return existing
    from mielenosoitukset_fi.utils.classes import Case

    case = Case.create_new(
        case_type=CASE_TYPE,
        submitter_id=request_doc.get("user_id"),
        meta={"kind": kind, "request_id": str(request_doc["_id"])},
    )
    _requests(db, kind).update_one(
        {"_id": request_doc["_id"], "case_id": {"$exists": False}},
        {"$set": {"case_id": case._id}},
    )
    return case._id


def _send_access_approved_mail(address):
    from config import Config

    msg = MIMEText("API-avainten käyttöoikeus on hyväksytty. Voit nyt käyttää kehittäjäpaneelia.", "plain", "utf-8")
    msg["Subject"] = "API-avaimet hyväksytty"
    msg["From"] = Config.MAIL_DEFAULT_SENDER
    msg["To"] = address
    with smtplib.SMTP(Config.MAIL_SERVER, Config.MAIL_PORT) as server:
        if Config.MAIL_USE_TLS:
            server.starttls()
        if Config.MAIL_USERNAME and Config.MAIL_PASSWORD:
            server.login(Config.MAIL_USERNAME, Config.MAIL_PASSWORD)
        server.sendmail(Config.MAIL_DEFAULT_SENDER, [address], msg.as_string())


def decide(db, case_id, decision, reason, actor_name, actor_id):
    """Apply a decision. Returns (ok, error_key); error_key is a short code."""
    if decision not in DECISIONS:
        return False, "unknown_decision"
    reason = (reason or "").strip()
    if decision == "deny" and not reason:
        return False, "reason_required"
    case = db.cases.find_one({"_id": case_id, "type": CASE_TYPE})
    if not case:
        return False, "not_found"
    meta = case.get("meta") or {}
    kind = meta.get("kind")
    if kind not in KINDS or meta.get("closed"):
        return False, "already_decided"
    req = _requests(db, kind).find_one({"_id": ObjectId(meta.get("request_id"))})
    if not req:
        return False, "not_found"
    if (req.get("status") or "pending") != "pending":
        return False, "already_decided"

    now = utcnow()
    effects = []
    if kind == "access":
        user_id = req.get("user_id")
        if decision == "approve" and user_id:
            db.users.update_one({"_id": user_id}, {"$set": {"api_tokens_enabled": True}, "$unset": {"api_token_request": ""}})
            effects.append("API-avainten käyttö otettu käyttöön")
            user_doc = db.users.find_one({"_id": user_id}) or {}
            if user_doc.get("email"):
                try:
                    _send_access_approved_mail(user_doc["email"])
                    effects.append("hyväksymisviesti lähetetty käyttäjälle")
                except Exception:
                    effects.append("hyväksymisviestin lähetys epäonnistui")
        elif user_id:
            db.users.update_one({"_id": user_id}, {"$unset": {"api_token_request": ""}, "$set": {"api_tokens_enabled": False}})
            effects.append("API-avainten käyttö pidetty pois käytöstä")
    else:
        from mielenosoitukset_fi.utils.tokens import PRIVILEGED_SCOPES

        scopes = [s for s in (req.get("scopes") or []) if s not in PRIVILEGED_SCOPES]
        if decision == "approve" and req.get("app_id") and scopes:
            db.developer_apps.update_one({"_id": req["app_id"]}, {"$addToSet": {"allowed_scopes": {"$each": scopes}}})
            effects.append("scopet lisätty sovellukselle: " + ", ".join(scopes))

    status = "approved" if decision == "approve" else "denied"
    _requests(db, kind).update_one(
        {"_id": req["_id"]},
        {"$set": {"status": status, "reviewed_at": now, "reviewed_by": actor_id, "decision_reason": reason}},
    )
    label = "Hyväksytty" if decision == "approve" else "Hylätty"
    db.cases.update_one(
        {"_id": case["_id"]},
        {
            "$set": {"meta.closed": True, "meta.closed_reason": label, "meta.closed_at": now, "updated_at": now},
            "$push": {
                "case_history": {
                    "timestamp": now,
                    "action": f"Pyyntö: {label}",
                    "user": actor_name,
                    "mech_action": "developer_request_decision",
                    "metadata": {"decision": decision, "reason": reason, "effects": effects},
                    "meta_schema": {"decision": "string", "reason": "string", "effects": "list"},
                },
                "action_logs": {
                    "user": actor_name,
                    "action_type": "developer_request_decision",
                    "reason": reason or label,
                    "timestamp": now,
                },
            },
        },
    )
    return True, None
