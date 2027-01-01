import json
import posixpath
import re
import hashlib
import secrets
from datetime import timedelta
from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    current_app,
    session,
    make_response,
    abort,
)
from urllib.parse import urlsplit
from werkzeug.exceptions import RequestEntityTooLarge
from flask_login import login_user, logout_user, login_required, current_user
from flask_babel import gettext as _

from config import Config
from mielenosoitukset_fi.users.models import MFAToken, PendingMFA, User, UserMFA
from mielenosoitukset_fi.utils import sms_gateway
from mielenosoitukset_fi.utils.auth import (
    reset_invalidation_enabled,
    token_issued_before,
    generate_confirmation_token,
    verify_confirmation_token,
    generate_reset_token,
    verify_reset_token,
)
from mielenosoitukset_fi.utils.flashing import flash_message
from mielenosoitukset_fi.utils import invite_tokens
from mielenosoitukset_fi.utils.helpers import is_strong_password
from mielenosoitukset_fi.utils.mail_links import mail_url_for
from mielenosoitukset_fi.utils.validators import (
    is_reserved_identity_name,
    normalize_email,
    normalize_username,
    valid_email,
    validate_username,
)
from mielenosoitukset_fi.utils.s3 import upload_image_fileobj
from mielenosoitukset_fi.utils.request_ip import get_client_ip
from mielenosoitukset_fi.database_manager import DatabaseManager
from bson.objectid import ObjectId
from pymongo.errors import DuplicateKeyError
from pymongo import ReturnDocument
from werkzeug.utils import secure_filename
import importlib
from mielenosoitukset_fi.utils.time_utils import utcnow
import datetime
import smtplib
from email.mime.text import MIMEText

# import stuff needed for qr code generation
import pyqrcode
import base64
from io import BytesIO
from flask import jsonify

from mielenosoitukset_fi.utils.tokens import (
    PRIVILEGED_SCOPES,
    SUPPORTED_SCOPES,
    create_token,
    token_usage_logs_collection,
    tokens_collection,
)
from mielenosoitukset_fi.utils.logout_token import is_prefetch_request, make_logout_token, valid_logout_token
from mielenosoitukset_fi.utils.step_up import clear_elevation, is_elevated, step_up_required_response, sudo_required


MFA_PENDING_LOGIN_KEY = "mfa_pending_login"
MFA_PENDING_LOGIN_TTL_SECONDS = 5 * 60
MFA_PENDING_LOGIN_MAX_ATTEMPTS = 5


LOGIN_FAILURE_WINDOW_SECONDS = 15 * 60
# Failures for one username from one address. Counting per address keeps a
# stranger from locking an account out of every network with a few guesses.
LOGIN_FAILURES_PER_USERNAME = 10
LOGIN_FAILURES_PER_IP = 30
# Failures for one username from all addresses together: a ceiling for
# guessing spread across many addresses, out of reach of a single client.
LOGIN_FAILURES_PER_USERNAME_ALL_IPS = 100
LOGIN_THROTTLED_MESSAGE = "Liian monta epäonnistunutta kirjautumisyritystä. Yritä uudelleen 15 minuutin kuluttua."


def _login_failure_keys(username, ip):
    """Hashed per-window keys, so no username or IP address is stored in clear."""
    bucket = int(utcnow().timestamp()) // LOGIN_FAILURE_WINDOW_SECONDS
    keys = {}
    user = (username or "").casefold()
    for kind, identity, limit in (
        ("user-ip", f"{user}\n{ip}" if user and ip else "", LOGIN_FAILURES_PER_USERNAME),
        ("ip", ip or "", LOGIN_FAILURES_PER_IP),
        ("user", user, LOGIN_FAILURES_PER_USERNAME_ALL_IPS),
    ):
        if identity:
            keys["login-limit:" + _pending_mfa_digest(f"{kind}:{identity}:{bucket}")] = limit
    return keys


def _login_throttled(username, ip):
    """True when this username or IP address used up its failed password checks."""
    keys = _login_failure_keys(username, ip)
    for row in _pending_mfa_collection().find({"_id": {"$in": list(keys)}}, {"attempts": 1}):
        if row.get("attempts", 0) >= keys[row["_id"]]:
            return True
    return False


def _record_login_failure(username, ip):
    """Count a failed password check for the username and the IP address."""
    collection = _pending_mfa_collection()
    now = utcnow()
    expires_at = now + timedelta(seconds=2 * LOGIN_FAILURE_WINDOW_SECONDS)
    for key in _login_failure_keys(username, ip):
        collection.update_one(
            {"_id": key},
            {"$inc": {"attempts": 1}, "$setOnInsert": {"kind": "login_rate_limit", "expires_at": expires_at}},
            upsert=True,
        )
    collection.delete_many({"kind": "login_rate_limit", "expires_at": {"$lt": now}})


def _pending_mfa_collection():
    """Resolve challenges through the active database, including in tests."""
    return _get_mongo()["mfa_login_challenges"]


def _pending_mfa_digest(value):
    """Store a digest rather than a bearer challenge or password hash."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


RESEND_CONFIRMATION_LIMIT = 3
RESEND_CONFIRMATION_WINDOW_SECONDS = 3600


def _resend_confirmation_allowed(user_id):
    """Count a confirmation resend for this account; False once the hourly limit is used.

    Anyone can ask for a resend by address or username, so without a cap the form could
    flood an unconfirmed address with mail.
    """
    collection = _pending_mfa_collection()
    now = utcnow()
    bucket = int(now.timestamp()) // RESEND_CONFIRMATION_WINDOW_SECONDS
    key = "resend-confirm:" + _pending_mfa_digest(f"{user_id}:{bucket}")
    row = collection.find_one_and_update(
        {"_id": key},
        {"$inc": {"attempts": 1}, "$setOnInsert": {
            "kind": "login_rate_limit",
            "expires_at": now + timedelta(seconds=2 * RESEND_CONFIRMATION_WINDOW_SECONDS),
        }},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return (row or {}).get("attempts", 1) <= RESEND_CONFIRMATION_LIMIT


def _clear_pending_mfa_login():
    """Revoke this browser's pending first factor and remove its handle."""
    challenge = session.pop(MFA_PENDING_LOGIN_KEY, None)
    if isinstance(challenge, str):
        _pending_mfa_collection().delete_one(
            {"_id": _pending_mfa_digest(challenge)}
        )
    session.modified = True


def _set_pending_mfa_login(user):
    """Remember a verified first factor without retaining its password."""
    challenge = secrets.token_urlsafe(32)
    now = utcnow()
    collection = _pending_mfa_collection()
    # Expiry is enforced on every read/consume even before physical cleanup.
    collection.delete_many({"expires_at": {"$lte": now}})
    collection.insert_one({
        "_id": _pending_mfa_digest(challenge),
        "user_id": user._id,
        "credential_version": _pending_mfa_digest(user.password_hash),
        "expires_at": now + timedelta(seconds=MFA_PENDING_LOGIN_TTL_SECONDS),
        "attempts": 0,
        "used": False,
    })
    session[MFA_PENDING_LOGIN_KEY] = challenge
    session.modified = True


def _get_pending_mfa_user():
    """Reserve one bounded verification attempt on a live server-held proof."""
    challenge = session.get(MFA_PENDING_LOGIN_KEY)
    if not isinstance(challenge, str):
        _clear_pending_mfa_login()
        return None
    pending = _pending_mfa_collection().find_one_and_update(
        {
            "_id": _pending_mfa_digest(challenge),
            "used": False,
            "expires_at": {"$gt": utcnow()},
            "attempts": {"$lt": MFA_PENDING_LOGIN_MAX_ATTEMPTS},
        },
        {"$inc": {"attempts": 1}},
    )
    if not pending:
        _clear_pending_mfa_login()
        return None
    user_doc = _get_mongo().users.find_one({"_id": pending["user_id"]})
    if not user_doc:
        _clear_pending_mfa_login()
        return None

    user = User.from_db(user_doc)
    if (
        not user.confirmed
        or not user.mfa_enabled
        or not user.active
        or user.banned
        or pending["credential_version"] != _pending_mfa_digest(user.password_hash)
    ):
        _clear_pending_mfa_login()
        return None
    return user


def _consume_pending_mfa_login(user):
    """Consume once, then authorize against persisted credentials atomically."""
    challenge = session.get(MFA_PENDING_LOGIN_KEY)
    if not isinstance(challenge, str):
        return None
    proof = _pending_mfa_collection().find_one_and_update(
        {
            "_id": _pending_mfa_digest(challenge),
            "user_id": user._id,
            "used": False,
            "expires_at": {"$gt": utcnow()},
            "attempts": {"$lte": MFA_PENDING_LOGIN_MAX_ATTEMPTS},
        },
        {"$set": {"used": True}},
    )
    if not proof:
        return None
    users = _get_mongo().users
    current = users.find_one({"_id": proof["user_id"]})
    if not current or proof["credential_version"] != _pending_mfa_digest(current["password_hash"]):
        return None
    # Password changes write this same document. If a reset wins before this
    # compare-and-set, authorization fails; the already-used proof stays burned.
    authorized = users.find_one_and_update(
        {
            "_id": proof["user_id"],
            "password_hash": current["password_hash"],
            "confirmed": True,
            "mfa_enabled": True,
            "banned": {"$ne": True},
            "$or": [{"active": True}, {"active": {"$exists": False}}],
        },
        {"$set": {"last_mfa_login_at": utcnow()}},
        return_document=ReturnDocument.AFTER,
    )
    return User.from_db(authorized) if authorized else None


def generate_qr(url: str) -> str:
    """
    Generate a QR code for the given URL and return it as a base64-encoded string.

    Parameters
    ----------
    url : str
        The URL to encode in the QR code.

    Returns
    -------
    str
        The base64-encoded string representation of the QR code image.
    """
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Invalid URL. The URL must be a non-empty string.")

    qr = pyqrcode.create(url)  # Generate the QR code
    buffer = BytesIO()  # Create an in-memory bytes buffer
    qr.png(buffer, scale=6)  # Save the QR code as a PNG into the buffer
    buffer.seek(0)  # Reset the buffer's position to the beginning
    img_base64 = base64.b64encode(buffer.read()).decode(
        "utf-8"
    )  # Convert image bytes to base64
    return img_base64


