"""Isolated, first-party OIDC issuer for Hallinto and optional coordination sign-in."""

import hashlib
import json
import logging
import re
from typing import Optional
import secrets
from mielenosoitukset_fi.utils.cities import CITY_KEY_TO_NAME
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from html import escape
from time import time
from urllib.parse import unquote_plus, urlsplit

from authlib.integrations.flask_oauth2 import AuthorizationServer
from authlib.oauth2.rfc6749 import AuthorizationCodeMixin, ClientMixin
from authlib.oauth2.rfc6749.errors import InvalidGrantError, InvalidRequestError, OAuth2Error
from authlib.oauth2.rfc6749.grants import AuthorizationCodeGrant
from authlib.oauth2.rfc7636 import CodeChallenge
from authlib.oidc.core import UserInfo
from authlib.oidc.core.grants import OpenIDCode
from bson import ObjectId
from flask import Blueprint, current_app, jsonify, make_response, redirect, request, session, url_for
from flask_login import current_user, user_logged_in
from joserfc.jwk import RSAKey
from pymongo.errors import DuplicateKeyError, PyMongoError

from mielenosoitukset_fi.users.hallinto_sessions import AccountVersion, issue_marker, revoke_marker
from mielenosoitukset_fi.users.models import User
from mielenosoitukset_fi.utils import org_notice
from mielenosoitukset_fi.utils.auth import generate_reset_token
from mielenosoitukset_fi.utils.validators import (
    is_reserved_identity_name,
    normalize_email,
    normalize_username,
    valid_email,
    validate_username,
)
from mielenosoitukset_fi.utils.time_utils import utcnow
from mielenosoitukset_fi.utils.webauthn_utils import PASSKEY_COLLECTION
from mielenosoitukset_fi.emailer.environment import email_subject

ISSUER_PATH = "/hallinto-oidc"
SESSION_MARKER = "hallinto_owner_login"
_CODE_LIFETIME = timedelta(minutes=2)
_ID_TOKEN_SECONDS = 120
_REFERENCE = re.compile(r"[0-9a-f]{64}\Z")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _account_version(db, subject: str, authenticated_user: User | None = None) -> AccountVersion | None:
    if not isinstance(subject, str) or not ObjectId.is_valid(subject) or str(ObjectId(subject)) != subject:
        return None
    account_id = ObjectId(subject)
    doc = db.users.find_one({"_id": account_id})
    if not doc:
        return None
    user = User.from_db(doc)
    if authenticated_user is not None and (
        user.auth_epoch != authenticated_user.auth_epoch
        or user.password_hash != authenticated_user.password_hash
        or user.mfa_enabled != authenticated_user.mfa_enabled
    ):
        return None
    # A future relying party for god accounts requires its own assurance model.
    if (not user.is_active or not user.confirmed or user.held_role == "god"
            or user.forced_pwd_reset or user.forced_identity_change):
        return None
    # IDs, not factor secrets or mutable last-use counters, bind this browser
    # login to the factors that were present when Flask authenticated it.
    mfa_ids = sorted(str(row["_id"]) for row in db.mfas.find({"user_id": {"$in": [account_id, subject]}}, {"_id": 1}))
    passkey_ids = sorted(str(row["_id"]) for row in db[PASSKEY_COLLECTION].find({"user_id": {"$in": [account_id, subject]}}, {"_id": 1}))
    version = _digest(json.dumps([user.password_hash, user.mfa_enabled, mfa_ids, passkey_ids]))
    return AccountVersion(account_id, user.auth_epoch, version)


def _live_marker(db, markers, reference: str, subject: str) -> dict | None:
    if not isinstance(reference, str) or not _REFERENCE.fullmatch(reference):
        return None
    account = _account_version(db, subject)
    if account is None:
        return None
    return markers.find_one(
        {
            "_id": reference, "user_id": account.user_id,
            "auth_epoch": account.auth_epoch, "credential_version": account.credential_version,
            "revoked_at": None, "expires_at": {"$gt": utcnow()},
        },
        {"issued_at": 1},
    )


# Hallinto links group memberships to accounts. Only admins signed in to
# Hallinto may search, and they see only a name, username and status.
_ACCOUNT_LOOKUP_ROLES = {"admin", "global_admin"}
_ACCOUNT_FIELDS = {"username": 1, "displayname": 1, "profile_picture": 1, "active": 1, "confirmed": 1, "banned": 1, "security_suspension": 1}
_ACCOUNT_ID = re.compile(r"[0-9a-f]{24}\Z")
_ACCOUNT_SEARCH_LIMIT = 10
# Organization request states Hallinto may see and set (docs/organization-requests.md).
# "unconfirmed" stays hidden until the applicant has opened the mailed link.
_ORG_REQUEST_STATUSES = ("received", "verifying", "in_review", "needs_info", "approved", "rejected", "withdrawn")
_ACCOUNT_LOOKUP_LIMIT = 100
_ORG_REQUEST_MAILS = {
    "approved": "Organisaatiotilihakemuksesi on hyväksytty",
    "rejected": "Organisaatiotilihakemuksesi on hylätty",
    "needs_info": "Organisaatiotilihakemuksesi tarvitsee lisätietoja",
}
_ORG_RECOVERY_MAILS = {
    "approved": "Pyyntösi organisaation tilin käytöstä on hyväksytty",
    "rejected": "Pyyntösi organisaation tilin käytöstä on hylätty",
    "needs_info": "Pyyntösi organisaation tilin käytöstä tarvitsee lisätietoja",
}


def _mail_org_request_status(db, row, status):
    """Tell the applicant about a decision on their organization request. Best
    effort: the status is already saved, so a failed mail is only logged."""
    try:
        applicant = row.get("applicant") or {}
        email = applicant.get("email")
        if not email and applicant.get("user_id"):
            account = db.users.find_one({"_id": applicant["user_id"]}, {"email": 1})
            email = (account or {}).get("email")
        if not email:
            return
        invite_sender().queue_email(
            template_name="org_request_status.html",
            subject=(_ORG_RECOVERY_MAILS if row.get("kind") == "access_recovery" else _ORG_REQUEST_MAILS)[status],
            recipients=[email],
            context={"applicant_name": applicant.get("name") or "", "status": status,
                     "recovery": row.get("kind") == "access_recovery",
                     "organization_name": (row.get("organization") or {}).get("name") or "",
                     "message": row.get("status_message") or ""},
        )
    except Exception:
        logging.getLogger(__name__).exception("Organization request status email failed")
_invite_sender = None


def invite_sender():
    """The emailer for account invites, created on first use."""
    global _invite_sender
    if _invite_sender is None:
        from mielenosoitukset_fi.emailer.EmailSender import EmailSender
        _invite_sender = EmailSender()
    return _invite_sender


