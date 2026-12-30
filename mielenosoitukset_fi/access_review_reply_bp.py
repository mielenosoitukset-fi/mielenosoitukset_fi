"""Holder's answer page for the admin account review: ``/ylla-vastaus/<token>``.

The mail asking "do you still need your rights?" carries a signed link (utils/access_review.reply_token).
The link needs no sign-in: it works for one account and one review round and only records an answer, so
a forwarded link can say "I give up my rights" but can never grant anything. Opening the page changes
nothing (prefetch safe); only the form's POST records the answer, in the same fields Hallinto reads.
"""

import re
import secrets
from datetime import timedelta

from flask import Blueprint, Response, current_app, g, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required
from itsdangerous import BadSignature, URLSafeTimedSerializer

from mielenosoitukset_fi.utils import access_review
from mielenosoitukset_fi.admin.utils import mongo

bp = Blueprint("access_review_reply", __name__)

# What the holder can pick (no_answer and unreachable are for the reviewer to record).
ROLE_LABELS = {**access_review.SITE_ROLES, "admin": "Ylläpitäjä"}
CHOICES = ("needs", "keep_idle", "partial", "give_up", "inactive")


def _private(response):
    """The token is in the URL: keep it out of caches, indexes and referrers."""
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _page(template, status=200, **context):
    return _private(Response(render_template(f"access_review/{template}", **context), status))


def _holder():
    """Only a real browser session can answer for the account it signed in to."""
    if (not current_user.is_authenticated or getattr(g, "case_link", None)
            or session.get("_user_id") != current_user.get_id()
            or not getattr(current_user, "access_lapsed", False)):
        return None
    return mongo.users.find_one({"_id": current_user._id})


def login_destination(target):
    """A React landing page might never visit a Flask HTML route."""
    doc = _holder()
    if doc and access_review.needs_reply(doc, db=mongo):
        return url_for("access_review_reply.holder_reply")
    return target


def require_holder_reply():
    """Cover existing sessions without intercepting recovery or service calls."""
    if (not request.endpoint or request.method == "OPTIONS"
            or request.blueprint == bp.name or request.endpoint == "static"
            or request.path.startswith(("/users/auth/", "/auth/", "/static/", "/internal/",
                                        "/hallinto-oidc/", "/health", "/.well-known/"))):
        return None
    admin = request.path.startswith(("/admin/", "/api/admin/", "/board/")) or request.path in {
        "/admin", "/api/admin", "/board"
    }
    if not admin and (request.path.startswith("/api/") or request.method not in ("GET", "HEAD")
                      or request.headers.get("Sec-Fetch-Dest", "document") not in ("document", "iframe")
                      or (request.accept_mimetypes and not request.accept_mimetypes.accept_html)):
        return None
    doc = _holder()
    if not doc or not access_review.needs_reply(doc, db=mongo):
        return None
    target = url_for("access_review_reply.holder_reply")
    if admin and (request.path.startswith("/api/") or "/api/" in request.path or request.is_json
                  or request.accept_mimetypes.best == "application/json"):
        response = jsonify(status="error", code="access_review_reply_required", redirect=target,
                           message="Vastaa ensin ylläpito-oikeuksia koskevaan kysymykseen.")
        response.status_code = 428
        return _private(response)
    return _private(redirect(target, 303))


@bp.route("/ylla-vastaus", methods=["GET", "POST"])
@login_required
def holder_reply():
    doc = _holder()
    if not doc or not access_review.lapsed_doc(doc) or not access_review.holds(mongo, doc):
        if request.method == "POST":
            return _page("invalid.html", 409)
        return _private(redirect(url_for("index"), 303))
    return _answer(doc)


@bp.route("/ylla-vastaus/<token>", methods=["GET", "POST"])
def reply_page(token):
    doc = access_review.reply_doc(mongo, token)
    if not doc:
        return _page("invalid.html", 404)
    return _answer(doc, token)


def _answer(doc, token=None):
    review = doc[access_review.FIELD]
    deadline = access_review._deadline(review)
    current = access_review.contact_view(review)
    replied = review["contact"].get("reply_at") if current else None
    roles = access_review.removable_roles(mongo, doc)
    role_labels = {r: ROLE_LABELS.get(r, r) for r in roles}
    options = [(k, access_review.SITUATIONS[k][1].split(" (")[0].capitalize()) for k in CHOICES if k != "partial" or len(roles) > 1]

    # Bind the rendered version to its account, round and previous answer. The
    # login route needs browser CSRF protection even on the first answer.
    signer = URLSafeTimedSerializer(current_app.secret_key, salt="access-review-form-v1")
    nonce = None if token else session.setdefault("holder_reply_nonce", secrets.token_urlsafe(32))
    version = [str(doc["_id"]), deadline.isoformat(), replied.isoformat() if replied else None, nonce]
    last_day = access_review._local_day(deadline - timedelta(seconds=1))
    labels = ["Pääkäyttäjän oikeudet" if label == "Pääkäyttäjälippu" else label
              for label in access_review.holds(mongo, doc)]
    context = dict(answered=access_review.answered(review), enforced=access_review.enforced(), last_day=f"{last_day.day}.{last_day.month}.{last_day.year}",
                   options=options, role_labels=role_labels, holds=labels,
                   current=current, error=None, token=token, csrf_token=signer.dumps(version),
                   overdue=access_review.lapsed_doc(doc))
    if request.method == "GET":
        return _page("reply.html", **context)
    proof = request.form.get("csrf_token", "")
    # Older email forms have only the signed URL. They may submit a first
    # answer, but cannot overwrite an existing one without the version proof.
    if not token or proof or replied:
        try:
            if signer.loads(proof, max_age=3600) != version:
                raise BadSignature("stale answer")
        except BadSignature:
            context["error"] = "Lomake vanheni tai vastaus muuttui. Tarkista tiedot ja vastaa uudelleen."
            return _page("reply.html", 409, **context)

    situation = (request.form.get("situation") or "").strip()
    picked = [r for r in request.form.getlist("roles") if r in roles] if situation == "partial" else []
    until = (request.form.get("until") or "").strip() if situation == "inactive" else ""
    note = (request.form.get("note") or "").strip()
    try:
        if situation not in dict(options) or (situation == "inactive" and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", until)):
            raise access_review.ContactError("invalid_request", 400)
        access_review.contact_reply(
            mongo, str(doc["_id"]), None, (doc.get("username") or "") if token else "holder", note,
            situation=situation, roles=picked, until=until, via="link" if token else "login",
            expected_round=deadline, expected_reply_at=replied)
    except access_review.ContactError as exc:
        if exc.status != 400:
            context["error"] = "Tarkistuksen tiedot muuttuivat. Lataa sivu uudelleen ennen vastaamista."
            return _page("reply.html", 409, **context)
        context["current"] = dict(situation=situation, roles=picked, until=until)
        context["error"] = ("Lyhennä lisätiedot enintään 500 merkkiin." if len(note) > 500 else
                            "Valitse vähintään yksi oikeus, jota tarvitset." if situation == "partial" else
                            "Valitse poissaolon päättymispäivä seuraavien kahden vuoden ajalta."
                            if situation == "inactive" else "Valitse yksi vaihtoehto.")
        return _page("reply.html", 400, **context)
    return _page("done.html", situation=dict(options)[situation], roles=[role_labels[r] for r in picked],
                 until=until, until_text=until and f"{int(until[8:])}.{int(until[5:7])}.{until[:4]}",
                 token=token, partial=situation == "partial", overdue=context["overdue"],
                 keep=access_review.SITUATIONS[situation][0] == "keep")