EmailSender = importlib.import_module(
    "mielenosoitukset_fi.emailer.EmailSender", "mielenosoitukset_fi"
).EmailSender

email_sender = EmailSender()
db_manager = DatabaseManager().get_instance()
mongo = db_manager.get_db()

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


login_logs = mongo["login_logs"]

token_access_requests = mongo["api_token_requests"]


def _get_mongo():
    """Return the active database handle."""
    return DatabaseManager.get_instance().get_db()


def _find_user_by_username(username: str):
    """Find a user by canonical username, falling back to legacy casing."""
    username = normalize_username(username)
    if not username:
        return None

    users = _get_mongo().users
    user = users.find_one({"username_canonical": username})
    if user:
        return user

    case_insensitive_username = {
        "$regex": f"^{re.escape(username)}$",
        "$options": "i",
    }
    return users.find_one({"username": case_insensitive_username})


def _find_user_by_email(email: str):
    """Find a user by canonical email, falling back to legacy casing."""
    email = normalize_email(email)
    if not email:
        return None

    users = _get_mongo().users
    user = users.find_one({"email_canonical": email})
    if user:
        return user
    return users.find_one({
        "email": {"$regex": f"^{re.escape(email)}$", "$options": "i"},
    })


def _username_exists(username: str) -> bool:
    """Check canonical usernames while remaining compatible with older user documents."""
    return _find_user_by_username(username) is not None


def _username_taken_by_other(username: str, user_id: ObjectId) -> bool:
    """Return whether another account owns the canonical username."""
    username = normalize_username(username)
    if not username:
        return False
    query = {
        "_id": {"$ne": ObjectId(user_id)},
        "$or": [
            {"username_canonical": username},
            {"username": {"$regex": f"^{re.escape(username)}$", "$options": "i"}},
        ],
    }
    return _get_mongo().users.find_one(query, {"_id": 1}) is not None


@auth_bp.before_app_request
def enforce_required_identity_change():
    """Keep flagged accounts in the forced password and identity flow until it is complete."""
    if not current_user.is_authenticated:
        return None
    if getattr(current_user, "forced_pwd_reset", False):
        target = url_for("users.auth.forced_pwd_reset")
        message = "Salasana on vaihdettava ennen palvelun käyttöä."
    elif getattr(current_user, "forced_identity_change", False):
        target = url_for("users.auth.forced_identity_change")
        message = "Käyttäjänimi ja näyttönimi on vaihdettava ennen palvelun käyttöä."
    else:
        return None

    allowed_endpoints = {
        "static",
        "users.auth.forced_identity_change",
        "users.auth.forced_pwd_reset",
        "users.auth.logout",
        # The React pages of this flow read the header session, their notices and,
        # on the identity page, whether a username is free.
        "public_session_summary",
        "get_flash_message_messages",
        "users.auth.api_username_free",
    }
    if request.endpoint in allowed_endpoints:
        return None

    if request.path.startswith("/api/") or request.path.startswith("/users/auth/api/"):
        return jsonify({
            "status": "error",
            "message": message,
            "redirect": target,
        }), 428
    return redirect(target)


def _fresh_user_doc():
    return _get_mongo().users.find_one({"_id": current_user._id}) or {}


def _notify_admin(subject, body, to=None):
    to = to or ["emilia@mielenosoitukset.fi"]
    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = Config.MAIL_DEFAULT_SENDER
        msg["To"] = ", ".join(to)
        with smtplib.SMTP(Config.MAIL_SERVER, Config.MAIL_PORT) as server:
            if Config.MAIL_USE_TLS:
                server.starttls()
            if Config.MAIL_USERNAME and Config.MAIL_PASSWORD:
                server.login(Config.MAIL_USERNAME, Config.MAIL_PASSWORD)
            server.sendmail(Config.MAIL_DEFAULT_SENDER, to, msg.as_string())
    except Exception:
        current_app.logger.exception("Failed to send admin email")

def log_login_attempt(username, success, ip, user_agent=None, reason=None, user_id=None):
    """
    Logs a login attempt to MongoDB.

    Parameters
    ----------
    username : str
    success : bool
    ip : str
    user_agent : str, optional
    reason : str, optional
    user_id : ObjectId, optional
    """
    # If login was successful, update the user's last login
    if success:
        try:
            user_query = {"username": username}
            if user_id:
                user_query["_id"] = ObjectId(user_id)
            user = mongo.users.find_one(user_query)
            if user:
                mongo.users.update_one(
                    {"_id": ObjectId(user["_id"])},
                    {"$set": {"last_login": utcnow()}}
                )
                
        except Exception as e:
            # Optional: log the exception somewhere
            print(f"Failed to update last login: {e}")
            
    login_logs.insert_one({
        "username": username,
        "user_id": ObjectId(user_id) if user_id else None,
        "success": success,
        "ip": ip,
        "user_agent": user_agent,
        "reason": reason,
        "timestamp": utcnow(),
    })


def verify_emailer(email, username):
    """

    Parameters
    ----------
    email :
        param username:
    username :


    Returns
    -------


    """
    token = generate_confirmation_token(email)
    confirmation_url = mail_url_for("users.auth.confirm_email", token=token)
    email_sender.queue_email(
        template_name="registration_confirmation_email.html",
        subject=email_subject("Vahvista rekisteröitymisesi"),
        recipients=[email],
        context={"confirmation_url": confirmation_url, "user_name": username},
    )


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """ """
    if request.method == "POST":
        username = normalize_username(request.form.get("username"))
        password = request.form.get("password")
        email = normalize_email(request.form.get("email"))

        username_valid, username_error = validate_username(username)
        if not username_valid:
            flash_message(username_error, "error")
            return redirect(url_for("users.auth.register"))

        password_is_strong = False
        if password:
            password_is_strong, _password_error = is_strong_password(
                password,
                username,
                email,
            )
        if not password_is_strong:
            flash_message(
                "Virheellinen salasana.",
                "error",
            )
            return redirect(url_for("users.auth.register"))

        if not valid_email(email):
            flash_message("Virheellinen sähköpostiosoite.", "error")
            return redirect(url_for("users.auth.register"))

        if _username_exists(username):
            flash_message("Käyttäjänimi on jo käytössä.", "warning")
            return redirect(url_for("users.auth.register"))

        mongo = _get_mongo()
        if _find_user_by_email(email):
            flash_message(
                "Sähköpostiosoite on jo rekisteröity. Kirjaudu sisään sen sijaan.",
                "warning",
            )
            return redirect(url_for("users.auth.login"))

        user_data = User.create_user(username, password, email)

        claim = session.get("org_invite_claim")
        invited_org = invitation = None
        if claim and invite_tokens.enabled():
            invited_org, invitation = invite_tokens.find_invitation(
                mongo, claim.get("organization_id"), claim.get("token")
            )
            if not invitation:
                session.pop("org_invite_claim", None)
                flash_message("Kutsu on vanhentunut tai se on jo käytetty.", "error")
                return redirect(url_for("users.auth.register"))
            if normalize_email(invitation["email"]) != email:
                # The link belongs to one address; no account or membership is made for another.
                flash_message("Kutsu on lähetetty toiselle sähköpostiosoitteelle. Käytä osoitetta %(email)s.", "error", email=normalize_email(invitation["email"]))
                return redirect(url_for("users.auth.register"))
            if not invite_tokens.spend_invitation(mongo, invited_org["_id"], invitation):
                session.pop("org_invite_claim", None)
                flash_message("Kutsu on vanhentunut tai se on jo käytetty.", "error")
                return redirect(url_for("users.auth.register"))
            # The link reached this address, so it is confirmed.
            user_data["confirmed"] = True

        try:
            inserted = mongo.users.insert_one(user_data)
        except DuplicateKeyError:
            if invitation:
                invite_tokens.restore_invitation(mongo, invited_org["_id"], invitation)
            flash_message("Käyttäjänimi tai sähköpostiosoite on jo käytössä.", "warning")
            return redirect(url_for("users.auth.register"))

        if invitation:
            session.pop("org_invite_claim", None)
            from mielenosoitukset_fi.utils.classes import Organization
            from mielenosoitukset_fi.utils.invitations import invited_role

            try:
                # The membership role comes from the invitation; org_admin follows from it, never from the invite itself.
                Organization.from_dict(invited_org).add_member(
                    inserted.inserted_id, role=invited_role(invitation), permissions=[]
                )
            except Exception:
                current_app.logger.exception("Kutsun jäsenyyden luonti epäonnistui")
                invite_tokens.restore_invitation(mongo, invited_org["_id"], invitation)
                flash_message("Tili luotiin, mutta organisaatioon liittyminen ei onnistunut. Kutsu on yhä voimassa: kirjaudu sisään ja avaa kutsu uudelleen.", "error")
                return redirect(url_for("users.auth.login"))
            flash_message("Tili luotu ja liityit organisaatioon %(organization)s. Kirjaudu sisään.", "success", organization=invited_org.get("name", ""))
            return redirect(url_for("users.auth.login"))

        try:
            verify_emailer(email, username)
            flash_message(
                "Rekisteröinti onnistui! Tarkista sähköpostisi vahvistaaksesi tilisi.",
                "info",
            )
        except Exception as e:
            current_app.logger.exception("Virhe vahvistusviestin lähettämisessä")
            flash_message("Virhe vahvistusviestin lähettämisessä.", "error")

        # Keep the address across the redirect to the next-steps page.
        session["registration_email"] = email
        return redirect(url_for("users.auth.register_next_steps"))

    return render_template("users/auth/register.html")


@auth_bp.route("/register/next_steps")
def register_next_steps():
    email = session.get("registration_email", "")
    return render_template(
        "users/auth/register_next_steps.html",
        email=email,
        email_found=bool(email),
    )