def _account_view(doc: dict, roles: Optional[list] = None) -> dict:
    """What Hallinto may see of an account. ``roles`` are its removable roles,
    given only to the searches that feed the role removal form."""
    suspended = bool((doc.get("security_suspension") or {}).get("active"))
    view = {
        "sub": str(doc["_id"]),
        "username": doc.get("username", ""),
        "name": doc.get("displayname") or doc.get("username", ""),
        "active": bool(doc.get("active", True) and doc.get("confirmed", False)
                       and not doc.get("banned") and not suspended),
    }
    if roles:
        view["roles"] = roles
    # Only a plain https address; Hallinto shows it in its account menu.
    picture = doc.get("profile_picture")
    if isinstance(picture, str) and picture.startswith("https://") and len(picture) <= 500:
        view["picture"] = picture
    return view


@dataclass(frozen=True)
class _Client(ClientMixin):
    client_id: str
    client_secret: str
    redirect_uri: str

    def get_client_id(self):
        return self.client_id

    def get_default_redirect_uri(self):
        return None

    def get_allowed_scope(self, scope):
        return "openid" if scope == "openid" else None

    def check_redirect_uri(self, redirect_uri):
        return redirect_uri == self.redirect_uri

    def check_client_secret(self, client_secret):
        return compare_digest(client_secret.encode(), self.client_secret.encode())

    def check_endpoint_auth_method(self, method, endpoint):
        return endpoint == "token" and method == "client_secret_basic"

    def check_response_type(self, response_type):
        return response_type == "code"

    def check_grant_type(self, grant_type):
        return grant_type == "authorization_code"


@dataclass(frozen=True)
class _Code(AuthorizationCodeMixin):
    document: dict

    def get_redirect_uri(self):
        return self.document["redirect_uri"]

    def get_scope(self):
        return "openid"

    def get_nonce(self):
        return self.document["nonce"]

    def get_auth_time(self):
        return int(self.document["issued_at"].replace(tzinfo=UTC).timestamp())

    def get_acr(self):
        return None

    def get_amr(self):
        return None


class _S256(CodeChallenge):
    def validate_code_challenge(self, grant, redirect_uri):
        payload = grant.request.payload.data
        if not payload.get("code_challenge") or payload.get("code_challenge_method") != "S256":
            raise InvalidRequestError("S256 is required")
        super().validate_code_challenge(grant, redirect_uri)

    def get_authorization_code_challenge(self, authorization_code):
        return authorization_code.document["challenge"]

    def get_authorization_code_challenge_method(self, authorization_code):
        return "S256"


def _https_url(value: str):
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
        raise ValueError("Hallinto OIDC URLs need HTTPS without credentials, query or fragment")
    return parsed


