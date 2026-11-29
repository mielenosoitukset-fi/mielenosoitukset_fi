"""The 7-day objection notice for an organization suggestion (Hallinto O3).

When someone suggests an organization that has not applied itself, Hallinto
tells the organization's address before anyone decides, and waits seven days
for an answer. The mail names no applicant and no person who handles the
request; replies go to Hallinto's own address, and a handler records an
objection in Hallinto.

Sending is off until ``ORG_NOTICE_ENABLED`` is true. One request gets one
notice: a repeat sends nothing. The address is never copied into the record
(only its hash) and never logged.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.time_utils import utcnow

WINDOW_DAYS = 7
SITE_PER_DAY = 20
SUBJECT = "Ilmoitus: organisaatiotanne on ehdotettu Mielenosoitukset.fi-palveluun"


def eligible(row: dict) -> bool:
    """A suggestion (not the organization's own request) with an address to tell."""
    org = row.get("organization") or {}
    return (row.get("kind") != "access_recovery" and not row.get("represents")
            and bool(org.get("email")) and row.get("status") in ("received", "verifying", "in_review", "needs_info"))


def view(row: dict, enabled: bool) -> dict:
    """What Hallinto sees: whether a notice is needed and its dates, never the address."""
    notice = row.get("notice") or {}
    sent = notice.get("sent_at")
    return {
        "required": bool(enabled and eligible(row)) or bool(sent),
        "sent_on": sent.date().isoformat() if sent else None,
        "ends_on": (sent.date() + timedelta(days=WINDOW_DAYS)).isoformat() if sent else None,
        "objected_on": notice["objected_at"].date().isoformat() if notice.get("objected_at") else None,
    }


def _address_hash(address: str) -> str:
    from mielenosoitukset_fi.admin.org_outreach import address_hash

    return address_hash(address)


def _under_site_cap(db) -> bool:
    from datetime import timedelta as td

    from mielenosoitukset_fi.admin.org_outreach import _under_rate

    return _under_rate(db, "notice", utcnow().strftime("%Y-%m-%d"), SITE_PER_DAY, td(days=2))


def send(db, request_id, actor_id: str, mailer) -> tuple[Optional[dict], Optional[tuple[str, int]]]:
    """Send the notice once. Returns (row, None) or (None, (error, status)).

    ``mailer`` has ``queue_email`` like the site's EmailSender. A repeat call finds
    the notice already recorded and sends nothing.
    """
    from mielenosoitukset_fi.admin.org_outreach import check_address

    row = db.organization_requests.find_one({"_id": request_id}, {"status_token_hash": 0, "logo.data": 0})
    if not row or not eligible(row) and not (row or {}).get("notice"):
        return None, ("not_found" if not row else "not_eligible", 404 if not row else 409)
    if (row.get("notice") or {}).get("sent_at"):
        return row, None
    address = row["organization"]["email"]
    if check_address(db, address) is not None:
        return None, ("address_not_usable", 409)
    if not _under_site_cap(db):
        return None, ("limit", 429)
    now = utcnow()
    reserved = db.organization_requests.find_one_and_update(
        {"_id": request_id, "notice.sent_at": {"$exists": False}},
        {"$set": {"notice": {"sent_at": now, "sent_by": actor_id, "address_hash": _address_hash(address)},
                  "updated_at": now},
         "$push": {"history": {"status": row.get("status"), "at": now, "by": actor_id, "notice": "sent"}}},
        projection={"status_token_hash": 0, "logo.data": 0}, return_document=True,
    )
    if reserved is None:  # A concurrent call won; it sent the mail.
        return db.organization_requests.find_one({"_id": request_id}, {"status_token_hash": 0, "logo.data": 0}), None
    ends = now.date() + timedelta(days=WINDOW_DAYS)
    try:
        _queue(mailer, row["organization"].get("name") or "", address, ends)
    except Exception:
        logger.exception("Organization notice mail failed")
        db.organization_requests.update_one({"_id": request_id}, {"$unset": {"notice": ""}})
        return None, ("mail_failed", 503)
    return reserved, None


def _queue(mailer: Any, organization_name: str, address: str, ends: date) -> None:
    from mielenosoitukset_fi.utils.access_review import reply_to

    end_text = f"{ends.day}.{ends.month}.{ends.year}"
    mailer.queue_email(
        template_name="org_objection_notice.html",
        subject=SUBJECT,
        recipients=[address],
        context={"organization_name": organization_name, "ends_on": end_text, "reply_to": reply_to()},
        plain_body=(f"Hei,\n\nMielenosoitukset.fi on saanut ehdotuksen, että organisaatiolle {organization_name} "
                    f"luodaan tili palveluun. Ehdotus on vielä käsittelemättä.\n\n"
                    f"Jos et tunne asiaa tai vastustat tiliä, vastaa tähän viestiin viimeistään {end_text}. "
                    f"Käsittelemme ehdotuksen vasta, kun seitsemän päivää on kulunut, ja vastauksesi pysäyttää sen.\n\n"
                    f"Tilia ei luoda ilman organisaation omaa vahvistusta.\n\nMielenosoitukset.fi:n hallinto\n"),
        extra_headers={"Reply-To": reply_to()},
    )


def record_objection(db, request_id, actor_id: str, received: bool) -> tuple[Optional[dict], Optional[tuple[str, int]]]:
    """Record (or clear) that the organization objected. Needs a sent notice."""
    now = utcnow()
    projection = {"status_token_hash": 0, "logo.data": 0}
    flt = {"_id": request_id, "notice.sent_at": {"$exists": True},
           "status": {"$in": ["received", "verifying", "in_review", "needs_info"]}}
    update = ({"$set": {"notice.objected_at": now, "notice.objected_by": actor_id, "updated_at": now}}
              if received else {"$unset": {"notice.objected_at": "", "notice.objected_by": ""}, "$set": {"updated_at": now}})
    if received:
        flt["notice.objected_at"] = {"$exists": False}
    row = db.organization_requests.find_one_and_update(flt, update, projection=projection, return_document=True)
    if row is None:
        row = db.organization_requests.find_one({"_id": request_id}, projection)
        if row and (row.get("notice") or {}).get("sent_at") and bool((row["notice"]).get("objected_at")) == received:
            return row, None  # Already as asked.
        return None, ("not_found" if not row else "no_notice", 404 if not row else 409)
    return row, None