def _registration_state():
    """The address this browser just registered with, and whether it is confirmed yet."""
    email = session.get("registration_email") or ""
    if not isinstance(email, str) or not email:
        return None, False
    try:
        user_doc = _find_user_by_email(email)
        return email, bool(user_doc and User.from_db(user_doc).confirmed)
    except Exception:
        current_app.logger.exception("Could not read the registration state")
        return email, False


@auth_bp.route("/api/register/status", methods=["GET"])
def register_status():
    """Answer the React next-steps page from this browser's own session, never for any address."""
    email, verified = _registration_state()
    return jsonify({"email": email, "verified": verified}), 200, {"Cache-Control": "no-store"}


# ------------------------
# Generate a new API token
# ------------------------
@auth_bp.route("/api_token", methods=["POST"])
@login_required
def generate_api_token():
    data = request.get_json() or {}
    token_type = data.get("type", "short")
    requested_scopes = data.get("scopes", ["read"])
    if (
        not isinstance(requested_scopes, list)
        or not all(isinstance(scope, str) for scope in requested_scopes)
    ):
        return jsonify({
            "status": "error",
            "error": _("Tokenin käyttöoikeuksien pitää olla merkkijonolista."),
        }), 400
    scopes = list(dict.fromkeys(requested_scopes))

    # Require admin approval for API token usage
    user_doc = _fresh_user_doc()
    if not user_doc.get("api_tokens_enabled", False):
        return jsonify({
            "status": "error",
            "error": _(
                "API-tokenien käyttö on lukittu. Pyydä käyttöoikeutta ylläpidolta."
            )
        }), 403

    unsupported_scopes = set(scopes) - SUPPORTED_SCOPES
    if unsupported_scopes:
        return jsonify({
            "status": "error",
            "error": _("Tuntemattomat token-oikeudet: %(scopes)s") % {
                "scopes": ", ".join(sorted(unsupported_scopes))
            },
        }), 400

    requested_privileged_scopes = set(scopes) & PRIVILEGED_SCOPES
    can_issue_privileged_scopes = current_user.has_full_permissions()
    if requested_privileged_scopes and not can_issue_privileged_scopes:
        token_usage_logs_collection().insert_one({
            "user_id": current_user._id,
            "username": current_user.username,
            "action": "attempted privileged scope request",
            "requested_scopes": data.get("scopes", []),
            "denied_scopes": sorted(requested_privileged_scopes),
            "ip_address": get_client_ip(),
            "timestamp": datetime.now()
        })
        return jsonify({
            "status": "error",
            "error": _(
                "Etuoikeutetut token-oikeudet vaativat globaalin ylläpitäjän."
            ),
        }), 403

    # Privileged scopes are destructive — require a recent step-up.
    if requested_privileged_scopes and not is_elevated():
        return jsonify({
            "status": "error",
            "error": "step_up_required",
            "message": _(
                "Vahvista henkilöllisyytesi uudelleen ennen etuoikeutettujen avainten luontia."
            ),
        }), 403

    try:
        token, expires_at = create_token(
            user_id=current_user._id,
            token_type=token_type,
            scopes=scopes,
            category="user",
        )
        return jsonify({
            "status": "success",
            "token": token,          # raw token (showed only once)
            "expires_at": expires_at.isoformat(),
            "scopes": scopes,
            "type": token_type
        })
    except ValueError:
        current_app.logger.warning(
            "Rejected API token creation for user %s", current_user.id
        )
        return jsonify({
            "status": "error",
            "error": _("Tokenia ei voitu luoda annetuilla tiedoilla."),
        }), 400
    

# ------------------------
# List all tokens for user
# ------------------------
@auth_bp.route("/api_tokens/list")
@login_required
def list_tokens():
    tokens = list(tokens_collection().find({"user_id": current_user._id}))
    # We never send hashed token back
    token_list = []
    for t in tokens:
        token_list.append({
            "_id": str(t["_id"]),
            "type": t["type"],
            "scopes": t.get("scopes", []),
            "expires_at": t.get("expires_at").isoformat() if t.get("expires_at") else None,
        })
    return jsonify({"status": "success", "tokens": token_list})

# ------------------------
# Revoke a token
# ------------------------
@auth_bp.route("/api_tokens/revoke", methods=["POST"])
@login_required
def revoke_token():
    data = request.get_json() or {}
    token_id = data.get("token_id")
    if not token_id:
        return jsonify({
            "status": "error",
            "message": _("Peruutettavan tokenin tunniste puuttuu."),
        }), 400

    try:
        token_object_id = ObjectId(token_id)
    except Exception:
        return jsonify({
            "status": "error",
            "message": _("Tokenin tunniste on virheellinen."),
        }), 400

    result = tokens_collection().delete_one({
        "_id": token_object_id,
        "user_id": current_user._id,
    })
    if result.deleted_count == 1:
        return jsonify({
            "status": "success",
            "message": _("Token peruttu."),
        })
    return jsonify({
        "status": "error",
        "message": _("Tokenia ei löytynyt."),
    }), 404


# ------------------------
# API token access status + request
# ------------------------
@auth_bp.route("/api_tokens/status", methods=["GET"])
@login_required
def api_token_status():
    user_doc = _fresh_user_doc()
    approved = bool(user_doc.get("api_tokens_enabled", False))
    requested = bool(user_doc.get("api_token_request", None))
    return jsonify({
        "status": "success",
        "approved": approved,
        "requested": requested,
        "requested_at": user_doc.get("api_token_request", None),
    })


@auth_bp.route("/api_tokens/request_access", methods=["POST"])
@login_required
def request_api_token_access():
    user_doc = _fresh_user_doc()
    if user_doc.get("api_tokens_enabled", False):
        return jsonify({"status": "success", "message": _("Käyttöoikeus on jo hyväksytty.")})

    if user_doc.get("api_token_request", None):
        return jsonify({"status": "success", "message": _("Pyyntö on jo lähetetty.")})

    reason = (request.get_json() or {}).get("reason") or ""
    reason = reason.strip()
    timestamp = utcnow().isoformat()
    try:
        mongo.users.update_one(
            {"_id": current_user._id},
            {"$set": {"api_token_request": timestamp, "api_token_request_reason": reason}},
        )
        token_access_requests.insert_one({
            "user_id": current_user._id,
            "username": current_user.username,
            "requested_at": timestamp,
            "status": "pending",
            "reason": reason,
        })
        try:
            from mielenosoitukset_fi.utils import developer_requests
            created = token_access_requests.find_one({"user_id": current_user._id, "status": "pending"}, sort=[("_id", -1)])
            if created:
                developer_requests.ensure_case(mongo, "access", created)
        except Exception:
            current_app.logger.exception("Failed to open case for API token request")
        _notify_admin(
            "API token -käyttöoikeuspyyntö",
            f"Käyttäjä {current_user.username} pyytää API-avainten käyttöönottoa.\nAika: {timestamp}\nPerustelu: {reason}",
        )
    except Exception as e:
        current_app.logger.exception("Failed to record API token request")
        return jsonify({"status": "error", "message": _("Pyynnön lähettäminen epäonnistui.")}), 500

    return jsonify({
        "status": "success",
        "message": _("Pyyntö lähetetty. Ylläpitäjän täytyy hyväksyä API-avainten käyttö tililläsi."),
        "requested_at": timestamp
    })

@auth_bp.route("/ui/tokens")
@login_required
def tokens_ui():
    return render_template("users/auth/token_ui.html")

@auth_bp.route("/api/username_free", methods=["GET"])
def api_username_free():
    username = normalize_username(request.args.get("username"))
    username_valid, username_error = validate_username(username)
    if not username_valid:
        return jsonify({"available": False, "error": username_error}), 400

    is_taken = _username_exists(username)
    return jsonify({"available": not is_taken})

@auth_bp.route("/confirm_email/<token>")
def confirm_email(token):
    """

    Parameters
    ----------
    token :


    Returns
    -------


    """
    email = verify_confirmation_token(token)
    if email:
        session.pop("registration_email", None)
        user = _find_user_by_email(email)
        if user:
            mongo.users.update_one({"_id": user["_id"]}, {"$set": {"confirmed": True}})
            flash_message(
                "Sähköpostiosoitteesi on vahvistettu. Voit nyt kirjautua sisään.",
                "info",
            )
        else:
            flash_message("Käyttäjää ei löytynyt.", "error")
    else:
        flash_message("Vahvistuslinkki on virheellinen tai vanhentunut.", "warning")

    return redirect(url_for("users.auth.login"))


@auth_bp.route("/resend_confirmation", methods=["POST"])
def resend_confirmation():
    email_or_username = (request.form.get("email_or_username") or "").strip()
    
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        # AJAX request
        if not email_or_username:
            return jsonify(
                {
                    "status": "error",
                    "message": _("Syötä sähköposti tai käyttäjänimi."),
                }
            ), 400

        user_doc = (
            _find_user_by_email(email_or_username)
            if "@" in email_or_username
            else _find_user_by_username(email_or_username)
        )

        if user_doc:
            user = User.from_db(user_doc)
            if not user.confirmed and _resend_confirmation_allowed(user.id):
                try:
                    verify_emailer(user.email, user.username)
                except Exception:
                    current_app.logger.exception(
                        "Failed to resend confirmation for user %s", user.id
                    )
                    return jsonify(
                        {
                            "status": "error",
                            "message": _("Vahvistusviestin lähetys epäonnistui."),
                        }
                    ), 500

        return jsonify({
            "status": "success",
            "message": _(
                "Jos tili on olemassa ja sähköposti on vahvistamatta, lähetimme uuden vahvistuslinkin."
            )
        })
    # Non-AJAX request
    if not email_or_username:
        flash_message("Syötä sähköposti tai käyttäjänimi.", "warning")
        return redirect(url_for("users.auth.login"))

    user_doc = (
        _find_user_by_email(email_or_username)
        if "@" in email_or_username
        else _find_user_by_username(email_or_username)
    )

    if user_doc:
        user = User.from_db(user_doc)
        if not user.confirmed and _resend_confirmation_allowed(user.id):
            try:
                verify_emailer(user.email, user.username)
            except Exception:
                current_app.logger.exception(
                    "Failed to resend confirmation for user %s", user.id
                )
                flash_message("Vahvistusviestin lähetys epäonnistui.", "error")
                return redirect(url_for("users.auth.login"))

    flash_message(
        "Jos tili on olemassa ja sähköposti on vahvistamatta, lähetimme uuden vahvistuslinkin.",
        "info",
    )
    return redirect(url_for("users.auth.login"))


