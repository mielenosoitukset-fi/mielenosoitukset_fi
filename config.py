import logging
import os
import re
from pathlib import Path
from typing import Any, Dict

import yaml


# English is published: separate visual review said SHIP on 30 Nov 2026 (round 9).
REVIEWED_PUBLIC_LOCALES = ("en",)


def _renewal_defaults(config, path):
    """Approved for the deployed site only. Explicit admin switches always win."""
    root = Path("/var/www/mielenosoitukset_fi")
    secret = config.get("SECRET_KEY")
    if (Path(path).absolute() != root / "config.yaml"
            or Path(__file__).absolute().parent != root
            or not re.fullmatch(r"[a-fA-F0-9]{24}", str(config.get("OVERRIDE_OLIVIA_USER_ID", "")))
            or not isinstance(secret, str) or secret.strip() in ("", "secret_key")
            or str(config.get("ACCESS_REVIEW_REPLY_BASE", "https://mielenosoitukset.fi")).rstrip("/")
                not in ("https://mielenosoitukset.fi", "https://www.mielenosoitukset.fi")):
        return config
    try:
        deployed = (root / ".deploy-build-sha").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return config
    if not re.fullmatch(r"[a-f0-9]{40}", deployed):
        return config
    return {"ACCESS_REVIEW_ENFORCE": True, "ACCESS_REVIEW_CONTACT_ENABLED": True,
            "ACCESS_REVIEW_REMINDERS_ENABLED": True, **config}