def register_hallinto_issuer(app, db, settings: dict, *, state_db) -> None:
    issuer = settings["issuer"]
    origin = _https_url(issuer)
    if origin.path != ISSUER_PATH:
        raise ValueError("Hallinto issuer must be mounted at " + ISSUER_PATH)
    client = _Client(settings["client_id"], settings["client_secret"], settings["redirect_uri"])
    if _https_url(client.redirect_uri).path != "/auth/callback" or not client.client_id or len(client.client_secret) < 32:
        raise ValueError("Hallinto issuer client configuration is incomplete")
    clients = {client.client_id: client}
    if "coordination_client_secret" in settings:
        secret = settings["coordination_client_secret"]
        callback = "https://coordination.mielenosoitukset.fi/auth/callback"
        if (not isinstance(secret, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", secret)
                or client.client_id == "coordination" or client.redirect_uri == callback
                or client.check_client_secret(secret)):
            raise ValueError("Invalid coordination registration")
        clients["coordination"] = _Client("coordination", secret, callback)

    key = RSAKey.import_key(settings["private_key"], parameters={"kid": settings["key_id"]})
    if not key.is_private or key.raw_value.key_size < 2048 or not settings["key_id"]:
        raise ValueError("Hallinto issuer needs an identified RSA private key of at least 2048 bits")

    # Authlib's grant debug logger includes bearer tokens in messages.
    logging.getLogger("authlib.oauth2.rfc6749.grants.authorization_code").setLevel(logging.WARNING)
    auth = AuthorizationServer(
        app,
        query_client=lambda identifier: clients.get(identifier),
        save_token=lambda *_: None,
    )
    codes = state_db.hallinto_oidc_codes
    markers = state_db.hallinto_login_markers

    class Grant(AuthorizationCodeGrant):
        def save_authorization_code(self, code, oauth_request):
            payload = oauth_request.payload.data
            reference = _digest(session[SESSION_MARKER])
            marker = _live_marker(db, markers, reference, current_user.get_id())
            if not marker:
                raise InvalidGrantError("Owner login ended")
            try:
                # The nonce hash is Mongo's unique key. Concurrent authorization
                # requests cannot reuse a nonce even on different workers.
                codes.insert_one({
                    "_id": _digest(payload["nonce"]),
                    "code_digest": _digest(code),
                    "client_id": oauth_request.client.get_client_id(),
                    "redirect_uri": payload["redirect_uri"],
                    "nonce": payload["nonce"],
                    "challenge": payload["code_challenge"],
                    "subject": current_user.get_id(),
                    "sid": reference,
                    "issued_at": marker["issued_at"],
                    "expires_at": utcnow() + _CODE_LIFETIME,
                    "used_at": None,
                })
            except DuplicateKeyError as exc:
                raise InvalidRequestError("Nonce already used") from exc

        def query_authorization_code(self, code, oauth_client):
            doc = codes.find_one({"code_digest": _digest(code), "used_at": None, "expires_at": {"$gt": utcnow()}})
            # Codes issued before the rollout belong only to Hallinto.
            if not doc or doc.get("client_id", client.client_id) != oauth_client.get_client_id():
                return None
            return _Code(doc)

        def authenticate_user(self, authorization_code):
            # Authlib already validated the client, redirect and S256 verifier.
            doc = authorization_code.document
            now = utcnow()
            consumed = codes.update_one(
                {"_id": doc["_id"], "used_at": None, "expires_at": {"$gt": now}},
                {"$set": {"used_at": now}},
            )
            if consumed.matched_count != 1 or not _live_marker(db, markers, doc["sid"], doc["subject"]):
                return None
            return doc["subject"]

        def delete_authorization_code(self, authorization_code):
            # The atomic consume above preserves the nonce tombstone for expiry.
            pass

    class Identity(OpenIDCode):
        def exists_nonce(self, nonce, oauth_request):
            return codes.find_one({"_id": _digest(nonce)}, {"_id": 1}) is not None

        def get_client_claims(self, oauth_client):
            return {"iss": issuer, "aud": [oauth_client.get_client_id()], "exp": int(time()) + _ID_TOKEN_SECONDS}

        def get_encode_header(self, oauth_client):
            return {"alg": "RS256", "kid": settings["key_id"]}

        def resolve_client_private_key(self, oauth_client):
            return key

        def get_authorization_code_claims(self, authorization_code):
            return {
                **super().get_authorization_code_claims(authorization_code),
                "sid": authorization_code.document["sid"],
            }

        def generate_user_info(self, user, scope):
            return UserInfo(sub=user)

    auth.register_grant(Grant, extensions=[_S256(), Identity(require_nonce=True)])
    bp = Blueprint("hallinto_issuer", __name__, url_prefix=ISSUER_PATH)

    @user_logged_in.connect_via(app)
    def start_owner_login(sender, user, **kwargs):
        previous = session.get(SESSION_MARKER)
        try:
            if previous:
                # A fresh login can replace the account ID in Flask's cookie.
                # Find the prior binding before removing the browser marker.
                old = markers.find_one({"_id": _digest(previous)}, {"user_id": 1})
                if old:
                    revoke_marker(markers, previous, old["user_id"])
                session.pop(SESSION_MARKER, None)
                session.pop("hallinto_owner_revocation_pending", None)
            account = _account_version(db, user.get_id(), user)
            if account:
                session[SESSION_MARKER] = issue_marker(
                    markers, account, utcnow() + app.permanent_session_lifetime,
                )
        except PyMongoError:
            # Hallinto downtime must not block first-party login. Retain an
            # old binding only for a later revocation attempt, never issuance.
            if session.get(SESSION_MARKER):
                session["hallinto_owner_revocation_pending"] = True
            app.logger.warning("Hallinto owner login marker unavailable")

    def end_owner_login(subject):
        marker = session.get(SESSION_MARKER)
        if marker:
            try:
                if session.get("hallinto_owner_revocation_pending"):
                    old = markers.find_one({"_id": _digest(marker)}, {"user_id": 1})
                    if old:
                        revoke_marker(markers, marker, old["user_id"])
                else:
                    revoke_marker(markers, marker, ObjectId(subject))
            except PyMongoError:
                return False
            session.pop(SESSION_MARKER, None)
            session.pop("hallinto_owner_revocation_pending", None)
        return True

    app.extensions["hallinto_owner_logout"] = end_owner_login

    @bp.before_request
    def require_canonical_origin():
        original = request.environ.get("werkzeug.proxy_fix.orig", {})
        # Require TLS confirmation at the trusted WSGI server/proxy hop.
        # ProxyFix's request scheme alone follows a forwarded header.
        if (original.get("wsgi.url_scheme", request.scheme) != "https"
                or not request.is_secure or request.host != origin.netloc):
            return jsonify(error="invalid_request"), 400

    @bp.after_request
    def no_store(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @bp.errorhandler(PyMongoError)
    def owner_unavailable(_error):
        return jsonify(error="temporarily_unavailable"), 503

    @bp.get("/.well-known/openid-configuration")
    def discovery():
        return jsonify(
            issuer=issuer, authorization_endpoint=issuer + "/authorize",
            token_endpoint=issuer + "/token", jwks_uri=issuer + "/jwks",
            response_types_supported=["code"], grant_types_supported=["authorization_code"],
            subject_types_supported=["public"], id_token_signing_alg_values_supported=["RS256"],
            scopes_supported=["openid"], code_challenge_methods_supported=["S256"],
            token_endpoint_auth_methods_supported=["client_secret_basic"],
        )

    @bp.get("/jwks")
    def jwks():
        return jsonify(keys=[key.as_dict(private=False)])

    @bp.get("/authorize")
    def authorize():
        oauth_request = auth.create_oauth2_request(None)
        subject = current_user.get_id()
        try:
            if (request.args.get("scope") != "openid" or not request.args.get("state")
                    or not 1 <= len(request.args.get("nonce", "")) <= 128):
                raise InvalidRequestError("OpenID scope, state and nonce are required")
            grant = auth.get_consent_grant(oauth_request, end_user=subject)
        except OAuth2Error as error:
            return auth.handle_error_response(oauth_request, error)
        if not subject:
            return redirect(url_for("users.auth.login", next=request.full_path))
        marker = session.get(SESSION_MARKER)
        if session.get("hallinto_owner_revocation_pending") or not marker or not _live_marker(db, markers, _digest(marker), subject):
            if request.args.get("relogin"):
                return jsonify(error="access_denied", error_description="Sign out and sign in again"), 403
            return _relogin_page(subject)
        return auth.create_authorization_response(oauth_request, grant_user=subject, grant=grant)

    def _relogin_page(subject):
        """Sign the visitor out and back in by themselves, then return here.

        The sign-out form carries its own token, so only this signed-in
        browser can submit it; the sign-in returns to the authorization URL
        once. A second failure shows the plain error instead of looping.
        """
        from mielenosoitukset_fi.utils.logout_token import make_logout_token

        back = request.full_path.rstrip("?") + ("&" if "?" in request.full_path.rstrip("?") else "?") + "relogin=1"
        page = (
            "<!doctype html><html lang=\"fi\"><meta charset=\"utf-8\"><title>Kirjaudutaan uudelleen</title>"
            "<body><p>Kirjaudutaan uudelleen…</p>"
            f"<form id=\"f\" method=\"post\" action=\"{url_for('users.auth.logout')}\">"
            f"<input type=\"hidden\" name=\"logout_token\" value=\"{make_logout_token(subject)}\">"
            f"<input type=\"hidden\" name=\"next\" value=\"{escape(back)}\">"
            "<noscript><button type=\"submit\">Jatka</button></noscript></form>"
            "<script src=\"" + url_for("static", filename="js/hallinto-relogin.js") + "\"></script></body></html>"
        )
        response = make_response(page, 403)
        response.headers["Content-Type"] = "text/html; charset=utf-8"
        return response

    @bp.post("/token")
    def token():
        request.max_content_length = 4096
        return auth.create_token_response()

    def client_payload(limit=4096, *, session_check=False):
        """Authenticate the Hallinto client and read its JSON object body."""
        request.max_content_length = limit
        credentials = request.authorization
        # Additional OIDC clients can only check liveness, never use Hallinto APIs.
        expected = client
        if session_check and credentials:
            expected = clients.get(unquote_plus(credentials.username or ""))
        if (not credentials or credentials.type != "basic" or not expected
                or unquote_plus(credentials.username or "") != expected.client_id
                or not expected.check_client_secret(unquote_plus(credentials.password or ""))):
            return None, (jsonify(error="invalid_client"), 401, {"WWW-Authenticate": "Basic"})
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return None, (jsonify(error="invalid_request"), 400)
        return payload, None

    @bp.post("/session")
    def owner_session():
        payload, error = client_payload(session_check=True)
        if error:
            return error
        return jsonify(active=bool(_live_marker(db, markers, payload.get("sid"), payload.get("sub"))))

    def session_payload(limit=4096):
        """Require the client and a live Hallinto sign-in, whatever role the
        account has here. Hallinto decides who may use its forms; a person
        whose power comes from a Hallinto group decision needs no admin role
        on this site to look up accounts for them."""
        payload, error = client_payload(limit)
        if error:
            return None, error
        if not _live_marker(db, markers, payload.get("sid"), payload.get("sub")):
            return None, (jsonify(error="access_denied"), 403)
        return payload, None

    def admin_payload(limit=4096):
        """Require the client and a live Hallinto sign-in of an admin account."""
        payload, error = client_payload(limit)
        if error:
            return None, error
        if not _live_marker(db, markers, payload.get("sid"), payload.get("sub")):
            return None, (jsonify(error="access_denied"), 403)
        actor = db.users.find_one({"_id": ObjectId(payload["sub"])},
                                  {"role": 1, "global_admin": 1, "global_permissions": 1, "role_bundle": 1,
                                   "access_review": 1})
        from mielenosoitukset_fi.utils.access_review import lapsed_doc
        if lapsed_doc(actor):
            return None, (jsonify(error="access_denied"), 403)
        # An expired role bundle no longer makes the account an admin.
        from mielenosoitukset_fi.utils.role_bundle_expiry import effective_role_permissions
        role = effective_role_permissions(actor, "user")[0] if actor else None
        if not actor or not (actor.get("global_admin") or role in _ACCOUNT_LOOKUP_ROLES):
            return None, (jsonify(error="access_denied"), 403)
        return payload, None

    @bp.post("/moderation-blocks/sync")
    def moderation_blocks_sync():
        """Store the organizer bans and publishing precedents Hallinto recorded.

        Hallinto decides; this site enforces. Needs a signed-in admin, and
        storing by id makes repeating it harmless."""
        from mielenosoitukset_fi.utils import moderation_blocks

        payload, error = admin_payload(256 * 1024)
        if error:
            return error
        try:
            stored = moderation_blocks.sync(db, payload.get("items"))
        except ValueError:
            return jsonify(error="invalid_request"), 400
        return jsonify(stored=stored)

    @bp.post("/city-admin-applications/list")
    def city_admin_applications_list():
        """City admin applications for OT's handling in Hallinto. Hallinto
        decides who may handle them; this only needs a signed-in admin."""
        from mielenosoitukset_fi.utils import city_admin_applications

        payload, error = admin_payload()
        if error:
            return error
        return jsonify(items=city_admin_applications.hallinto_list(db))

    @bp.post("/city-admin-applications/update")
    def city_admin_applications_update():
        """Record a handling step from Hallinto: the status the applicant sees
        and the Hallinto case. Nothing here grants a role."""
        from mielenosoitukset_fi.utils import city_admin_applications

        payload, error = admin_payload()
        if error:
            return error
        application_id, status, case = payload.get("id"), payload.get("status"), payload.get("case")
        if (not isinstance(application_id, str) or not _ACCOUNT_ID.fullmatch(application_id)
                or status not in city_admin_applications.HALLINTO_STATUSES
                or not isinstance(case, str) or not 0 < len(case) <= 128):
            return jsonify(error="invalid_request"), 400
        try:
            row = city_admin_applications.hallinto_update(db, ObjectId(application_id), status, case, payload["sub"])
        except city_admin_applications.HallintoConflict:
            return jsonify(error="conflict"), 409
        if row is None:
            return jsonify(error="not_found"), 404
        users = {u["_id"]: u for u in db.users.find({"_id": row.get("user_id")}, {"username": 1, "displayname": 1})}
        return jsonify(item=city_admin_applications.hallinto_view(row, users))

    @bp.post("/account-deletions/list")
    def account_deletions_list():
        """Accounts an admin closed for deletion, and what became of them, for
        OT's review in Hallinto. Hallinto decides who may handle them; this only
        needs a signed-in admin. Never returns an email address."""
        from mielenosoitukset_fi.utils import account_deletion

        payload, error = admin_payload()
        if error:
            return error
        return jsonify(items=account_deletion.hallinto_list(db))

    @bp.post("/account-deletions/update")
    def account_deletions_update():
        """Link the Hallinto case to a deletion review. Nothing here erases or
        reopens an account: only a signed order does."""
        from mielenosoitukset_fi.utils import account_deletion

        payload, error = admin_payload()
        if error:
            return error
        review_id, case = payload.get("id"), payload.get("case")
        if (not isinstance(review_id, str) or not _ACCOUNT_ID.fullmatch(review_id)
                or not isinstance(case, str) or not 0 < len(case) <= account_deletion.CASE_MAX):
            return jsonify(error="invalid_request"), 400
        try:
            row = account_deletion.hallinto_update(db, ObjectId(review_id), case, actor=payload["sub"])
        except account_deletion.HallintoConflict:
            return jsonify(error="conflict"), 409
        if row is None:
            return jsonify(error="not_found"), 404
        return jsonify(item=account_deletion.hallinto_view(row))

    @bp.post("/access-reviews/list")
    def access_reviews_list():
        """Admin accounts waiting for review before 1.1.2027. Read only."""
        from mielenosoitukset_fi.utils import access_review

        payload, error = admin_payload()
        if error:
            return error
        items = access_review.hallinto_list(db)
        enforce = access_review.enforced()
        for item in items:
            item["suspended"] = enforce and item["state"] in {"awaiting_reply", "awaiting_ot"}
        return jsonify(items=items)

    def _with_roles(rows, payload):
        """Account views that also list each account's removable roles, up to
        the rank of the signed-in admin who asks."""
        from mielenosoitukset_fi.admin import flask_orders

        actor = db.users.find_one({"_id": ObjectId(payload["sub"])}, {"role": 1}) or {}
        rank = flask_orders._actor_rank(type("Actor", (), {"role": actor.get("role")})())
        return [_account_view(row, flask_orders.held_removable_roles(db, row, rank)) for row in rows]

    @bp.post("/access-reviews/contact")
    def access_reviews_contact():
        """Preview, send or record the reply of the "do you still need your rights?" contact."""
        from mielenosoitukset_fi.utils import access_review

        payload, error = admin_payload()
        if error:
            return error
        account, action = payload.get("id"), payload.get("action")
        by = str((db.users.find_one({"_id": ObjectId(payload["sub"])}, {"username": 1}) or {}).get("username") or "")
        try:
            if action == "preview":
                return jsonify(access_review.contact_preview(db, account))
            if action == "send":
                return jsonify(contact=access_review.contact_send(db, account, by))
            if action == "followup":
                return jsonify(contact=access_review.contact_followup(db, account, by))
            if action == "reply":
                if account == payload["sub"]:
                    return jsonify(error="access_denied"), 403
                if not payload.get("review_deadline"):
                    return jsonify(error="stale_reply"), 409
                return jsonify(contact=access_review.contact_reply(
                    db, account, payload.get("reply"), by, payload.get("note") or "",
                    situation=payload.get("situation") or "", roles=payload.get("roles"),
                    until=payload.get("until") or "", hand_deadline=payload["review_deadline"]))
        except access_review.ContactError as exc:
            return jsonify(error=exc.code), exc.status
        return jsonify(error="invalid_request"), 400

    @bp.post("/accounts/search")
    def account_search():
        """Find accounts by the start of a username or name, by @username, or by
        a whole email address. The address is only matched, never returned."""
        payload, error = session_payload()
        if error:
            return error
        query = payload.get("q")
        if not isinstance(query, str) or not 3 <= len(query.strip()) <= 64:
            return jsonify(error="invalid_request"), 400
        query = query.strip()
        if "@" in query[1:]:
            email = normalize_email(query)
            match = {"$or": [{"email_canonical": email},
                             {"email": {"$regex": "^" + re.escape(email) + "$", "$options": "i"}}]}
        else:
            prefix = "^" + re.escape(query.lstrip("@"))
            match = {"$or": [{"username": {"$regex": prefix, "$options": "i"}},
                             {"displayname": {"$regex": prefix, "$options": "i"}}]}
        rows = db.users.find(match).sort("username", 1).limit(_ACCOUNT_SEARCH_LIMIT)
        return jsonify(items=_with_roles(rows, payload))

    @bp.post("/accounts/lookup")
    def account_lookup():
        payload, error = session_payload()
        if error:
            return error
        ids = payload.get("ids")
        if (not isinstance(ids, list) or not 0 < len(ids) <= _ACCOUNT_LOOKUP_LIMIT
                or not all(isinstance(i, str) and _ACCOUNT_ID.fullmatch(i) for i in ids)):
            return jsonify(error="invalid_request"), 400
        rows = db.users.find({"_id": {"$in": [ObjectId(i) for i in set(ids)]}}, _ACCOUNT_FIELDS)
        return jsonify(items=[_account_view(row) for row in rows])

    @bp.post("/accounts/invite")
    def account_invite():
        """Create an ordinary account for a person who has none and email
        them a link to set their password. The admin signed in to Hallinto
        is recorded as the creator."""
        from mielenosoitukset_fi.admin.user_history import (
            PENDING_HISTORY, flush_user_history, history_event, user_snapshot)

        payload, error = admin_payload()
        if error:
            return error
        actor_doc = db.users.find_one({"_id": ObjectId(payload["sub"])})
        actor = User.from_db(actor_doc)
        if not (actor.has_full_permissions() or "CREATE_USER" in (actor.global_permissions or [])):
            return jsonify(error="access_denied"), 403
        email, username, name = (payload.get(k) for k in ("email", "username", "name"))
        if not all(isinstance(v, str) for v in (email, username)) or not isinstance(name or "", str):
            return jsonify(error="invalid_request"), 400
        email, username = normalize_email(email), normalize_username(username)
        name = (name or "").strip() or username
        if (len(email) > 254 or not valid_email(email) or not validate_username(username)[0]
                or len(name) > 64 or is_reserved_identity_name(name)):
            return jsonify(error="invalid_request"), 400
        existing = db.users.find_one({"email_canonical": email}, _ACCOUNT_FIELDS) or db.users.find_one(
            {"email": {"$regex": "^" + re.escape(email) + "$", "$options": "i"}}, _ACCOUNT_FIELDS)
        if existing:
            return jsonify(error="email_in_use", account=_account_view(existing)), 409
        if db.users.find_one({"$or": [{"username_canonical": username},
                                      {"username": {"$regex": "^" + re.escape(username) + "$", "$options": "i"}}]},
                             {"_id": 1}):
            return jsonify(error="username_in_use"), 409

        user_doc = User.create_user(username, secrets.token_urlsafe(48), email, name)
        user_doc.update({"_id": ObjectId(), "active": True, "created_via": "hallinto"})
        creator = {"id": str(actor._id), "username": actor.username, "role": actor.role, "via": "hallinto"}
        user_doc[PENDING_HISTORY] = [history_event(user_doc["_id"], {}, user_snapshot(user_doc, {}),
                                                   creator, "user_created")]
        try:
            db.users.insert_one(user_doc)
        except DuplicateKeyError:
            return jsonify(error="username_in_use"), 409
        flush_user_history(db, user_doc["_id"])

        reset_url = f"{origin.scheme}://{origin.netloc}" + url_for(
            "users.auth.password_reset", token=generate_reset_token(email))
        try:
            invite_sender().queue_email(
                template_name="hallinto_account_invite.html",
                subject=email_subject("Sinulle on luotu tili mielenosoitukset.fi-palveluun"),
                recipients=[email],
                context={"user_name": name, "username": username, "reset_url": reset_url,
                         "reset_request_url": f"{origin.scheme}://{origin.netloc}"
                                              + url_for("users.auth.password_reset_request")},
            )
            sent = True
        except Exception:  # The account exists; the person can still use "forgot password".
            logging.getLogger(__name__).exception("Hallinto account invite email failed")
            sent = False
        return jsonify(account=_account_view(user_doc), invited=sent), 201

    @bp.post("/escalated-cases/list")
    def escalated_cases_list():
        """Cases escalated to OT or Johtoryhmä. Hallinto decides who may see
        them (power ``case_escalations``); this needs a signed-in admin."""
        from mielenosoitukset_fi.utils import case_escalation

        payload, error = admin_payload()
        if error:
            return error
        from mielenosoitukset_fi.utils import case_reasons

        return jsonify(
            items=case_escalation.hallinto_list(db, f"{origin.scheme}://{origin.netloc}"),
            reject_reasons=case_reasons.hallinto_reject_choices(),
        )

    @bp.post("/escalated-cases/update")
    def escalated_cases_update():
        """Record one Hallinto step on an escalated case: approve, reject or
        escalate (OT to Johtoryhmä). The decision uses the same service as the
        admin pages and is recorded as the signed-in account."""
        from mielenosoitukset_fi.utils import case_escalation

        payload, error = admin_payload()
        if error:
            return error
        case_id, action = payload.get("id"), payload.get("action")
        reason, message = payload.get("reason") or "", payload.get("message") or ""
        reason_key, duplicate_of = payload.get("reason_key") or "", payload.get("duplicate_of") or ""
        if (not isinstance(reason_key, str) or not isinstance(duplicate_of, str)
                or not isinstance(case_id, str) or not _ACCOUNT_ID.fullmatch(case_id)
                or action not in case_escalation.HALLINTO_ACTIONS
                or not isinstance(reason, str) or not isinstance(message, str)):
            return jsonify(error="invalid_request"), 400
        account = db.users.find_one({"_id": ObjectId(payload["sub"])}, {"username": 1}) or {}
        actor = {"id": payload["sub"], "name": account.get("username") or payload["sub"]}
        try:
            item = case_escalation.hallinto_update(
                db, case_id, action, reason=reason, message=message, actor=actor,
                reason_key=reason_key, duplicate_of=duplicate_of,
                base_url=f"{origin.scheme}://{origin.netloc}", email_sender=invite_sender())
        except case_escalation.HallintoCaseError as exc:
            return jsonify(error=exc.code), exc.status
        return jsonify(item=item)

    @bp.post("/escalated-cases/resolve-demo")
    def escalated_cases_resolve_demo():
        """Find the original of a duplicate from a pasted link, Lyhytlinkki,
        number or id, before the decision is recorded in Hallinto."""
        from mielenosoitukset_fi.utils import case_reasons

        payload, error = admin_payload()
        if error:
            return error
        case_id, reference = payload.get("id"), payload.get("reference")
        if (not isinstance(case_id, str) or not _ACCOUNT_ID.fullmatch(case_id)
                or not isinstance(reference, str)):
            return jsonify(error="invalid_request"), 400
        if not reference.strip():
            return jsonify(error="original_missing"), 400
        original = case_reasons.demo_by_reference(db, reference)
        if not original:
            return jsonify(error="original_not_found"), 400
        case = db.cases.find_one({"_id": ObjectId(case_id), "type": "new_demo"}, {"meta": 1, "demo_id": 1})
        if not case:
            return jsonify(error="not_found"), 404
        if str(case.get("demo_id") or "") == str(original["_id"]):
            return jsonify(error="original_is_case"), 400
        return jsonify(demo={"id": str(original["_id"]), "title": original.get("title") or ""})

    @bp.post("/moderation-reviews/list")
    def moderation_reviews_list():
        """Rejections and take-downs waiting for OT review, then recent closed
        ones. Hallinto decides who may review; this needs a signed-in admin."""
        from mielenosoitukset_fi.utils import moderation_reviews

        payload, error = admin_payload()
        if error:
            return error
        base = f"{origin.scheme}://{origin.netloc}"
        items = moderation_reviews.list_reviews(db)
        for item in items:
            item["link"] = base + url_for("admin_demo.open_demo_decision", demo_id=item["demo"]["id"])
        return jsonify(items=items)

    @bp.post("/moderation-reviews/update")
    def moderation_reviews_update():
        """Record one OT step: confirm, overturn (publishes the demonstration),
        needs_info, or reconsider (a request that arrived on ``received_on``).
        The signed-in account is recorded; the submitter is emailed."""
        from mielenosoitukset_fi.demonstrations.decisions import apply_demo_decision
        from mielenosoitukset_fi.utils import moderation_reviews

        payload, error = admin_payload()
        if error:
            return error
        review_id, action, message = payload.get("id"), payload.get("action"), payload.get("message")
        received = payload.get("received_on")
        if (not isinstance(review_id, str) or not _ACCOUNT_ID.fullmatch(review_id)
                or action not in ("confirm", "overturn", "needs_info", "reconsider")
                or not isinstance(message or "", str) or not isinstance(received or "", str)):
            return jsonify(error="invalid_request"), 400
        received_on = None
        if received:
            try:
                day = datetime.strptime(received, "%Y-%m-%d")
            except ValueError:
                return jsonify(error="invalid_request"), 400
            received_on = (day.replace(tzinfo=moderation_reviews.HELSINKI)
                           .astimezone(UTC).replace(tzinfo=None))
        account = db.users.find_one({"_id": ObjectId(payload["sub"])}, {"username": 1}) or {}
        actor = {"id": payload["sub"], "name": account.get("username") or payload["sub"]}
        sender = invite_sender()

        row = db[moderation_reviews.COLLECTION].find_one(
            {"_id": ObjectId(review_id)}, {"demo_id": 1}) or {}
        public_url = (f"{origin.scheme}://{origin.netloc}"
                      + url_for("demonstration_detail", demo_id=str(row["demo_id"]))
                      if row.get("demo_id") else None)

        def publish(demo_id, by):
            apply_demo_decision(
                db, demo_id, "approved",
                actor={"user_id": by["id"], "username": by["name"], "via": "hallinto_review"},
                source="hallinto_review", email_sender=sender, notify_submitter=False,
                public_url=public_url,
            )

        try:
            item = moderation_reviews.record(
                db, review_id, action, actor=actor, message=message, received_on=received_on,
                email_sender=sender, public_url=public_url, apply_decision=publish,
            )
        except moderation_reviews.ReviewError as exc:
            return jsonify(error=exc.code), exc.status
        return jsonify(item=item)

    def _org_request_view(row):
        org = row.get("organization") or {}
        applicant = row.get("applicant") or {}
        stamp = lambda value: value.replace(tzinfo=UTC).isoformat() if value else None
        return {
            "id": str(row["_id"]), "status": row.get("status"),
            "organization": {**{key: org.get(key) for key in ("name", "email", "links", "business_id", "description")},
                             # The city's display name; the logo's bytes stay in Flask until O4 copies them.
                             "city": CITY_KEY_TO_NAME.get(org.get("city"), org.get("city")) if org.get("city") else None,
                             "has_logo": bool(row.get("logo"))},
            "applicant": {"name": applicant.get("name"), "email": applicant.get("email"), "role": applicant.get("role"),
                          "account": str(applicant["user_id"]) if applicant.get("user_id") else None},
            "represents": bool(row.get("represents")), "access": row.get("access"),
            "invite_email": row.get("invite_email"), "onboarding": bool(row.get("onboarding")),
            "status_message": row.get("status_message"), "case": row.get("hallinto_case"),
            # Access recovery (O5): what is asked, for whom, and the open request it duplicates.
            "kind": row.get("kind") or "account",
            "need": row.get("need"), "person_email": row.get("person_email"), "person_role": row.get("person_role"),
            "target_organization": row.get("target_organization_id"),
            "duplicate_of": str(row["duplicate_of"]) if row.get("duplicate_of") else None,
            # The outbound invitation (O6) this request answers, if it came from one.
            "invitation_case": row.get("invitation_case"),
            "organization_id": str(row["organization_id"]) if row.get("organization_id") else None,
            "owner_state": row.get("owner_state"), "logo_state": row.get("logo_state"),
            "created_at": stamp(row.get("created_at")), "updated_at": stamp(row.get("updated_at")),
            # The 7-day objection notice (O3): needed only for a suggestion, and only once sending is on.
            "notice": org_notice.view(row, current_app.config.get("ORG_NOTICE_ENABLED") is True),
        }

    @bp.post("/organization-requests/list")
    def organization_requests_list():
        """Requests whose applicant confirmed the address, newest first. Hallinto
        decides who may handle them; this only needs a signed-in admin account."""
        payload, error = admin_payload()
        if error:
            return error
        # Access recovery requests (O5) are never listed with account requests, so
        # nothing that handles those can mistake one for a request to create an
        # organization. They are read with {"kind": "access_recovery"}.
        recovery = payload.get("kind") == "access_recovery"
        rows = db.organization_requests.find(
            {"status": {"$in": list(_ORG_REQUEST_STATUSES)},
             "kind": "access_recovery" if recovery else {"$ne": "access_recovery"}},
            {"status_token_hash": 0, "logo.data": 0},
        ).sort("created_at", -1).limit(100)
        return jsonify(items=[_org_request_view(row) for row in rows])

    @bp.post("/organization-requests/create")
    def organization_requests_create():
        """A request typed in by a Hallinto member (Lomakkeet), so one that came by
        phone, mail or a meeting is handled in the same process as the web form's.
        It becomes an ordinary `received` request; the applicant has no status link
        and no account is linked. Hallinto decides who may enter requests."""
        from urllib.parse import urlsplit as _split

        from mielenosoitukset_fi.utils.cities import normalize_city_key, valid_city_key

        payload, error = admin_payload()
        if error:
            return error

        def text(key, low, high):
            value = payload.get(key)
            value = value.strip() if isinstance(value, str) else ""
            return value if low <= len(value) <= high else None

        name, applicant_name = text("name", 2, 120), text("applicant_name", 2, 120)
        description, role = text("description", 0, 1500), text("applicant_role", 0, 120)
        if name is None or applicant_name is None or description is None or role is None:
            return jsonify(error="invalid_request"), 400
        represents = payload.get("represents") is True
        links, raw_links = [], payload.get("links")
        if not isinstance(raw_links, list):
            return jsonify(error="invalid_request"), 400
        for value in raw_links:
            value = value.strip() if isinstance(value, str) else ""
            if not value:
                continue
            value = value if "://" in value else "https://" + value
            parts = _split(value)
            if (parts.scheme not in ("http", "https") or not parts.hostname or "." not in parts.hostname
                    or parts.username or len(value) > 300):
                return jsonify(error="invalid_link"), 400
            if parts.geturl() not in links:
                links.append(parts.geturl())
        if not 1 <= len(links) <= 5:
            return jsonify(error="invalid_link"), 400
        org = {"name": name, "links": links, "description": description}
        org_email = normalize_email(payload.get("email") or "")
        if org_email:
            if len(org_email) > 254 or not valid_email(org_email):
                return jsonify(error="invalid_email"), 400
            org["email"] = org_email
        business_id = (payload.get("business_id") or "").strip() if isinstance(payload.get("business_id"), str) else ""
        if business_id:
            if not re.fullmatch(r"\d{7}-\d", business_id):
                return jsonify(error="invalid_business_id"), 400
            org["business_id"] = business_id
        city = (payload.get("city") or "").strip() if isinstance(payload.get("city"), str) else ""
        if city:
            if not valid_city_key(normalize_city_key(city)):
                return jsonify(error="invalid_city"), 400
            org["city"] = normalize_city_key(city)
        applicant = {"name": applicant_name, "role": role}
        applicant_email = normalize_email(payload.get("applicant_email") or "")
        if applicant_email:
            if len(applicant_email) > 254 or not valid_email(applicant_email):
                return jsonify(error="invalid_email"), 400
            applicant["email"] = applicant_email
        now = utcnow()
        row = {"organization": org, "applicant": applicant, "represents": represents,
               "onboarding": payload.get("onboarding") is True, "status": "received",
               "created_at": now, "updated_at": now, "email_confirmed_at": now,
               "source": "hallinto-manual", "entered_by": payload["sub"], "case_pending": False,
               "history": [{"status": "received", "at": now, "by": payload["sub"]}]}
        if represents:
            access = payload.get("access")
            # An own account needs a signed-in applicant, which a typed-in request has not.
            if access not in ("organization_account", "invite") or (access == "organization_account" and "email" not in org):
                return jsonify(error="invalid_access"), 400
            row["access"] = access
            if access == "invite":
                invite_email = normalize_email(payload.get("invite_email") or "")
                if not invite_email or len(invite_email) > 254 or not valid_email(invite_email):
                    return jsonify(error="invalid_email"), 400
                row["invite_email"] = invite_email
        inserted = db.organization_requests.insert_one(row)
        row["_id"] = inserted.inserted_id
        return jsonify(item=_org_request_view(row)), 201

    @bp.post("/organization-requests/update")
    def organization_requests_update():
        """Record a handling step from Hallinto: the status the applicant sees, an
        optional message, the Hallinto case and a changed access choice. Nothing here
        creates an organization or grants access."""
        payload, error = admin_payload()
        if error:
            return error
        request_id, status, message = payload.get("id"), payload.get("status"), payload.get("message")
        case, access, invite_email = payload.get("case"), payload.get("access"), payload.get("invite_email")
        if (not isinstance(request_id, str) or not _ACCOUNT_ID.fullmatch(request_id)
                or status not in _ORG_REQUEST_STATUSES or status == "received"
                or not isinstance(message or "", str) or len(message or "") > 1000
                or not isinstance(case or "", str) or len(case or "") > 64
                or access not in (None, "organization_account", "own_account", "invite")
                or not isinstance(invite_email or "", str)):
            return jsonify(error="invalid_request"), 400
        update = {"status": status, "updated_at": utcnow(), "case_pending": False}
        if message is not None:
            update["status_message"] = message.strip()
        if case:
            update["hallinto_case"] = case
        if access:
            if access == "invite":
                invite_email = normalize_email(invite_email or "")
                if len(invite_email) > 254 or not valid_email(invite_email):
                    return jsonify(error="invalid_request"), 400
                update["invite_email"] = invite_email
            update["access"] = access
        # Access and invite choices belong to account requests, never to a recovery request.
        flt = {"_id": ObjectId(request_id), "status": {"$in": list(_ORG_REQUEST_STATUSES)},
               **({"represents": True, "kind": {"$ne": "access_recovery"}} if access else {})}
        projection = {"status_token_hash": 0, "logo.data": 0}
        before = db.organization_requests.find_one(flt, projection)
        if not before:
            return jsonify(error="not_found"), 404
        # A closed request stays closed: approved, rejected and withdrawn never change.
        if before.get("status") in ("approved", "rejected", "withdrawn") and before.get("status") != status:
            return jsonify(error="request_closed"), 409
        # A repeat of the same step changes nothing: no second history entry, no second mail.
        unchanged = (before.get("status") == status
                     and (message is None or before.get("status_message") == update["status_message"])
                     and (not case or before.get("hallinto_case") == case)
                     and (not access or (before.get("access") == access
                                         and (access != "invite" or before.get("invite_email") == update["invite_email"]))))
        if unchanged:
            return jsonify(item=_org_request_view(before))
        row = db.organization_requests.find_one_and_update(
            {**flt, "status": before.get("status")},
            {"$set": update, "$push": {"history": {"status": status, "at": update["updated_at"],
                                                   "by": payload["sub"], "access": access}}},
            projection=projection, return_document=True,
        )
        if not row:
            return jsonify(error="not_found"), 404
        if before.get("status") != status and status in _ORG_REQUEST_MAILS:
            _mail_org_request_status(db, row, status)
        return jsonify(item=_org_request_view(row))

    def _notice_target(payload):
        request_id = payload.get("id")
        if not isinstance(request_id, str) or not _ACCOUNT_ID.fullmatch(request_id):
            return None
        return ObjectId(request_id)

    @bp.post("/organization-requests/notice")
    def organization_requests_notice():
        """Send the 7-day objection notice of a suggested organization, once. Off
        (404) until ORG_NOTICE_ENABLED; a repeat sends nothing."""
        payload, error = admin_payload()
        if error:
            return error
        if current_app.config.get("ORG_NOTICE_ENABLED") is not True:
            return jsonify(error="notice_off"), 404
        target = _notice_target(payload)
        if target is None:
            return jsonify(error="invalid_request"), 400
        row, failure = org_notice.send(db, target, payload["sub"], invite_sender())
        if failure:
            return jsonify(error=failure[0]), failure[1]
        return jsonify(item=_org_request_view(row))

    @bp.post("/organization-requests/objection")
    def organization_requests_objection():
        """A handler records that the organization answered with an objection (or
        takes it back). Hallinto stops the approval while one is recorded."""
        payload, error = admin_payload()
        if error:
            return error
        target = _notice_target(payload)
        if target is None or not isinstance(payload.get("received"), bool):
            return jsonify(error="invalid_request"), 400
        row, failure = org_notice.record_objection(db, target, payload["sub"], payload["received"])
        if failure:
            return jsonify(error=failure[0]), failure[1]
        return jsonify(item=_org_request_view(row))

    @bp.post("/appeals/list")
    def appeals_list():
        """Valitukset, newest first. The complainant's name and address stay here:
        Hallinto decides, and this site mails the päätös."""
        from mielenosoitukset_fi.utils import appeals

        payload, error = session_payload()
        if error:
            return error
        return jsonify(items=[appeals.view(row, db) for row in appeals.list_rows(db)])

    @bp.post("/appeals/create")
    def appeals_create():
        """A valitus typed in by a Hallinto member, for one that came by mail to
        hallinto@. It is stored like one from the web form; the complainant gets
        the same confirmation mail. Hallinto decides who may enter them."""
        from mielenosoitukset_fi.utils import appeals

        payload, error = session_payload(32 * 1024)
        if error:
            return error
        try:
            row = appeals.create(db, payload, payload["sub"])
        except appeals.AppealError as exc:
            return jsonify(error=exc.code), exc.status
        return jsonify(item=appeals.view(row, db)), 201

    @bp.post("/appeals/update")
    def appeals_update():
        """Record Hallinto's step: its case, or the päätös. The päätös is the
        closed set of fields in utils/appeals.py; it names a body, never a person.
        A repeat changes nothing and sends no second mail."""
        from mielenosoitukset_fi.utils import appeals

        payload, error = session_payload(64 * 1024)
        if error:
            return error
        try:
            item, _ = appeals.record_step(db, payload, payload["sub"])
        except appeals.AppealError as exc:
            return jsonify(error=exc.code), exc.status
        return jsonify(item=item)

    @bp.post("/organization-requests/create-organization")
    def organization_requests_create_organization():
        """Carry out an approved request (slice O4): create the organization, copy
        the logo and give the owner access as the request's access choice says.
        Idempotent: a repeat finishes the steps that are missing. Hallinto has
        decided; this only needs the request to be approved by the named case."""
        from flask import current_app

        from mielenosoitukset_fi.utils.org_request_owner import OwnerError, create_for_request
        from mielenosoitukset_fi.utils.s3 import upload_image_fileobj

        payload, error = admin_payload()
        if error:
            return error
        actor = User.from_db(db.users.find_one({"_id": ObjectId(payload["sub"])}))
        if not (actor.has_full_permissions() or "CREATE_ORGANIZATION" in (actor.global_permissions or [])):
            return jsonify(error="access_denied"), 403
        request_id, case = payload.get("id"), payload.get("case")
        if (not isinstance(request_id, str) or not _ACCOUNT_ID.fullmatch(request_id)
                or not isinstance(case, str) or not 0 < len(case) <= 64):
            return jsonify(error="invalid_request"), 400
        row = db.organization_requests.find_one({"_id": ObjectId(request_id)}, {"status_token_hash": 0})
        if not row or row.get("kind") == "access_recovery":
            # A recovery request never creates an organization; it only invites a person.
            return jsonify(error="not_found"), 404
        base = f"{origin.scheme}://{origin.netloc}"

        def send_invite(email, context):
            invite_sender().queue_email(
                template_name="invite_to_organization.html",
                subject=email_subject("Kutsu liittyä organisaatioon %(organization_name)s", organization_name=context['organization_name']),
                recipients=[email],
                context={"invite_url": base + url_for("users.user_orgs.accept_invite",
                                                      organization_id=context["organization_id"]),
                         "inviter_name": "Mielenosoitukset.fi",
                         "organization_name": context["organization_name"]})

        def send_account_invite(user_doc, email):
            invite_sender().queue_email(
                template_name="hallinto_account_invite.html",
                subject=email_subject("Organisaatiollesi on luotu tili mielenosoitukset.fi-palveluun"),
                recipients=[email],
                context={"user_name": user_doc.get("displayname") or user_doc["username"],
                         "username": user_doc["username"],
                         "reset_url": base + url_for("users.auth.password_reset", token=generate_reset_token(email)),
                         "reset_request_url": base + url_for("users.auth.password_reset_request")})

        try:
            result = create_for_request(
                db, row, actor_id=payload["sub"], case=case, now=utcnow(),
                send_invite=send_invite, send_account_invite=send_account_invite,
                upload=upload_image_fileobj, bucket=current_app.config.get("S3_BUCKET"))
        except OwnerError as failure:
            return jsonify(error=failure.code), failure.status
        return jsonify(**result)

    app.register_blueprint(bp)