@auth_bp.route("/check_email_verified", methods=["POST"])
def check_email_verified():
    """
    Check if the user's email is verified.

    Returns
    -------
    dict
        A dictionary indicating whether the email is verified.
    """
    # Only this browser's own registration is answered, so the endpoint cannot tell
    # anyone whether some other address has a confirmed account.
    body = request.get_json(silent=True)
    asked = body.get("email") if isinstance(body, dict) else None
    email, verified = _registration_state()
    if not email or not isinstance(asked, str) or asked.strip().lower() != email.strip().lower():
        return jsonify({"verified": False}), 200, {"Cache-Control": "no-store"}
    return jsonify({"verified": verified}), 200, {"Cache-Control": "no-store"}

@auth_bp.route("/2fa_check", methods=["POST"])
def mfa_check():
    """
    Check if the user has MFA enabled and if the provided credentials are valid.

    Returns
    -------
    dict
        A dictionary containing the MFA status and validity of the credentials.
    """

    try:
        _clear_pending_mfa_login()
        username = normalize_username(request.form.get("username"))
        user_ip = get_client_ip()
        user_agent = request.headers.get("User-Agent", "")
        if _login_throttled(username, user_ip):
            log_login_attempt(username, False, user_ip, user_agent=user_agent, reason="Rate limited")
            return jsonify({"enabled": False, "valid": False, "throttled": True}), 429
        user_doc = _find_user_by_username(username)
        if not user_doc:
            _record_login_failure(username, user_ip)
            log_login_attempt(username, False, user_ip, user_agent=user_agent, reason="User not found")
            return jsonify({"enabled": False, "valid": False})
        user = User.from_db(user_doc)
        if not user.check_password(request.form.get("password")):
            _record_login_failure(username, user_ip)
            log_login_attempt(username, False, user_ip, user_agent=user_agent,
                              reason="Invalid password", user_id=user.id)
            return jsonify({"enabled": False, "valid": False})

        if not user.is_active:
            return jsonify({"enabled": False, "valid": False})

        if not user.confirmed:
            try:
                verify_emailer(user.email, user.username)
            except Exception:
                pass
            return jsonify({"enabled": False, "valid": False, "unverified": True})

        if user.held_role == "god":
            return jsonify({"enabled": False, "valid": True})
        if user.mfa_enabled:
            _set_pending_mfa_login(user)
        else:
            _clear_pending_mfa_login()

        answer = {"enabled": user.mfa_enabled, "valid": True}
        if user.mfa_enabled:
            # Only after the password check: whether this account may ask for an SMS code.
            # Present only when true, so the answer keeps its old shape for everyone else.
            if sms_gateway.login_codes_enabled() and sms_gateway.code_login_allowed(user_doc):
                answer["sms_available"] = True
        return jsonify(answer)

    except Exception as e:
        return jsonify({"enabled": False, "valid": False})

from urllib.parse import unquote, urlparse


_POST_LOGIN_PAGES_UNDER_API = frozenset({"/api/admin/mcp/oauth/authorize"})


def _normalize_post_login_target(target: str | None) -> str:
    # Require an unambiguous origin-relative URL. Do not repair backslashes or
    # controls: browsers and URL parsers can interpret those differently.
    if (not isinstance(target, str) or not target.startswith("/")
            or target.startswith("//") or "\\" in target
            or re.search(r"[\x00-\x1f\x7f]", target)):
        return url_for("index")

    candidate = target
    parsed = urlparse(candidate)
    if parsed.netloc or parsed.scheme:
        return url_for("index")

    # Compare effective paths, not queries/fragments or encoded dot/slash
    # spelling, while retaining the original valid URL for the redirect.
    decoded_path = unquote(parsed.path)
    if decoded_path.startswith("//"):
        return url_for("index")
    path = posixpath.normpath(decoded_path)
    if path == url_for("users.auth.login").rstrip("/"):
        return url_for("index")

    # Post-login redirects should land on human-facing pages, not raw APIs.
    # The MCP OAuth consent page lives under /api/ but is an HTML page that
    # sends signed-out admins here first. Match the raw path exactly so no
    # encoded or dot-segment spelling can reach another /api/ URL.
    if parsed.path.rstrip("/") in _POST_LOGIN_PAGES_UNDER_API:
        return candidate
    if path in {"/api", "/users/auth/api"} or path.startswith(("/api/", "/users/auth/api/")):
        return url_for("index")

    return candidate


def _check(safe_next_page, request):
    
    # Check if this is a popup login request
    if request.args.get("popup") == "1":
        # Jinja tojson escapes both JavaScript strings and HTML script endings.
        return render_template("users/auth/_popup_complete.html", next_url=safe_next_page), True
    
    else:
        return None, False