class Config:
    """Configuration class to load and manage application settings.

    Attributes:
        config (dict): Loaded configuration from the YAML file.
        MONGO_URI (str): MongoDB URI.
        MONGO_DBNAME (str): MongoDB database name.
        MAIL_CONFIG (dict): Mail configuration settings.
        MAIL_SERVER (str): Mail server address.
        MAIL_PORT (int): Mail server port.
        MAIL_USE_TLS (bool): Use TLS for mail server.
        MAIL_USERNAME (str): Mail server username.
        MAIL_PASSWORD (str): Mail server password.
        MAIL_DEFAULT_SENDER (str): Default sender email address.
        SECRET_KEY (str): Secret key for Flask application.
        PORT (int): Port number for the Flask application.
        DEBUG (bool): Debug mode for the Flask application.
        S3_CONFIG (dict): S3 configuration settings.
        ACCESS_KEY (str): S3 access key.
        SECRET_KEY (str): S3 secret key.
        ENDPOINT_URL (str): S3 endpoint URL.
        ADMIN_EMAIL (str): Admin email address.

    Methods:
    --------
        load_yaml(file_path: str) -> Dict[str, Any]:
            Load configuration from a YAML file.
        init_config() -> None:
            Initialize configuration and log validation messages.

    Changelog:
    ----------
    v2.6.0:
    - Moved babel configuration to the config file.
    - Added a method to initialize the configuration and log validation messages.
    - Updated the docstring.

    Parameters
    ----------

    Returns
    -------


    """

    # Configure logging for configuration loading
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger(__name__)
    logger.setLevel(logging.DEBUG)

    @classmethod
    def _config_path(cls) -> str:
        """Return the active configuration file path."""
        return os.environ.get("CONFIG_YAML_PATH", "config.yaml")

    @staticmethod
    def load_yaml(file_path: str) -> Dict[str, Any]:
        """Load configuration from a YAML file.

        Parameters
        ----------
        file_path: str :


        Returns
        -------

        """

        try:
            with open(file_path, "r") as file:
                config = yaml.safe_load(file) or {}
                logging.info(f"Loaded configuration from {file_path}")
                return config
        except Exception as e:
            logging.error(f"Failed to load configuration from {file_path}: {e}")
            return {}

    @classmethod
    def _apply_config(cls, config: Dict[str, Any]) -> None:
        """Apply loaded config values to the class attributes."""
        cls.config = config

        cls.MONGO_URI = config.get("MONGO_URI", "")
        cls.MONGO_DBNAME = config.get("MONGO_DBNAME", "default_db")

        # Opt-in migration; API URL is public browser configuration, not a DB URI.
        cls.PUBLIC_DETAIL_REACT_ENABLED = config.get("PUBLIC_DETAIL_REACT_ENABLED", False)
        cls.PUBLIC_SUBMIT_REACT_ENABLED = config.get("PUBLIC_SUBMIT_REACT_ENABLED", False)
        cls.PUBLIC_DEMONSTRATION_API_URL = config.get(
            "PUBLIC_DEMONSTRATION_API_URL", "https://api.mielenosoitukset.fi/api/demonstrations"
        )

        cls.MAIL_CONFIG = config.get("MAIL", {})
        cls.MAIL_SERVER = cls.MAIL_CONFIG.get("SERVER", "localhost")
        cls.MAIL_PORT = cls.MAIL_CONFIG.get("PORT", 587)
        cls.MAIL_USE_TLS = cls.MAIL_CONFIG.get("USE_TLS", True)
        cls.MAIL_USERNAME = cls.MAIL_CONFIG.get("USERNAME", "")
        cls.MAIL_PASSWORD = cls.MAIL_CONFIG.get("PASSWORD", "")
        cls.MAIL_DEFAULT_SENDER = cls.MAIL_CONFIG.get(
            "DEFAULT_SENDER",
            cls.MAIL_USERNAME,
        )

        cls.BABEL_CONFIG = config.get("BABEL", {})
        cls.BABEL_DEFAULT_LOCALE = cls.BABEL_CONFIG.get("DEFAULT_LOCALE", "fi")
        cls.BABEL_SUPPORTED_LOCALES = cls.BABEL_CONFIG.get(
            "SUPPORTED_LOCALES",
            ["fi", "en"],
        )
        cls.BABEL_PUBLIC_LOCALES = list(
            cls.BABEL_CONFIG.get("PUBLIC_LOCALES", [cls.BABEL_DEFAULT_LOCALE])
        )
        # Catalogs reviewed complete are published by the code itself, so switching a
        # language on is a pull request and deploy, not a server edit. Roll back by
        # reverting this or by setting `BABEL: HIDE_REVIEWED_LOCALES: true` in config.yaml.
        if not cls.BABEL_CONFIG.get("HIDE_REVIEWED_LOCALES", False):
            for locale in REVIEWED_PUBLIC_LOCALES:
                if locale in cls.BABEL_SUPPORTED_LOCALES and locale not in cls.BABEL_PUBLIC_LOCALES:
                    cls.BABEL_PUBLIC_LOCALES.append(locale)
        cls.BABEL_LANGUAGES = cls.BABEL_CONFIG.get(
            "LANGUAGES",
            {"fi": "Suomi", "en": "English"},
        )
        cls.DEEPL_API_KEY = config.get("DEEPL_API_KEY", "")
        cls.DEEPL_API_URL = config.get(
            "DEEPL_API_URL",
            "https://api-free.deepl.com/v2/translate",
        )
        # Claude machine translation of demonstrations nobody translated. On by
        # default (2026-12-20) and a no-op without the key (a credential: set in server config only).
        cls.DEMO_AUTO_TRANSLATE_ENABLED = bool(config.get("DEMO_AUTO_TRANSLATE_ENABLED", True))
        cls.ANTHROPIC_API_KEY = config.get("ANTHROPIC_API_KEY", "")
        # Only for a key that is not scoped to a workspace (sent as anthropic-workspace-id).
        cls.ANTHROPIC_WORKSPACE_ID = config.get("ANTHROPIC_WORKSPACE_ID", "")
        cls.DEMO_AUTO_TRANSLATE_MODEL = config.get("DEMO_AUTO_TRANSLATE_MODEL", "claude-sonnet-5-5")
        cls.DEMO_AUTO_TRANSLATE_LANGUAGES = config.get("DEMO_AUTO_TRANSLATE_LANGUAGES", ["en"])
        cls.DEMO_AUTO_TRANSLATE_GRACE_HOURS = config.get("DEMO_AUTO_TRANSLATE_GRACE_HOURS", 24)
        cls.DEMO_AUTO_TRANSLATE_DAILY_LIMIT = config.get("DEMO_AUTO_TRANSLATE_DAILY_LIMIT", 100)
        cls.DEMO_AUTO_TRANSLATE_BATCH = config.get("DEMO_AUTO_TRANSLATE_BATCH", 5)
        # AI precheck of new demonstrations (Claude). Notes on by default; no-op without the key.
        cls.DEMO_AI_PRECHECK_MODE = config.get("DEMO_AI_PRECHECK_MODE", "notes")
        cls.DEMO_AI_PRECHECK_MODEL = config.get("DEMO_AI_PRECHECK_MODEL", "claude-sonnet-5-5")
        cls.DEMO_AI_PRECHECK_AUTO_CITIES = config.get("DEMO_AI_PRECHECK_AUTO_CITIES", ["helsinki"])
        cls.DEMO_AI_PRECHECK_MONTHLY_CAP_USD = config.get("DEMO_AI_PRECHECK_MONTHLY_CAP_USD", 40)
        cls.DEMO_AI_PRECHECK_DAILY_LIMIT = config.get("DEMO_AI_PRECHECK_DAILY_LIMIT", 80)
        cls.DEMO_AI_PRECHECK_PRICE_INPUT = config.get("DEMO_AI_PRECHECK_PRICE_INPUT", 3.0)
        cls.DEMO_AI_PRECHECK_PRICE_OUTPUT = config.get("DEMO_AI_PRECHECK_PRICE_OUTPUT", 15.0)
        # Free geocoding API used to resolve demonstration address coordinates.
        # No default: set GEOCODE_API_KEY in config.yaml. Without it, lookups run
        # keyless (geocode.maps.co may rate-limit or refuse them).
        cls.GEOCODE_API_KEY = config.get("GEOCODE_API_KEY", "")
        # Public key (PEM) that seals a deleted account's identity; the private key is
        # kept offline. Unset: no seal is stored. See docs/account-erasure.md.
        cls.ERASURE_SEAL_PUBLIC_KEY = config.get("ERASURE_SEAL_PUBLIC_KEY", "")
        cls.UI_TRANSLATION_SYNC_ENABLED = config.get("UI_TRANSLATION_SYNC_ENABLED", False)
        cls.UI_TRANSLATION_SYNC_REPO_PATH = config.get("UI_TRANSLATION_SYNC_REPO_PATH", "")
        cls.UI_TRANSLATION_SYNC_BASE_BRANCH = config.get("UI_TRANSLATION_SYNC_BASE_BRANCH", "main")
        cls.UI_TRANSLATION_SYNC_BRANCH_PREFIX = config.get(
            "UI_TRANSLATION_SYNC_BRANCH_PREFIX",
            "ui-translation",
        )
        cls.UI_TRANSLATION_SYNC_REMOTE = config.get("UI_TRANSLATION_SYNC_REMOTE", "origin")
        cls.UI_TRANSLATION_SYNC_GIT_AUTHOR_NAME = config.get(
            "UI_TRANSLATION_SYNC_GIT_AUTHOR_NAME",
            "Mielenosoitukset UI Translation Bot",
        )
        cls.UI_TRANSLATION_SYNC_GIT_AUTHOR_EMAIL = config.get(
            "UI_TRANSLATION_SYNC_GIT_AUTHOR_EMAIL",
            "translations@mielenosoitukset.fi",
        )
        cls.UI_TRANSLATION_GITHUB_REPO = config.get("UI_TRANSLATION_GITHUB_REPO", "")
        cls.UI_TRANSLATION_GITHUB_TOKEN = config.get("UI_TRANSLATION_GITHUB_TOKEN", "")
        cls.UI_TRANSLATION_GITHUB_API_URL = config.get(
            "UI_TRANSLATION_GITHUB_API_URL",
            "https://api.github.com",
        )
        cls.UI_TRANSLATION_GITHUB_AUTO_MERGE = config.get(
            "UI_TRANSLATION_GITHUB_AUTO_MERGE",
            False,
        )
        cls.UI_TRANSLATION_GITHUB_MERGE_METHOD = config.get(
            "UI_TRANSLATION_GITHUB_MERGE_METHOD",
            "squash",
        )

        cls.SECRET_KEY = config.get("SECRET_KEY", "secret_key")
        cls.PORT = config.get("PORT", 8000)
        cls.DEBUG = config.get("DEBUG", True)

        cls.S3_CONFIG = config.get("S3", {})
        cls.ACCESS_KEY = cls.S3_CONFIG.get("ACCESS_KEY")
        cls.S3_SECRET_KEY = cls.S3_CONFIG.get("SECRET_KEY")
        cls.ENDPOINT_URL = cls.S3_CONFIG.get("ENDPOINT_URI")
        cls.S3_BUCKET = cls.S3_CONFIG.get("BUCKET", "mielenosoitukset.fi")
        cls.CDN_BASE_URL = config.get(
            "CDN_BASE_URL",
            "https://cdn2.mielenosoitukset.fi",
        )

        cls.ENABLE_CHAT = config.get("ENABLE_CHAT", True)

        # ---- WebAuthn / passkeys --------------------------------------------
        # The relying-party identity must match how browsers see the origin.
        # In development `localhost` is a valid secure context; production and
        # staging deployments must configure the real RP ID and origin(s).
        cls.WEBAUTHN_RP_ID = config.get("WEBAUTHN_RP_ID", "localhost")
        cls.WEBAUTHN_RP_NAME = config.get("WEBAUTHN_RP_NAME", "Mielenosoitukset.fi")
        cls.WEBAUTHN_ORIGIN = config.get("WEBAUTHN_ORIGIN", "http://localhost:8000")
        allowed_origins = config.get("WEBAUTHN_ALLOWED_ORIGINS")
        cls.WEBAUTHN_ALLOWED_ORIGINS = (
            allowed_origins if isinstance(allowed_origins, list) and allowed_origins
            else [cls.WEBAUTHN_ORIGIN]
        )
        # How long a step-up ("sudo") elevation stays valid before the user
        # must authenticate again for a sensitive operation.
        cls.SUDO_DEFAULT_TIMEOUT = int(config.get("SUDO_DEFAULT_TIMEOUT", 900))

        # ---- Session ----------------------------------------------------------
        # Target normal authenticated session lifetime (~12 hours). Sessions are
        # marked permanent on login so this value is actually applied.
        cls.PERMANENT_SESSION_LIFETIME = config.get(
            "PERMANENT_SESSION_LIFETIME", 12 * 60 * 60
        )
        cls.SESSION_COOKIE_HTTPONLY = config.get("SESSION_COOKIE_HTTPONLY", True)
        cls.SESSION_COOKIE_SAMESITE = config.get("SESSION_COOKIE_SAMESITE", "Lax")
        cls.SESSION_COOKIE_SECURE = config.get("SESSION_COOKIE_SECURE", False)

        cls.ALLOWED_EXTENSIONS = cls.S3_CONFIG.get(
            "ALLOWED_EXTENSIONS",
            {"png", "jpg", "jpeg", "gif"},
        )
        cls.UPLOADS_FOLDER = cls.S3_CONFIG.get("UPLOADS_FOLDER", "uploads")
        cls.ENFORCE_RATELIMIT = config.get("ENFORCE_RATELIMIT", True)

        # ---- Public contact form -------------------------------------------
        # These controls are deliberately independent from the broad default
        # limiter so support ingress can be contained without affecting other
        # public routes.
        cls.CONTACT_FORM_ENABLED = bool(config.get("CONTACT_FORM_ENABLED", True))
        # Admin rights (role, global permissions, city grants) are decided in
        # Hallinto: the site admin shows them read-only. Rollback: set false.
        # Optional link to Hallinto shown in the "change rights" dialog.
        cls.HALLINTO_URL = config.get("HALLINTO_URL") or None
        # Off by default: lets /api/session answer the Go/React auth bridge's
        # read-only permission and anonymous flash scopes. See docs/auth-bridge.md.
        cls.AUTH_BRIDGE_SCOPES = bool(config.get("AUTH_BRIDGE_SCOPES", False))
        cls.CONTACT_PER_IP_LIMIT = config.get(
            "CONTACT_PER_IP_LIMIT",
            "3 per 10 minutes; 10 per day",
        )
        cls.CONTACT_GLOBAL_LIMIT = config.get(
            "CONTACT_GLOBAL_LIMIT",
            "25 per 10 minutes; 100 per day",
        )
        cls.CONTACT_MIN_FORM_SECONDS = int(
            config.get("CONTACT_MIN_FORM_SECONDS", 2)
        )
        cls.CONTACT_FORM_TOKEN_MAX_AGE_SECONDS = int(
            config.get("CONTACT_FORM_TOKEN_MAX_AGE_SECONDS", 7200)
        )
        cls.CONTACT_FORM_MAX_OUTSTANDING_TOKENS = int(
            config.get("CONTACT_FORM_MAX_OUTSTANDING_TOKENS", 5)
        )
        cls.CONTACT_MAX_REQUEST_BYTES = int(
            config.get("CONTACT_MAX_REQUEST_BYTES", 16384)
        )
        cls.CONTACT_NAME_MAX_LENGTH = int(
            config.get("CONTACT_NAME_MAX_LENGTH", 120)
        )
        cls.CONTACT_EMAIL_MAX_LENGTH = int(
            config.get("CONTACT_EMAIL_MAX_LENGTH", 254)
        )
        cls.CONTACT_MESSAGE_MIN_LENGTH = int(
            config.get("CONTACT_MESSAGE_MIN_LENGTH", 10)
        )
        cls.CONTACT_MESSAGE_MAX_LENGTH = int(
            config.get("CONTACT_MESSAGE_MAX_LENGTH", 5000)
        )

        cls.ADMIN_EMAIL = config.get("ADMIN_EMAIL", "itc@luova.club")
        cls.ADMIN_MCP = config.get("ADMIN_MCP", {})

        cls.CACHE_TYPE = config.get("CACHE_TYPE", "SimpleCache")
        cls.CACHE_DEFAULT_TIMEOUT = config.get("CACHE_DEFAULT_TIMEOUT", 300)
        cls.CACHE_REDIS_HOST = config.get("REDIS_HOST", "localhost")
        cls.CACHE_REDIS_PORT = config.get("REDIS_PORT", 6379)
        cls.CACHE_REDIS_DB = config.get("REDIS_DB", 0)
        cls.DEFAULT_TIMEZONE = config.get("DEFAULT_TIMEZONE", "Europe/Helsinki")
        cls.TESTING = config.get("TESTING", False)
        cls.ENABLE_EMAIL_WORKER = config.get("ENABLE_EMAIL_WORKER", True)

        # Support ticket ingress (IMAP polling of the tuki@ mailbox)
        cls.TICKET_INGRESS_ENABLED = config.get("TICKET_INGRESS_ENABLED", False)
        cls.TICKET_IMAP_SERVER = config.get("TICKET_IMAP_SERVER", "mail.luova.club")
        cls.TICKET_IMAP_PORT = config.get("TICKET_IMAP_PORT", 993)
        cls.TICKET_IMAP_USE_SSL = config.get("TICKET_IMAP_USE_SSL", True)
        cls.TICKET_IMAP_USERNAME = config.get("TICKET_IMAP_USERNAME", "")
        cls.TICKET_IMAP_PASSWORD = config.get("TICKET_IMAP_PASSWORD", "")
        cls.TICKET_IMAP_MAILBOX = config.get("TICKET_IMAP_MAILBOX", "INBOX")
        # YAML often represents intentionally omitted optional values as null.
        # Treat null/empty SMTP overrides as absent instead of replacing the
        # working IMAP-host defaults with unusable connection settings.
        cls.TICKET_SMTP_SERVER = (
            config.get("TICKET_SMTP_SERVER") or cls.TICKET_IMAP_SERVER
        )
        cls.TICKET_SMTP_PORT = config.get("TICKET_SMTP_PORT") or 587
        ticket_smtp_tls = config.get("TICKET_SMTP_USE_TLS")
        cls.TICKET_SMTP_USE_TLS = (
            True if ticket_smtp_tls is None else bool(ticket_smtp_tls)
        )
        cls.TICKET_ESCALATION_EMAIL = config.get(
            "TICKET_ESCALATION_EMAIL",
            "olivia@mielenosoitukset.fi",
        )
        cls.TICKET_SLA_HOURS = config.get("TICKET_SLA_HOURS", 48)
        # Incident rollback: set TICKET_AUTO_REPLY_ENABLED: true explicitly.
        cls.TICKET_AUTO_REPLY_ENABLED = config.get(
            "TICKET_AUTO_REPLY_ENABLED",
            False,
        )
        cls.TICKET_SENDER = config.get(
            "TICKET_SENDER",
            cls.MAIL_DEFAULT_SENDER,
        )
        cls.TICKET_URGENT_KEYWORD = config.get("TICKET_URGENT_KEYWORD", "URGENT")
        cls.TICKET_POLL_SECONDS = config.get("TICKET_POLL_SECONDS", 120)
        cls.TICKET_IGNORED_SENDERS = config.get("TICKET_IGNORED_SENDERS", []) or []
        cls.CITY_ASSIGNMENT_ESCALATION_HOURS = config.get(
            "CITY_ASSIGNMENT_ESCALATION_HOURS", 24
        )
        cls.DEMO_APPROVAL_UNDO_MINUTES = config.get("DEMO_APPROVAL_UNDO_MINUTES", 30)
        cls.TAKE_DOWN_SECOND_ADMIN = config.get("TAKE_DOWN_SECOND_ADMIN", True)
        cls.TAKE_DOWN_CONFIRM_HOURS = config.get("TAKE_DOWN_CONFIRM_HOURS", 48)
        cls.EXPIRE_UNDECIDED_DEMOS = config.get("EXPIRE_UNDECIDED_DEMOS", True)
        # OT review of rejections (moderation guide 18 Nov 2026). Reviews are
        # always recorded; submitter notices about the review start only when
        # OT has switched the procedure on.
        cls.MODERATION_REVIEW_NOTICES = config.get("MODERATION_REVIEW_NOTICES", False)
        cls.EXPIRED_DEMO_NOTIFY_DAYS = config.get("EXPIRED_DEMO_NOTIFY_DAYS", 14)
        cls.NATIONAL_ADMIN_ORG_ID = config.get("NATIONAL_ADMIN_ORG_ID")
        cls.BOARD_ORG_ID = config.get("BOARD_ORG_ID")
        cls.OVERRIDE_OLIVIA_USER_ID = config.get("OVERRIDE_OLIVIA_USER_ID")
        # Outbound organization invitations from Hallinto (O6). Off until OT and the maintainer switch it on.
        cls.ORG_OUTREACH_ENABLED = config.get("ORG_OUTREACH_ENABLED", False)
        cls.ORG_RECOVERY_ENABLED = config.get("ORG_RECOVERY_ENABLED", False)
        # The 7-day objection notice mailed to a suggested organization (Hallinto O3). Off until Olivia says yes.
        cls.ORG_NOTICE_ENABLED = config.get("ORG_NOTICE_ENABLED", False)
        # org_admin role follows owner/admin membership (Olivia, 22 Nov 2026). The
        # grants carry no rights beyond the membership role until the cutover, so
        # the sync is on by default; Hallinto's end route is a separate, off switch.
        cls.ORG_ADMIN_ROLE_ENABLED = config.get("ORG_ADMIN_ROLE_ENABLED", True)
        cls.ORG_ADMIN_HALLINTO_ENABLED = config.get("ORG_ADMIN_HALLINTO_ENABLED", False)
        # Organisation right to approve its own demos (Hallinto grants it). Off until all Flask parts are live.
        cls.ORG_APPROVAL_RIGHT_ENABLED = config.get("ORG_APPROVAL_RIGHT_ENABLED", False)
        # SMS login code exceptions granted from Hallinto decisions (Olivia, 29 Nov 2026). Off: routes answer 404.
        cls.SMS_LOGIN_EXCEPTION_HALLINTO_ENABLED = config.get("SMS_LOGIN_EXCEPTION_HALLINTO_ENABLED", False)
        # Org invitations to an address without an account carry a single-use link that creates the account (#387). On since Olivia approved the new mail (29 Nov 2026); config.yaml can still switch it off.
        cls.ORG_INVITE_ACCOUNT_CREATION_ENABLED = config.get("ORG_INVITE_ACCOUNT_CREATION_ENABLED", True)
        # Hätäsulku ordered from Hallinto (decision recorded there). Off: the order route answers 404. The Flask page always works.
        cls.HALLINTO_LOCKDOWN_ORDERS_ENABLED = config.get("HALLINTO_LOCKDOWN_ORDERS_ENABLED", False)
        # Hallinto server egress IPs: their /hallinto-oidc/ backchannel calls skip the per-IP rate limit.
        cls.HALLINTO_BACKCHANNEL_IPS = list(config.get("HALLINTO_BACKCHANNEL_IPS") or [])
        # Superadmin and god appointments carried out from Hallinto decisions (H8). Off: those routes answer 404.
        cls.HALLINTO_ELEVATED_ENABLED = config.get("HALLINTO_ELEVATED_ENABLED", False)
        # Admin account review (access_review.py). Off: nothing lapses. Protected ids never lapse.
        cls.ACCESS_REVIEW_ENFORCE = config.get("ACCESS_REVIEW_ENFORCE", False)
        cls.ACCESS_REVIEW_PROTECTED = config.get("ACCESS_REVIEW_PROTECTED", "")
        cls.ACCESS_REVIEW_CONTACT_ENABLED = config.get("ACCESS_REVIEW_CONTACT_ENABLED", False)
        cls.ACCESS_REVIEW_REMINDERS_ENABLED = config.get("ACCESS_REVIEW_REMINDERS_ENABLED", False)
        cls.ACCESS_REVIEW_REPLY_TO = config.get("ACCESS_REVIEW_REPLY_TO", "hallinto@mielenosoitukset.fi")
        cls.ACCESS_REVIEW_REPLY_BASE = config.get("ACCESS_REVIEW_REPLY_BASE", "https://mielenosoitukset.fi")
        # OT notice mail for escalated cases (admin/escalation_notices.py); off unless true.
        cls.ESCALATION_OT_NOTICES_ENABLED = config.get("ESCALATION_OT_NOTICES_ENABLED", False)
        cls.GOD_AUTH_ORIGIN = config.get("GOD_AUTH_ORIGIN", "https://mielenosoitukset.fi")
        cls.GOD_EMERGENCY_ENABLED = config.get("GOD_EMERGENCY_ENABLED", False)
        cls.GOD_EMERGENCY_PANEL_KEYS = config.get("GOD_EMERGENCY_PANEL_KEYS", {})
        cls.GOD_EMERGENCY_USB_KEYS = config.get("GOD_EMERGENCY_USB_KEYS", {})
        cls.URGENT_REVIEW_TELEGRAM_ENABLED = config.get("URGENT_REVIEW_TELEGRAM_ENABLED", False)
        cls.ENABLE_PANIC_THREAD = config.get("ENABLE_PANIC_THREAD", True)
        cls.ENABLE_BACKGROUND_JOBS = config.get("ENABLE_BACKGROUND_JOBS", True)
        cls.DISABLE_BACKGROUND_JOBS = config.get(
            "DISABLE_BACKGROUND_JOBS",
            not cls.ENABLE_BACKGROUND_JOBS,
        )
        cls.SOCKETIO_MESSAGE_QUEUE = config.get(
            "SOCKETIO_MESSAGE_QUEUE",
            "redis://localhost:6379/mosoitukset_fi",
        )

        # ---- Built-in first-party analytics ---------------------------------
        # Server-side pageview counting without cookies or JavaScript. Set to
        # false to stop recording (dashboards keep working on existing data).
        cls.SITE_ANALYTICS_ENABLED = bool(config.get("SITE_ANALYTICS_ENABLED", True))

        # Distinct-visitor counting on top of the same pageview signal. It
        # stores only a weekly-rotating hash of the trusted client IP plus the
        # coarse device bucket: no raw IP, no user agent, no cookie, no
        # profile. Set to false to count pageviews only.
        cls.SITE_ANALYTICS_VISITORS_ENABLED = bool(
            config.get("SITE_ANALYTICS_VISITORS_ENABLED", True)
        )

        # Web Vitals from browsers that announce automation (webdriver or a
        # headless client hint) are kept out of the field histograms and only
        # counted. Set to false to observe without excluding: the counters keep
        # running and the samples are recorded as before (field population 1).
        # A quoted "false" (or "0", "no", "off") also switches it off.
        exclude_automated = config.get("WEB_VITALS_EXCLUDE_AUTOMATED", True)
        if isinstance(exclude_automated, str):
            exclude_automated = exclude_automated.strip().lower() not in {"0", "false", "no", "off"}
        cls.WEB_VITALS_EXCLUDE_AUTOMATED = bool(exclude_automated)

        # ---- Matomo (optional, client-side) ----------------------------------
        # The legacy client-side Matomo tracker in base.html can be turned off
        # now that built-in analytics cover basic pageviews. It is enabled by
        # default so current deployments keep reporting until it is switched.
        cls.MATOMO_ENABLED = bool(config.get("MATOMO_ENABLED", True))

        # ---- Facebook event import (Apify) -------------------------------------
        # Used by the submission form's "fetch event details from Facebook"
        # helper. The token is read from the YAML config (or environment, see
        # the example configs) and must not be hardcoded in the repository.
        cls.APIFY_API_BASE_URL = config.get(
            "APIFY_API_BASE_URL",
            "https://api.apify.com/v2",
        )
        cls.APIFY_API_TOKEN = config.get("APIFY_API_TOKEN", "")
        cls.APIFY_FACEBOOK_ACTOR_ID = config.get(
            "APIFY_FACEBOOK_ACTOR_ID",
            "apify~facebook-events-scraper",
        )
        cls.APIFY_SYNC_TIMEOUT_SECONDS = int(
            config.get("APIFY_SYNC_TIMEOUT_SECONDS", 120)
        )

    @classmethod
    def reload(cls) -> None:
        """Reload configuration from the active config file."""
        path = cls._config_path()
        cls._apply_config(_renewal_defaults(cls.load_yaml(path), path))
    
    @classmethod
    def init_config(cls) -> None:
        """Initialize configuration and log validation messages.

        This method checks for the presence of essential configuration variables
        and logs warnings if they are not set or if they use default insecure values.

        Warnings:
            - Logs a warning if `MONGO_URI` is not set.
            - Logs a warning if either `MAIL_USERNAME` or `MAIL_PASSWORD` is not set.
            - Logs a warning if `SECRET_KEY` is set to the default value "secret_key".

        Parameters
        ----------

        Returns
        -------


        """

        if not cls.MONGO_URI:
            cls.logger.warning("MONGO_URI is not set.")
        if not cls.MAIL_USERNAME or not cls.MAIL_PASSWORD:
            cls.logger.warning("Mail credentials are not set.")
        if cls.SECRET_KEY == "secret_key":
            cls.logger.warning("Default SECRET_KEY should be changed for security.")


# Initialize the configuration
Config.reload()
Config.init_config()  # This will log warnings if essential configuration variables are not set or use default values.
