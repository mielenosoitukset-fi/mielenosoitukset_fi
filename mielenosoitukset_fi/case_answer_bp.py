"""Public JSON API of the submitter's answer page (issue #976): ``/vastaa/<token>`` in React.

Both calls are POST with a JSON body, so link scanners and prefetchers that only GET
never touch the link. The token travels in the body, never in a query string. Only
same-origin browser calls are accepted. Replies are rate limited; every answer is
stored once even when the browser retries (``request_id``).
"""
from flask import Blueprint, current_app, jsonify, request

from mielenosoitukset_fi.admin.utils import mongo
from mielenosoitukset_fi.utils import case_notifications, case_questions
from mielenosoitukset_fi.utils.logger import logger

bp = Blueprint("case_answer", __name__, url_prefix="/api/case-answer")

ERRORS = {
    "invalid": "Linkkiä ei tunnistettu.",
    "revoked": "Linkki on peruttu. Pyydä tarvittaessa uusi linkki ylläpidolta.",
    "expired": "Linkki on vanhentunut. Pyydä tarvittaessa uusi linkki ylläpidolta.",
    "empty": "Kirjoita vastaus ennen lähettämistä.",
    "too_long": "Vastaus on liian pitkä.",
    "closed": "Tähän ilmoitukseen ei voi enää vastata.",
    "busy": "Toinen lähetys on juuri käynnissä. Yritä hetken kuluttua uudelleen.",
    "replaced": "Tämä linkki on korvattu uudemmalla. Käytä uusinta sähköpostia tai pyydä uusi linkki.",
    "wait": "Uusi linkki on juuri lähetetty. Odota hetki ja tarkista sähköpostisi.",
    "no_recipient": "Tapaukseen ei ole tallennettu sähköpostiosoitetta. Ota yhteyttä ylläpitoon.",
    "queue_failed": "Sähköpostin lähetys epäonnistui. Yritä hetken päästä uudelleen.",
    "limit": "Vastausten enimmäismäärä on täynnä. Ota tarvittaessa yhteyttä ylläpitoon.",
}


def _json(payload, status=200):
    response = jsonify(payload)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _error(code, status):
    return _json({"ok": False, "error": code, "message": ERRORS.get(code, "")}, status)


@bp.before_request
def _guard():
    if not case_questions.is_enabled():
        return _error("invalid", 404)
    if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
        return _error("invalid", 403)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _error("invalid", 400)
    return None


def _iso(value):
    return value.isoformat() if value else None


@bp.route("/status", methods=["POST"])
def status():
    try:
        link, case = case_questions.resolve(mongo, request.get_json(silent=True).get("token"), touch=True)
    except case_questions.QuestionError as error:
        return _error(error.code, error.status)
    view = case_questions.public_view(mongo, link, case)
    view["messages"] = [{**m, "created_at": _iso(m["created_at"])} for m in view["messages"]]
    view["expires_at"] = _iso(view["expires_at"])
    return _json({"ok": True, **view})


@bp.route("/reply", methods=["POST"])
def reply():
    body = request.get_json(silent=True)
    try:
        result = case_questions.answer(mongo, body.get("token"), body.get("body"), body.get("request_id"))
    except case_questions.QuestionError as error:
        return _error(error.code, error.status)
    if result["stored"]:
        try:
            sender = case_notifications._email_sender() if (result["mail"] and case_notifications.emails_enabled()) else None
            case_notifications.notify_answer(mongo, result["case"], email_sender=sender)
        except Exception:
            # The answer is stored; handlers still see it in the case.
            logger.exception("Could not notify handlers about an answer on case %s", result["case"].get("_id"))
    return _json({"ok": True, "stored": result["stored"]})


@bp.route("/new-link", methods=["POST"])
def new_link():
    body = request.get_json(silent=True)
    try:
        sender = case_notifications._email_sender() if case_notifications.emails_enabled() else None
        if sender is None:
            raise case_questions.QuestionError("queue_failed", 503)
        case_questions.resend_link(mongo, body.get("token"), sender)
    except case_questions.QuestionError as error:
        return _error(error.code, error.status)
    return _json({"ok": True})


def init_limits(app):
    """Apply the reply and status limits when Flask-Limiter is enabled for this app."""
    limiter = next(iter(app.extensions.get("limiter") or ()), None)
    if limiter is None:
        return
    for endpoint, rate in (("case_answer.reply", "10 per minute;60 per hour"), ("case_answer.status", "30 per minute"), ("case_answer.new_link", "5 per hour")):
        view = app.view_functions.get(endpoint)
        if view is not None:
            app.view_functions[endpoint] = limiter.limit(rate, override_defaults=False)(view)