def _is_cross_site_post():
    """True when the request headers name another site as the sender.

    Requests with neither header (scripts, apps) pass.
    """
    fetch_site = request.headers.get("Sec-Fetch-Site")
    if fetch_site:
        return fetch_site == "cross-site"
    origin = request.headers.get("Origin")
    return bool(origin) and urlsplit(origin).netloc != request.host


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Verify password or pending MFA proof, then establish the login session."""
    if request.method == "POST" and request.is_json:
        from mielenosoitukset_fi.users.god_auth import handle_action
        response = current_app.make_response(handle_action(_get_mongo(), request.get_json(silent=True)))
        response.headers["Cache-Control"] = "no-store"
        return response
    # The sign-in form is posted from this site; the JSON actions above check that themselves.
    if request.method == "POST" and _is_cross_site_post():
        abort(403)
    # A GET starts a new sign-in, so only its own ``next`` counts; an older
    # stored target must not leak into it. A POST may fall back to the target
    # saved when its login page was shown (only the legacy Flask page stores
    # one; the React page always posts an explicit ``next``).
    next_page = request.args.get("next")
    if not next_page and request.method == "POST":
        next_page = session.get("next_page")
    next_page = next_page or ""
    safe_next_page = _normalize_post_login_target(next_page)

    # Save the safe next page to session in case of POST failures
    session["next_page"] = safe_next_page
    session.modified = True
    
    if current_user.is_authenticated:
        return redirect(safe_next_page)

    if request.method == "POST":
        username = normalize_username(request.form.get("username"))
        password = request.form.get("password")
        mfa_code = (request.form.get("2fa_code") or request.form.get("token") or "").strip()
        mfa_credential_version = None

        user_ip = get_client_ip()
        user_agent = request.headers.get("User-Agent", "")

        # JavaScript-assisted MFA posts only the one-time code. The password was
        # already verified by /2fa_check and is never copied into the DOM.
        if mfa_code and not username and not password:
            user = _get_pending_mfa_user()
            if not user:
                flash_message(
                    "Kirjautumisvahvistus on vanhentunut. Syötä käyttäjänimi ja salasana uudelleen.",
                    "warning",
                )
                return redirect(url_for("users.auth.login", next=safe_next_page))

            username = user.username
            if _login_throttled(username, user_ip):
                flash_message("Liian monta epäonnistunutta yritystä. Yritä myöhemmin uudelleen.", "error")
                return redirect(url_for("users.auth.login", next=safe_next_page))
            if not (UserMFA(user._id).verify_token(mfa_code)
                    or sms_gateway.verify_login_code(_get_mongo(), _get_mongo().users.find_one({"_id": user._id}), mfa_code)):
                log_login_attempt(
                    username,
                    success=False,
                    ip=user_ip,
                    user_agent=user_agent,
                    reason="MFA failed",
                    user_id=user._id,
                )
                _record_login_failure(username, user_ip)
                flash_message("Väärä MFA-koodi.", "error")
                # mfa=1 only tells the page to show the code step again; the
                # server-held proof decides whether a code is still accepted.
                return redirect(url_for("users.auth.login", next=safe_next_page, mfa=1))
            user = _consume_pending_mfa_login(user)
            if not user:
                _clear_pending_mfa_login()
                flash_message("Anna sekä käyttäjänimi että salasana.", "warning")
                return redirect(url_for("users.auth.login", next=safe_next_page))
            mfa_credential_version = _pending_mfa_digest(user.password_hash)
        else:
            if not username or not password:
                flash_message("Anna sekä käyttäjänimi että salasana.", "warning")
                return redirect(url_for("users.auth.login", next=safe_next_page))

            if _login_throttled(username, user_ip):
                flash_message(LOGIN_THROTTLED_MESSAGE, "error")
                log_login_attempt(username, False, user_ip, user_agent=user_agent, reason="Rate limited")
                return redirect(url_for("users.auth.login", next=safe_next_page))

            user_doc = _find_user_by_username(username)
            if not user_doc:
                _record_login_failure(username, user_ip)
                flash_message(f"Käyttäjänimellä '{username}' ei löytynyt käyttäjiä.", "error")
                log_login_attempt(username, False, user_ip, user_agent=user_agent, reason="User not found")
                return redirect(url_for("users.auth.login", next=safe_next_page))

            user = User.from_db(user_doc)
            if user.held_role == "god":
                _clear_pending_mfa_login()
                return redirect("/auth/god")
            if not user.check_password(password):
                _record_login_failure(username, user_ip)
                flash_message("Käyttäjänimi tai salasana on väärin.", "error")
                log_login_attempt(username, False, user_ip, user_agent=user_agent, reason="Invalid password", user_id=user.id)
                return redirect(url_for("users.auth.login", next=safe_next_page))

            if not user.is_active:
                flash_message("Käyttäjätili ei ole käytössä. Ota yhteyttä ylläpitoon.", "error")
                log_login_attempt(
                    username, False, user_ip, user_agent=user_agent,
                    reason="Account disabled", user_id=user.id,
                )
                return redirect(url_for("users.auth.login", next=safe_next_page))

            if not user.confirmed:
                flash_message(
                    "Kirjautuminen estetty: vahvista sähköpostiosoitteesi ennen kirjautumista. "
                    "Tarkista sähköpostisi ja avaa vahvistuslinkki (lähetimme uuden linkin).",
                    "warning",
                )
                verify_emailer(user.email, username)
                log_login_attempt(username, False, user_ip, user_agent=user_agent, reason="Email not verified", user_id=user.id)
                return redirect(url_for("users.auth.login", next=safe_next_page))

            # Keep direct/no-JavaScript login compatible: credentials and an MFA
            # code may still be submitted together in a single request.
            if user.mfa_enabled and not mfa_code:
                _clear_pending_mfa_login()
                _set_pending_mfa_login(user)
                return redirect(url_for("users.auth.login", next=safe_next_page, mfa=1))
            if user.mfa_enabled and not meow(user):
                _record_login_failure(username, user_ip)
                log_login_attempt(username, success=False, ip=user_ip, user_agent=user_agent, reason="MFA failed", user_id=user._id)
                return redirect(url_for("users.auth.login", next=safe_next_page))
            if user.mfa_enabled:
                mfa_credential_version = _pending_mfa_digest(user.password_hash)

        _clear_pending_mfa_login()

        if mfa_credential_version is not None:
            current = _get_mongo().users.find_one({
                "_id": user._id, "password_hash": user.password_hash,
            })
            if not current:
                flash_message("Anna sekä käyttäjänimi että salasana.", "warning")
                return redirect(url_for("users.auth.login", next=safe_next_page))
            user = User.from_db(current)
        # A legacy pending MFA proof must never bypass god's ordered flow.
        if user.held_role == "god":
            return redirect("/auth/god")
        # Everything good, log the user in
        login_user(user)
        if mfa_credential_version is not None:
            # A reset after the final read must also invalidate the response
            # cookie before it can access any subsequent protected request.
            session["mfa_credential_version"] = mfa_credential_version
        session.permanent = True  # ~12h authenticated session (PERMANENT_SESSION_LIFETIME)
        session.modified = True
        log_login_attempt(username, success=True, ip=user_ip, user_agent=user_agent, user_id=user._id)

        if user.forced_pwd_reset:
            # somehow lets keep the redirect page
            session["next_page"] = safe_next_page
            return redirect(url_for("users.auth.forced_pwd_reset"))

        if user.forced_identity_change:
            session["next_page"] = safe_next_page
            return redirect(url_for("users.auth.forced_identity_change"))

        # Clear the stored next_page so it won't persist forever
        if "next_page" in session:
            session.pop("next_page")
            session.modified = True

        from mielenosoitukset_fi.access_review_reply_bp import login_destination
        safe_next_page = login_destination(safe_next_page)
        __, b = _check(safe_next_page, request)
        if b:
            return __, 200

        if safe_next_page == url_for("users.profile.api_friends_list"):
            safe_next_page = url_for("users.profile.profile")

        # Redirect to the safe next page
        return redirect(safe_next_page)

    # GET request just renders login page
    return render_template(
        "users/auth/login.html",
        next=safe_next_page,
        pending_mfa=isinstance(session.get(MFA_PENDING_LOGIN_KEY), str),
    )
from datetime import datetime

@auth_bp.route("/forced_pwd_reset/", methods=["GET", "POST"])
@login_required
def forced_pwd_reset():
    # This form changes the password without the current one, so it is only for
    # accounts an administrator flagged; anyone else uses the settings page.
    if not getattr(current_user, "forced_pwd_reset", False):
        return redirect(url_for("users.auth.settings"))
    ip = get_client_ip()
    user_agent = request.headers.get("User-Agent", "")

    log_entry = {
        "user_id": str(current_user.id),
        "datetime": utcnow(),
        "ip": ip,
        "user_agent": user_agent,
        "visit": True,
        "changed": False,
        "error": None,
        "method": "forced_reset"
    }

    if request.method == "POST":
        new_password = request.form.get("new_password")
        confirm_password = request.form.get("confirm_password")

        if not new_password or not confirm_password:
            log_entry["error"] = "Password or confirmation missing"
            mongo.password_changes.insert_one(log_entry)
            flash_message("Anna uusi salasana ja vahvista se.", "warning")
            return redirect(url_for("users.auth.forced_pwd_reset"))

        if new_password != confirm_password:
            log_entry["error"] = "Passwords do not match"
            mongo.password_changes.insert_one(log_entry)
            flash_message("Salasanat eivät täsmää.", "error")
            return redirect(url_for("users.auth.forced_pwd_reset"))

        password_is_strong, _password_error = is_strong_password(
            new_password,
            username=current_user.username,
            email=current_user.email,
        )
        if not password_is_strong:
            log_entry["error"] = "Password does not meet requirements"
            mongo.password_changes.insert_one(log_entry)
            flash_message("Salasana ei täytä vaatimuksia.", "warning")
            return redirect(url_for("users.auth.forced_pwd_reset"))

        try:
            current_user._change_password(new_password)
            log_entry["changed"] = True
            current_user.forced_pwd_reset = False
            current_user.save()
            if reset_invalidation_enabled():
                _end_other_sessions()
            mongo.password_changes.insert_one(log_entry)
            flash_message("Salasana on vaihdettu onnistuneesti.", "success")
        except Exception as e:
            log_entry["error"] = f"Password change failed: {e}"
            mongo.password_changes.insert_one(log_entry)
            current_app.logger.exception("Salasanan vaihto epäonnistui")
            flash_message("Salasanan vaihto epäonnistui.", "error")
            return redirect(url_for("users.auth.forced_pwd_reset"))

        if getattr(current_user, "forced_identity_change", False):
            return redirect(url_for("users.auth.forced_identity_change"))

        # ✅ Get safe next page from session, fallback to profile
        safe_next_page = session.pop("next_page", None) or url_for("users.profile.profile")
        
        # Optional: double-check _check()
        from mielenosoitukset_fi.access_review_reply_bp import login_destination
        safe_next_page = login_destination(safe_next_page)
        __, b = _check(safe_next_page, request)
        if b:
            return __, 200

        if safe_next_page == url_for("users.profile.api_friends_list"):
            safe_next_page = url_for("users.profile.profile")

        return redirect(safe_next_page)

    # log GET visit
    mongo.password_changes.insert_one(log_entry)
    return render_template("users/auth/forced_pwd_reset.html")


@auth_bp.route("/forced_identity_change/", methods=["GET", "POST"])
@login_required
def forced_identity_change():
    """Require a flagged user to choose a unique, non-reserved public identity."""
    if not getattr(current_user, "forced_identity_change", False):
        return redirect(url_for("users.auth.settings"))

    if request.method == "POST":
        username = normalize_username(request.form.get("username"))
        displayname = (request.form.get("displayname") or "").strip()
        username_valid, username_error = validate_username(username)

        if not username_valid:
            flash_message(username_error, "error")
            return redirect(url_for("users.auth.forced_identity_change"))
        if is_reserved_identity_name(username) or is_reserved_identity_name(displayname):
            flash_message("Admin-nimitys on varattu palvelun sisäiseen käyttöön.", "error")
            return redirect(url_for("users.auth.forced_identity_change"))
        if len(displayname) < 2 or len(displayname) > 80:
            flash_message("Näyttönimen tulee olla 2–80 merkkiä pitkä.", "error")
            return redirect(url_for("users.auth.forced_identity_change"))
        if username == normalize_username(current_user.username) or displayname == (current_user.displayname or "").strip():
            flash_message("Valitse sekä uusi käyttäjänimi että uusi näyttönimi.", "error")
            return redirect(url_for("users.auth.forced_identity_change"))
        if _username_taken_by_other(username, current_user._id):
            flash_message("Käyttäjänimi on jo käytössä.", "error")
            return redirect(url_for("users.auth.forced_identity_change"))

        users = _get_mongo().users
        update_result = users.update_one(
            {"_id": current_user._id, "forced_identity_change": True},
            {
                "$set": {
                    "username": username,
                    "username_canonical": username,
                    "displayname": displayname,
                    "forced_identity_change": False,
                },
                "$unset": {
                    "forced_identity_change_reason": "",
                    "forced_identity_change_at": "",
                },
            },
        )
        if update_result.matched_count != 1:
            flash_message("Nimien vaihtaminen epäonnistui. Yritä uudelleen.", "error")
            return redirect(url_for("users.auth.forced_identity_change"))

        mongo.user_settings.update_one(
            {"user_id": current_user._id},
            {"$set": {"display_name": displayname}},
            upsert=True,
        )
        current_user.username = username
        current_user.displayname = displayname
        current_user.forced_identity_change = False

        try:
            email_sender.queue_email(
                template_name="auth/settings_changed.html",
                subject=email_subject("Käyttäjätilisi tunnistetiedot on päivitetty"),
                recipients=[current_user.email],
                context={
                    "changed_fields": {
                        "username": {"old": "väliaikainen tunnus", "new": username},
                        "display_name": {"old": "väliaikainen nimi", "new": displayname},
                    },
                    "user_name": displayname,
                },
            )
        except Exception:
            current_app.logger.exception("Failed to queue identity-change confirmation")

        flash_message("Käyttäjänimi ja näyttönimi on vaihdettu onnistuneesti.", "success")
        from mielenosoitukset_fi.access_review_reply_bp import login_destination
        return redirect(login_destination(session.pop("next_page", None) or url_for("users.profile.profile")))

    return render_template("users/auth/forced_identity_change.html", user=current_user)



def meow(user):
    token = request.form.get("2fa_code")
    if not token:
        flash_message("Anna MFA-koodi.", "warning")
        return False

    if not UserMFA(user._id).verify_token(token):
        flash_message("Väärä MFA-koodi.", "error")
        return False

    return True


@auth_bp.route("/sms_code", methods=["POST"])
def sms_login_code():
    """Text a one-time code for the pending MFA login (fallback for ordinary accounts).

    Needs the live password-verified proof from /2fa_check. Each call spends one of
    the proof's bounded attempts, so one login can request only a few texts. The
    answer never says why nothing was sent.
    """
    if not sms_gateway.login_codes_enabled():
        return jsonify({"sent": False}), 404
    user = _get_pending_mfa_user()
    if not user:
        return jsonify({"sent": False}), 400
    db = _get_mongo()
    sent = sms_gateway.send_login_code(db, db.users.find_one({"_id": user._id}))
    return jsonify({"sent": bool(sent)})


@auth_bp.route("/verify_mfa", methods=["GET", "POST"])
def verify_mfa():
    """Route legacy MFA links through the same pending-proof login contract."""
    return redirect(
        url_for(
            "users.auth.login",
            next=_normalize_post_login_target(request.args.get("next")),
            popup=request.args.get("popup", ""),
        ),
        code=307 if request.method == "POST" else 302,
    )

@auth_bp.route("/api/v1/settings/", methods=["POST"])
@login_required
def settings_api():
    """
    Update settings for the current user by comparing the provided data with the existing data.
    For any field that differs, update the database, send an email notification, and start a process.
    
    This now includes additional settings such as language, dark_mode, and city selections.

    Parameters
    ----------
    None

    Returns
    -------
    flask.Response
        A JSON response indicating whether settings were updated.
    """
    user = current_user
    allowed_fields = {"city", "dark_mode", "language"}
    submitted_data = request.form.to_dict()
    rejected_fields = sorted(set(submitted_data) - allowed_fields)
    if rejected_fields:
        return jsonify({
            "status": "error",
            "message": "Asetus sisältää kenttiä, joita ei voi muuttaa tällä rajapinnalla.",
            "rejected_fields": rejected_fields,
        }), 400

    user_data = {
        field: value
        for field, value in submitted_data.items()
        if field in allowed_fields
    }
    changed_fields = {}

    # Build current_user_data from attributes (use underscore field names)
    current_user_data = {
        "language": getattr(user, "language", None),
        "dark_mode": getattr(user, "dark_mode", None),
        "city": getattr(user, "city", None),
    }

    for field, new_value in user_data.items():
        current_value = current_user_data.get(field)
        if current_value is None or str(current_value) != str(new_value):
            changed_fields[field] = {"old": current_value, "new": new_value}
            setattr(user, field, new_value)

    if changed_fields:
        # Update the user's document in the database
        _get_mongo().users.update_one({"_id": user._id}, {"$set": user_data})

        # Send an email notification about the changes
        try:
            email_sender.queue_email(
                template_name="auth/settings_changed.html",
                subject=email_subject("Käyttäjäasetusten muutokset"),
                recipients=[user.email],
                context={
                    "changed_fields": changed_fields,
                    "user_name": user.displayname or user.username,
                },
            )
        except Exception as e:
            current_app.logger.exception("Virhe asetusten muutosviestin lähettämisessä")
            flash_message("Virhe asetusten muutosviestin lähettämisessä.", "error")

        # Start the process associated with the changed settings
        process_settings_change(user, changed_fields)

        return jsonify({
            "status": "success",
            "code": "settings_saved",
            "message": "Asetukset päivitetty ja ilmoitus lähetetty.",
            "changed_fields": changed_fields
        })
    else:
        return jsonify({
            "status": "success",
            "code": "settings_no_changes",
            "message": "Ei muutoksia asetuksissa."
        })


def process_settings_change(user, changed_fields):
    """
    Start the process for handling changed settings.

    Parameters
    ----------
    user : User
        The current user object.
    changed_fields : dict
        A dictionary containing the fields that were changed.
    """
    # This is a placeholder for any additional process that should be started.
    current_app.logger.info(f"User {user._id} settings changed: {changed_fields}")
    from bson import ObjectId
    for changed_field, values in changed_fields.items():
        current_app.logger.info(f" - {changed_field}: {values['old']} -> {values['new']}")
    print(changed_fields)
    if "display_name" in changed_fields:
        user.displayname = changed_fields["display_name"]["new"]
        print("Updated display name to the user object too")
        user.save()

@auth_bp.route("/api/v2/settings", methods=["GET", "POST"])
@login_required
def settings_api_v2():
    """
    Get or update general user settings (city, display_name, language, dark_mode, subscribe_newsletter)
    in a single collection 'user_settings'. MFA is handled separately in /api/v2/mfa.
    """
    user = current_user
    allowed_fields = {
        "city",
        "display_name",
        "language",
        "dark_mode",
        "subscribe_newsletter",
    }

    # Ensure user has a settings document
    sett = mongo.user_settings.find_one({"user_id": ObjectId(user._id)})
    if not sett:
        sett = {field: None for field in allowed_fields}
        sett["display_name"] = getattr(user, "displayname", user.username)
        sett["user_id"] = ObjectId(user._id)
        mongo.user_settings.insert_one(sett)

    # ---------- GET ----------
    if request.method == "GET":
        current_user_data = {field: sett.get(field) for field in allowed_fields}
        return jsonify({
            "status": "success",
            "settings": current_user_data
        })

    # ---------- POST ----------
    if request.is_json:
        user_data = request.get_json(silent=True) or {}
    else:
        user_data = request.form.to_dict()

    changed_fields = {}
    update_data = {}

    for field in allowed_fields:
        if field not in user_data:
            continue
        new_value = user_data[field]
        if field == "display_name" and is_reserved_identity_name(new_value):
            return jsonify({
                "status": "error",
                "message": "Admin-nimitys on varattu palvelun sisäiseen käyttöön.",
            }), 400
        current_value = sett.get(field)

        # try parse JSON for structured fields
        if isinstance(new_value, str):
            try:
                new_value = json.loads(new_value)
            except Exception:
                pass

        if current_value != new_value:
            changed_fields[field] = {"old": current_value, "new": new_value}
            update_data[field] = new_value
            setattr(user, field, new_value)  # update in-memory user object
            print(f"Changed {field}: {current_value} -> {new_value}")

    if changed_fields:
        mongo.user_settings.update_one(
            {"user_id": ObjectId(user._id)},
            {"$set": update_data}
        )

        # notify by email
        try:
            email_sender.queue_email(
                template_name="auth/settings_changed.html",
                subject=email_subject("Käyttäjäasetusten muutokset"),
                recipients=[user.email],
                context={
                    "changed_fields": changed_fields,
                    "user_name": getattr(user, "displayname", user.username),
                },
            )
        except Exception as e:
            current_app.logger.exception("Virhe asetusten muutosviestin lähettämisessä")
            flash_message("Virhe asetusten muutosviestin lähettämisessä.", "error")

        process_settings_change(user, changed_fields)

        return jsonify({
            "status": "success",
            "code": "settings_saved",
            "message": "Asetukset päivitetty ja ilmoitus lähetetty.",
            "changed_fields": changed_fields
        })

    return jsonify({
        "status": "success",
        "code": "settings_no_changes",
        "message": "Ei muutoksia asetuksissa."
    })

@auth_bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    """Let users activate MFA"""
    user = current_user

    

    return render_template("users/auth/settings.html", user=user)

# --- Update MFA API to handle multiple devices ---
@auth_bp.route("/api/v2/mfa", methods=["POST"])
@login_required
def mfa_setup_api():
    """
    MFA Setup API supporting multiple devices.
    Steps:
    1) request_activation: generates secret + QR, stores in pending_mfa
    2) verify_code: user submits current TOTP code, server verifies and activates
    3) done: just returns success
    """
    user = current_user
    # Only a real JSON request is read: a form or text/plain body from another site is refused.
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "Invalid request"}), 400
    step = data.get("step")

    if step == "request_activation":
        # Adding a device changes how the account signs in: ask for a fresh
        # re-authentication first, as for renaming or removing one.
        if not is_elevated():
            return step_up_required_response()
        # Step 1: generate secret for new device
        secret = PendingMFA.create(user._id)
        user_mfa = UserMFA(user._id)
        qr_code_url = user_mfa.get_qr_code_url(secret)
        qr_code_base64 = f"data:image/png;base64,{generate_qr(qr_code_url)}"
        return jsonify({
            "status": "pending",
            "qr_code": qr_code_base64,
            "secret": secret
        })

    elif step == "verify_code":
        code = data.get("code")
        secret = data.get("secret")  # which secret we are verifying
        device_name = data.get("device_name", "New device")
        if not code or not secret:
            return jsonify({"status": "error", "message": _("Vahvistuskoodi tai salainen avain puuttuu.")}), 400

        if secret not in PendingMFA.get(user._id, secret):
            return jsonify({"status": "error", "message": _("Kaksivaiheisen tunnistautumisen käyttöönotto on virheellinen tai vanhentunut.")}), 400

        mfa_token = MFAToken(secret)
        if mfa_token.verify(code):
            mongo.mfas.insert_one({
                "user_id": user._id,
                "secret": secret,
                "device_name": device_name,
                "created_at": utcnow()
            })
            PendingMFA.delete(user._id, secret)
            user.mfa_enabled = True
            user.save()
            return jsonify({"status": "success", "message": "MFA aktivoitu!"})
        else:
            return jsonify({"status": "error", "code": "wrong_code", "message": "Väärä koodi"}), 400

    elif step == "done":
        return jsonify({"status": "success", "message": "MFA flow complete"})

    else:
        return jsonify({"status": "error", "message": "Invalid step"}), 400
    
# --- MFA Status Endpoint ---
@auth_bp.route("/api/v2/mfa_status", methods=["GET"])
@login_required
def mfa_status():
    """
    Returns MFA status and list of active devices/secrets for the current user.
    """
    user = current_user
    user_mfa_records = mongo.mfas.find({"user_id": user._id})
    devices = []
    for rec in user_mfa_records:
        created_at = rec.get("created_at")
        devices.append({
            "id": str(rec["_id"]),
            "name": rec.get("device_name", "Unknown device"),
            "created_at": created_at.strftime("%Y-%m-%d %H:%M") if created_at else created_at
        })
    
    return jsonify({
        "status": "enabled" if user.mfa_enabled else "disabled",
        "devices": devices
    })


# --- MFA Device Revoke Endpoint ---
@auth_bp.route("/api/v2/mfa_device_revoke", methods=["POST"])
@login_required
@sudo_required()
def mfa_device_revoke():
    """
    Removes a specific MFA device/secret for the user.
    """
    user = current_user
    data = request.get_json(silent=True) or {}
    device_id = data.get("device_id")

    if not device_id:
        return jsonify({"status": "error", "message": _("Laitteen tunniste puuttuu.")}), 400

    try:
        device_oid = ObjectId(str(device_id))
    except Exception:
        return jsonify({"status": "error", "message": _("Virheellinen laitteen tunniste.")}), 400

    result = mongo.mfas.delete_one({"_id": device_oid, "user_id": user._id})

    if result.deleted_count == 1:
        # Check if any devices remain, else disable MFA flag
        remaining = mongo.mfas.count_documents({"user_id": user._id})
        if remaining == 0:
            user.mfa_enabled = False
            user.save()
        return jsonify({"status": "success", "message": _("Laite poistettu.")})
    else:
        return jsonify({"status": "error", "message": _("Laitetta ei löytynyt.")}), 404


# --- MFA Device Rename Endpoint ---
@auth_bp.route("/api/v2/mfa_device_rename", methods=["POST"])
@login_required
@sudo_required()
def mfa_device_rename():
    """
    Renames a specific MFA device/secret for the user.
    """
    user = current_user
    data = request.get_json(silent=True) or {}
    device_id = data.get("device_id")
    name = data.get("name")

    if not device_id:
        return jsonify({"status": "error", "message": _("Laitteen tunniste puuttuu.")}), 400
    if not isinstance(name, str) or not name.strip():
        return jsonify({"status": "error", "message": _("Anna laitteelle nimi.")}), 400
    normalized_name = name.strip()[:60]

    try:
        device_oid = ObjectId(str(device_id))
    except Exception:
        return jsonify({"status": "error", "message": _("Virheellinen laitteen tunniste.")}), 400

    result = mongo.mfas.update_one(
        {"_id": device_oid, "user_id": user._id},
        {"$set": {"device_name": normalized_name}},
    )

    if result.matched_count == 1:
        return jsonify({"status": "success", "message": _("Laite uudelleennimetty.")})
    return jsonify({"status": "error", "message": _("Laitetta ei löytynyt.")}), 404


@auth_bp.app_context_processor
def inject_logout_form_token():
    """Templates mint the sign-out form token on demand, only for a signed-in visitor."""
    def logout_form_token():
        return make_logout_token(current_user.get_id()) if current_user.is_authenticated else ""
    return {"logout_form_token": logout_form_token}


@auth_bp.route("/logout", methods=["GET", "POST"])
def logout():
    """Sign out. Only a POST that carries the form token ends the session.

    A GET never signs anyone out: links, bookmarks, prefetchers and crawlers
    land on a small confirmation page (or get an empty answer when the browser
    is only prefetching it).
    """
    if request.method == "GET":
        if is_prefetch_request(request.headers):
            return "", 204, {"Cache-Control": "no-store"}
        if not current_user.is_authenticated:
            return redirect(url_for("users.auth.login"))
        response = make_response(render_template(
            "users/logout_confirm.html", logout_token=make_logout_token(current_user.get_id())))
        response.headers["Cache-Control"] = "no-store"
        return response
    if not current_user.is_authenticated:
        return redirect(url_for("users.auth.login"))
    if not valid_logout_token(request.form.get("logout_token"), current_user.get_id()):
        # An expired or foreign token never signs anyone out; show the confirmation page with a fresh one.
        return redirect(url_for("users.auth.logout"))
    end_hallinto_login = current_app.extensions.get("hallinto_owner_logout")
    if end_hallinto_login and not end_hallinto_login(current_user.get_id()):
        # Keep the browser binding so the visitor can retry revoking it.
        return jsonify(error="temporarily_unavailable"), 503, {"Cache-Control": "no-store"}
    logout_user()
    clear_elevation()  # step-up state never outlives the session
    flash_message("Kirjauduit onnistuneesti ulos", "success")
    target = request.form.get("next")
    if target:
        # Sign back in and return, e.g. when Hallinto needs a fresh sign-in.
        return redirect(url_for("users.auth.login", next=_normalize_post_login_target(target)))
    return redirect(url_for("users.auth.login"))


@auth_bp.route("/password_reset_request", methods=["GET", "POST"])
def password_reset_request():
    """
    Handles password reset requests without revealing whether an email exists.
    """
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))

        # Always show the same response, regardless of whether the user exists
        flash_message(
            "Jos sähköpostiosoite löytyy järjestelmästämme, "
            "salasanan palautuslinkki on lähetetty siihen.", 
            "info"
        )

        user = _find_user_by_email(email)
        if user:
            token = generate_reset_token(email)
            reset_url = mail_url_for("users.auth.password_reset", token=token)
            try:
                email_sender.queue_email(
                    template_name="password_reset_email.html",
                    subject=email_subject("Salasanan palautuspyyntö"),
                    recipients=[email],
                    context={"reset_url": reset_url, "user_name": user.get("username")},
                )
            except Exception as e:
                # Fail silently — don’t reveal error details to the user
                # (optional: log the error internally)
                pass  

        return redirect(url_for("users.auth.login"))

    return render_template("users/auth/password_reset_request.html")


MAX_PROFILE_REQUEST_BYTES = 14 * 1024 * 1024


@auth_bp.route("/api/v2/user_profile", methods=["GET", "POST"])
@login_required
def user_profile():
    """
    JSON-only endpoint for user bio + profile picture updates.
    Accepts:
    {
        "bio": "new bio text",
        "profile_picture": "<base64 string of image>"   # optional
    }
    """
    user = current_user

    if request.method == "POST":
        # Request size limit: a 10 MB picture as base64 plus the bio.
        request.max_content_length = MAX_PROFILE_REQUEST_BYTES
        try:
            data = request.get_json(silent=True)
        except RequestEntityTooLarge:
            data = None
        if not isinstance(data, dict):
            return jsonify(
                {"status": "error", "message": _("Virheellinen pyyntö.")}
            ), 400

        # Update bio
        bio = data.get("bio")
        if bio is not None:
            user.bio = bio

        # Handle profile picture (base64 string)
        profile_picture_b64 = data.get("profile_picture")
        if profile_picture_b64:
            try:
                # Decode base64 -> bytes

                # Generate filename
                filename = secure_filename(f"{user.id}.png")

                # Upload to S3
                bucket_name = current_app.config.get("S3_BUCKET")
                import io

                img_bytes = base64.b64decode(profile_picture_b64, validate=True)
                img_stream = io.BytesIO(img_bytes)
             
                photo_url = upload_image_fileobj(bucket_name, img_stream, filename, "profile_pics")

                if photo_url:
                    user.profile_picture = photo_url
                else:
                    return jsonify(
                        {
                            "status": "error",
                            "message": _("Profiilikuvan tallennus epäonnistui."),
                        }
                    ), 500
            except Exception:
                current_app.logger.warning(
                    "Invalid profile image upload for user %s", user.id
                )
                return jsonify(
                    {
                        "status": "error",
                        "message": _("Profiilikuvan tiedot ovat virheelliset."),
                    }
                ), 400

        # Save changes in Mongo
        mongo.users.update_one(
            {"_id": ObjectId(user.id)},
            {
                "$set": {
                    "bio": getattr(user, "bio", None),
                    "profile_picture": getattr(user, "profile_picture", None),
                }
            },
        )

        return jsonify(
            {
                "status": "success",
                "message": _("Profiili päivitetty."),
                "data": {
                    "bio": getattr(user, "bio", None),
                    "profile_picture": getattr(user, "profile_picture", None),
                },
            }
        )

    # GET request - return user profile data
    return jsonify({
        "status": "success",
        "data": {
            "bio": getattr(user, "bio", None),
            "profile_picture": getattr(user, "profile_picture", None),
        }
    })
from datetime import datetime

def _reset_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _reset_token_spent(token: str, token_hash: str) -> bool:
    """True if the token was used. Reads hashed rows and legacy raw rows.

    A legacy raw row is rewritten to its hash when met, so raw tokens leave the
    collection as they are touched; no bulk migration is needed.
    """
    used = mongo.used_password_change_tokens
    if used.find_one({"token_hash": token_hash}):
        return True
    legacy = used.find_one({"token": token})
    if legacy:
        used.update_one(
            {"_id": legacy["_id"]},
            {"$set": {"token_hash": token_hash}, "$unset": {"token": ""}},
        )
        return True
    return False


def _end_other_sessions():
    """End every other session of the signed-in user; keep this one signed in."""
    epoch_doc = mongo.users.find_one_and_update(
        {"_id": current_user._id}, {"$inc": {"auth_epoch": 1}},
        return_document=ReturnDocument.AFTER, projection={"auth_epoch": 1},
    )
    if epoch_doc:
        session["auth_epoch"] = epoch_doc.get("auth_epoch", 0)


def _reset_link_state(token):
    """Check a reset link once, logging a refused visit. Returns (refusal, context).

    ``refusal`` is the Finnish message to flash when the link cannot be used (the
    caller sends the visitor to the reset request page); otherwise ``context``
    holds what the reset needs.
    """
    ip = get_client_ip()
    user_agent = request.headers.get("User-Agent", "")

    token_hash = _reset_token_hash(token)
    # Check if token has already been used (hashed rows, or legacy raw rows)
    if _reset_token_spent(token, token_hash):
        return "Tämä salasanan palautuslinkki on jo käytetty.", None

    email = verify_reset_token(token)

    log_entry = {
        "token_hash": token_hash,
        "email": email or None,
        "datetime": utcnow(),
        "ip": ip,
        "user_agent": user_agent,
        "visit": True,
        "changed": False,
        "error": None,
    }

    if not email:
        log_entry["error"] = "Invalid or expired token"
        mongo.password_changes.insert_one(log_entry)
        return "Salasanan palautuslinkki on virheellinen tai vanhentunut.", None

    user_doc = _find_user_by_email(email)
    if not user_doc:
        log_entry["error"] = "User not found"
        mongo.password_changes.insert_one(log_entry)
        return "Käyttäjää ei löytynyt.", None

    if reset_invalidation_enabled() and token_issued_before(
        token, user_doc.get("password_changed_at")
    ):
        log_entry["error"] = "Token issued before the last password change"
        mongo.password_changes.insert_one(log_entry)
        return "Salasanan palautuslinkki on virheellinen tai vanhentunut.", None

    return None, {"ip": ip, "user_agent": user_agent, "token_hash": token_hash, "email": email,
                  "user_doc": user_doc, "log_entry": log_entry}


@auth_bp.route("/api/password_reset/status", methods=["POST"])
def password_reset_status():
    """Answer the React reset page: may this link be used? Same checks and log as Flask's GET.

    POST with a JSON body so prefetchers and crawlers never record a visit. A refused
    link flashes the same message as before; the page then opens the request page.
    """
    if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
        return jsonify({"valid": False}), 403, {"Cache-Control": "no-store"}
    body = request.get_json(silent=True)
    token = body.get("token") if isinstance(body, dict) else None
    if not isinstance(token, str) or not token or len(token) > 2048:
        return jsonify({"valid": False}), 400, {"Cache-Control": "no-store"}
    refusal, context = _reset_link_state(token)
    if refusal:
        flash_message(refusal, "warning")
        return jsonify({"valid": False}), 200, {"Cache-Control": "no-store"}
    # Log the visit like the Flask GET did.
    mongo.password_changes.insert_one(context["log_entry"])
    return jsonify({"valid": True}), 200, {"Cache-Control": "no-store"}


@auth_bp.route("/password_reset/<token>", methods=["GET", "POST"])
def password_reset(token):
    """
    Handle password reset using a token, with full logging and single-use token enforcement.
    """
    refusal, context = _reset_link_state(token)
    if refusal:
        flash_message(refusal, "warning")
        return redirect(url_for("users.auth.password_reset_request"))
    ip, user_agent = context["ip"], context["user_agent"]
    token_hash, email = context["token_hash"], context["email"]
    user_doc, log_entry = context["user_doc"], context["log_entry"]

    user = User.from_db(user_doc)

    if request.method == "POST":
        password = request.form.get("password")
        confirm_password = request.form.get("password_confirm")

        if password != confirm_password:
            log_entry["error"] = "Passwords do not match"
            mongo.password_changes.insert_one(log_entry)
            flash_message("Salasanat eivät täsmää!", "warning")
            return redirect(url_for("users.auth.password_reset", token=token))

        password_is_strong, _password_error = is_strong_password(
            password,
            username=user.username,
            email=email,
        )
        if not password_is_strong:
            log_entry["error"] = "Password does not meet requirements"
            mongo.password_changes.insert_one(log_entry)
            flash_message("Salasana ei täytä vaatimuksia.", "warning")
            return redirect(url_for("users.auth.password_reset", token=token))

        # Claim the token before changing anything: the unique index on
        # token_hash lets exactly one of two simultaneous submissions proceed.
        try:
            mongo.used_password_change_tokens.insert_one({
                "token_hash": token_hash,
                "email": email,
                "used_at": utcnow(),
                "ip": ip,
                "user_agent": user_agent,
                "password_change_success": False
            })
        except DuplicateKeyError:
            flash_message("Tämä salasanan palautuslinkki on jo käytetty.", "warning")
            return redirect(url_for("users.auth.password_reset_request"))

        try:
            user._change_password(password)
            # The link reached this address, so it is confirmed. Accounts
            # created by an admin from Hallinto are activated this way.
            mongo.users.update_one({"_id": user_doc["_id"], "confirmed": {"$ne": True}},
                                   {"$set": {"confirmed": True}})
            if reset_invalidation_enabled():
                # Existing sessions carry the old epoch and are dropped by the
                # user loader; the cookie format is unchanged.
                mongo.users.update_one({"_id": user_doc["_id"]}, {"$inc": {"auth_epoch": 1}})
            log_entry["changed"] = True
            mongo.password_changes.insert_one(log_entry)
            mongo.used_password_change_tokens.update_one(
                {"token_hash": token_hash},
                {"$set": {"password_change_success": True}},
            )
        except Exception as e:
            # Release the claim so the link can be retried after a failure.
            mongo.used_password_change_tokens.delete_one(
                {"token_hash": token_hash, "password_change_success": False}
            )
            log_entry["error"] = f"Password change failed: {e}"
            mongo.password_changes.insert_one(log_entry)
            current_app.logger.exception("Salasanan vaihto epäonnistui")
            flash_message("Salasanan vaihto epäonnistui.", "error")
            return redirect(url_for("users.auth.password_reset", token=token))

        # Notify user via email
        try:
            email_sender.queue_email(
                template_name="auth/password_changed.html",
                subject=email_subject("Salasanan vaihto"),
                recipients=[email],
                context={"user_name": user.displayname or user.username},
            )
        except Exception as e:
            current_app.logger.exception("Virhe salasanan vaihtoviestin lähettämisessä")
            flash_message("Virhe salasanan vaihtoviestin lähettämisessä.", "error")

        flash_message("Salasanasi on päivitetty onnistuneesti.", "success")
        return redirect(url_for("users.auth.login"))

    # Log GET visit
    mongo.password_changes.insert_one(log_entry)
    return render_template("users/auth/password_reset.html", token=token)

# NEXT STEPS:
# - Move all the stuff from edit profile to user profile settings
# - Create the emails/auth/settings_changed.html template to notify users about changes

# API ENDPOINT FOR GETTING:
    # - email
    # - username
    # - display name
    # - city
    # - dark mode
    
    # - language
    
    
@auth_bp.route("/api/v1/user_info", methods=["GET"])
@login_required
def user_info_api():
    """
    Returns basic user info + settings for the current user.
    Fields returned: email, display_name, city, dark_mode, language
    """
    user = current_user

    # Fetch the user's settings document
    sett = mongo.user_settings.find_one({"user_id": ObjectId(user._id)})
    if not sett:
        # If no settings doc exists, create one with defaults
        allowed_fields = {"display_name", "city", "dark_mode", "language"}
        sett = {field: None for field in allowed_fields}
        sett["display_name"] = getattr(user, "displayname", user.username)
        sett["user_id"] = ObjectId(user._id)
        mongo.user_settings.insert_one(sett)

    # Prepare the response using settings + email from the user object
    user_info = {
        "email": getattr(user, "email", None),
        "display_name": sett.get("display_name"),
        "city": sett.get("city"),
        "dark_mode": sett.get("dark_mode"),
        "language": sett.get("language"),
    }

    return jsonify({"status": "success", "user_info": user_info})


# ── users/auth/api additions ──────────────────────────────────────────────────
from datetime import datetime
from werkzeug.security import check_password_hash
from mielenosoitukset_fi.emailer.environment import email_subject

# ── 1A.  Login-logs feed ─────────────────────────────────────────────────────
@auth_bp.route("/api/v2/login_logs")
@login_required
def api_login_logs():
    """
    Return latest login attempts for the current user.
      GET  /users/auth/api/v2/login_logs?limit=25
    """
    limit = int(request.args.get("limit", 20))
    cursor = (mongo.login_logs
                    .find({"user_id": current_user._id})
                    .sort("timestamp", -1)
                    .limit(limit))
    logs = []
    for row in cursor:
        logs.append({
            "time":   row["timestamp"].isoformat(),
            "ip":     row.get("ip"),
            "ua":     row.get("user_agent", "")[:120],
            "ok":     row["success"],
            "reason": row.get("reason", "")
        })
    return jsonify({"status": "success", "logs": logs})


# ── 1B.  Change-password endpoint for Settings page ──────────────────────────
@auth_bp.route("/api/v2/change_password", methods=["POST"])
@login_required
@sudo_required()
def api_change_password():
    """
    JSON-only password change:
    {
      "current": "<current pw>",
      "new":     "<new pw>",
      "confirm": "<repeat>"
    }
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error",
                        "message": _("Kaikki kentät ovat pakollisia.")}), 400
    cur, new, confirm = data.get("current"), data.get("new"), data.get("confirm")

    if not all((cur, new, confirm)):
        return jsonify({"status": "error",
                        "message": _("Kaikki kentät ovat pakollisia.")}), 400
    if new != confirm:
        return jsonify({"status": "error",
                        "message": _("Salasanat eivät täsmää.")}), 400
    if not current_user.check_password(cur):
        return jsonify({"status": "error",
                        "message": _("Nykyinen salasana on väärä.")}), 400
    password_is_strong, _password_error = is_strong_password(
        new,
        username=current_user.username,
        email=current_user.email,
    )
    if not password_is_strong:
        return jsonify({"status": "error",
                        "message": _("Salasana ei täytä vaatimuksia.")}), 400

    # actually change & log
    current_user._change_password(new)
    _end_other_sessions()
    mongo.password_changes.insert_one({
        "user_id": current_user._id,
        "datetime": utcnow(),
        "ip": get_client_ip(),
        "user_agent": request.headers.get("User-Agent", ""),
        "method": "settings_page",
        "changed": True
    })

    # optional mail
    try:
        email_sender.queue_email(
            template_name="auth/password_changed.html",
            subject=email_subject("Salasanasi on vaihdettu"),
            recipients=[current_user.email],
            context={"user_name": current_user.displayname or current_user.username},
        )
    except Exception:
        pass

    return jsonify(
        {"status": "success", "message": _("Salasana vaihdettu.")}
    )
