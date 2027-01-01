import re
import threading
import smtplib
from datetime import datetime, timezone, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from jinja2 import Environment, FileSystemLoader, select_autoescape
from mielenosoitukset_fi.database_manager import DatabaseManager
from .EmailJob import EmailJob
from .polish import polish_html
from .environment import make_email_environment, recipient_locale, translate_subject
from .render import render_email
import time
import uuid
import pymongo
from config import Config
from mielenosoitukset_fi.utils.logger import logger

_PRIVATE_LINK = re.compile(r"(/vastaa[#/])[A-Za-z0-9_-]{20,128}")


def scrub_private_links(text):
    """Replace the token of a reporter's answer link (/vastaa) with a placeholder."""
    return _PRIVATE_LINK.sub(r"\1[poistettu]", text)


EMAIL_MAX_ATTEMPTS = 30
EMAIL_RETRY_COOLDOWN_SECONDS = 60
# Failed sends back off exponentially from the cooldown up to this cap, so a
# job keeps retrying for roughly a day before it becomes a dead letter.
EMAIL_RETRY_MAX_BACKOFF_SECONDS = 3600
EMAIL_STALE_IN_FLIGHT_SECONDS = 600
EMAIL_SMTP_TIMEOUT_SECONDS = 30

# Redact email addresses from errors persisted for admins: SMTP exception
# strings (e.g. ``SMTPRecipientsRefused``) echo the rejected recipient
# addresses, which must not end up in Admin → System status.
_EMAIL_ADDRESS_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _sanitize_delivery_error(error):
    """Return a short, recipient-safe summary of a delivery failure."""
    return _EMAIL_ADDRESS_RE.sub("[redacted]", str(error))[:500]


def retry_delay_seconds(attempts):
    """Return the wait before the next attempt after ``attempts`` failures."""
    exponent = max(int(attempts or 1), 1) - 1
    if exponent >= 16:
        return EMAIL_RETRY_MAX_BACKOFF_SECONDS
    return min(EMAIL_RETRY_COOLDOWN_SECONDS * (2 ** exponent), EMAIL_RETRY_MAX_BACKOFF_SECONDS)

# Only one in-process queue worker per Python process. Several modules create
# module-level EmailSender singletons; spawning a polling thread for each
# would produce many threads all claiming the same queue.
_WORKER_STARTED = False


class EmailSender:
    """The EmailSender class handles sending emails by processing email jobs from a queue.
    It uses SMTP to send emails and supports templated email content.
    """

    def __init__(self, config=Config):
        self._config = config() if isinstance(config, type) else config
        self._db_manager = DatabaseManager().get_instance()
        self._db = self._db_manager.get_db()
        self._queue_collection = self._db["email_queue"]
        self._cases_collection = self._db["cases"]
        self._env = make_email_environment()
        self._logger = logger
        self._mailer_name = getattr(self._config, "MAILER_NAME", "MielenosoituksetMail")
        self._mailer_version = getattr(self._config, "MAILER_VERSION", "1.0")

        # unique instance id for scoping jobs
        self._instance_id = str(uuid.uuid4())

        if getattr(self._config, "ENABLE_EMAIL_WORKER", True):
            self.start_worker()

    def start_worker(self):
        global _WORKER_STARTED
        if _WORKER_STARTED:
            return
        _WORKER_STARTED = True
        worker_thread = threading.Thread(
            target=self.process_queue,
            name=f"email-worker-{self._instance_id[:8]}",
            daemon=True,
        )
        worker_thread.start()

    @staticmethod
    def _start_retry_timer(delay_seconds, func, args):
        timer = threading.Timer(delay_seconds, func, args)
        timer.daemon = True
        timer.start()

    def process_queue(self):
        """Claim and send jobs globally (not instance-scoped).

        Uses atomic ``find_one_and_update`` to claim one pending or failed
        job at a time.  On success the document is deleted; on failure it is
        marked ``status="failed"`` with an exponential ``next_attempt_at`` so
        the periodic ``process_email_queue``
        background job can retry it later.
        """
        while True:
            job_doc = self._claim_next_job()
            if job_doc:
                self._process_claimed_job(job_doc)
            time.sleep(5)

    def _claim_next_job(self):
        """Atomically claim the next eligible job (pending or retryable).

        Bulk jobs (``queue_email(bulk=True)``) are claimed only when no other
        job is eligible, so a large batch never delays password resets,
        confirmations or moderation mail. Returns the claimed document dict or
        ``None``.
        """
        return self._claim_eligible_job({"bulk": {"$ne": True}}) or self._claim_eligible_job({})

    def _claim_eligible_job(self, lane):
        """Claim the oldest eligible job that also matches ``lane``."""
        now = datetime.now(timezone.utc)
        cooldown_cutoff = now - timedelta(seconds=EMAIL_RETRY_COOLDOWN_SECONDS)

        return self._queue_collection.find_one_and_update(
            {
                "$and": [
                    lane,
                    {"status": {"$in": [None, "pending", "failed"]}},
                    {
                        "$or": [
                            {"attempts": {"$exists": False}},
                            {"attempts": {"$lt": EMAIL_MAX_ATTEMPTS}},
                        ]
                    },
                    {
                        "$or": [
                            {"status": {"$ne": "failed"}},
                            # Backoff schedule recorded by _record_delivery_failure.
                            {"next_attempt_at": {"$lte": now}},
                            # Failures recorded before the backoff schedule existed.
                            {
                                "next_attempt_at": {"$exists": False},
                                "last_attempt_at": {"$lte": cooldown_cutoff},
                            },
                        ]
                    },
                ]
            },
            {
                "$set": {
                    "status": "in_flight",
                    "claimed_at": datetime.now(timezone.utc),
                    "claimed_by": self._instance_id[:8],
                },
                "$inc": {"attempts": 1},
            },
            sort=[("_id", 1)],
            return_document=pymongo.ReturnDocument.AFTER,
        )

    def _process_claimed_job(self, job_doc):
        """Send a claimed job and settle it; return ``True`` once delivered.

        Only a failed SMTP send counts as a delivery failure. Once the server
        accepted the message, bookkeeping errors (for example the queue delete
        failing during a database blip) must never put the job back up for
        retry, or the recipient would get the same email again.
        """
        try:
            email_job = EmailJob.from_dict(job_doc)
            self.send_email(email_job, raise_on_error=True)
        except Exception as exc:
            self._logger.exception("Failed to send email job %s", job_doc.get("_id"))
            self._record_delivery_failure(job_doc, exc)
            return False
        self._settle_delivered_job(job_doc)
        return True

    def _settle_delivered_job(self, job_doc):
        """Remove a delivered job, or at least take it out of the retry pool."""
        try:
            self._queue_collection.delete_one({"_id": job_doc["_id"]})
        except Exception:
            self._logger.exception(
                "Delivered email job %s could not be deleted; marking it sent",
                job_doc.get("_id"),
            )
            try:
                # A delivered job never needs its private links again: blank them out.
                scrubbed = {key: scrub_private_links(job_doc[key]) for key in ("body", "html") if isinstance(job_doc.get(key), str)}
                self._queue_collection.update_one(
                    {"_id": job_doc["_id"]},
                    {"$set": {"status": "sent", "sent_at": datetime.now(timezone.utc), **scrubbed}},
                )
            except Exception:
                # The claim stays in_flight; the stale-claim sweep is the only
                # remaining path to a resend, which the log above explains.
                self._logger.exception(
                    "Delivered email job %s could not be marked sent", job_doc.get("_id")
                )
        self._record_cases_delivery(job_doc, delivered=True)

    def _requeue_stale_in_flight(self):
        """Mark jobs stuck ``in_flight`` (e.g. worker crashed) as ``failed``."""
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=EMAIL_STALE_IN_FLIGHT_SECONDS)
        self._queue_collection.update_many(
            {"status": "in_flight", "claimed_at": {"$lte": cutoff}},
            {
                "$set": {
                    "status": "failed",
                    "last_error": "stale claim (worker crashed/restarted)",
                    "last_attempt_at": datetime.now(timezone.utc),
                },
            },
        )

    def _reopen_exhausted_legacy_ticket_jobs(self):
        """Reset exhausted legacy empty-sender ticket jobs so they retry.

        Pre-fix support replies were queued with empty SMTP fields, so their
        sender has nothing to resolve. If the broken configuration lasted
        longer than the retry budget those jobs reached ``EMAIL_MAX_ATTEMPTS``
        and ``_claim_next_job`` now skips them forever. Reset the attempt
        counter so the config-based recovery in ``_delivery_settings`` gets a
        chance to deliver them.
        """
        self._queue_collection.update_many(
            {
                "status": {"$in": ["failed", "dead"]},
                "attempts": {"$gte": EMAIL_MAX_ATTEMPTS},
                "sender": {"$type": "object"},
                "sender.email_server": {"$in": [None, ""]},
                "sender.profile": {"$ne": "ticket"},
            },
            {
                "$set": {"attempts": 0, "status": "failed"},
                "$unset": {"next_attempt_at": "", "dead_at": ""},
            },
        )

    def _record_cases_delivery(self, job_doc, delivered, error=None):
        """Update the delivery status on matching support-ticket case messages.

        Looks up the ``Message-ID`` header from the queued email and, if it
        matches a support ticket's ``meta.ticket.reply_message_ids``, updates
        the corresponding ``suggestion.messages`` entry with the delivery
        status so the admin UI can show it.
        """
        message_id = (job_doc.get("extra_headers") or {}).get("Message-ID")
        if not message_id:
            return
        status = "sent" if delivered else "failed"
        set_fields = {"suggestion.messages.$[m].status": status}
        if delivered:
            set_fields["suggestion.messages.$[m].sent_at"] = datetime.now(timezone.utc)
        else:
            set_fields["suggestion.messages.$[m].error"] = (error or "unknown")[:500]

        try:
            self._cases_collection.update_many(
                {
                    "meta.ticket.reply_message_ids": message_id,
                    "suggestion.messages": {"$exists": True, "$ne": None},
                },
                {"$set": set_fields},
                array_filters=[{"m.message_id": message_id}],
            )
        except Exception:
            self._logger.debug(
                "Could not update case delivery status for Message-ID %s",
                message_id,
                exc_info=True,
            )

    def _record_delivery_failure(self, job_doc, error):
        """Persist retry state, case status, and a sanitized admin error."""
        error_str = _sanitize_delivery_error(error)
        now = datetime.now(timezone.utc)
        attempts = job_doc.get("attempts", 0) or 0
        dead = attempts >= EMAIL_MAX_ATTEMPTS
        retry_state = {
            "status": "dead" if dead else "failed",
            "last_error": error_str,
            "last_attempt_at": now,
        }
        if dead:
            # Dead letters stay in the queue (never deleted) so Admin → System
            # status counts them and an admin can inspect or requeue them.
            retry_state["dead_at"] = now
            self._logger.error(
                "Email job %s gave up after %d attempts", job_doc.get("_id"), attempts
            )
        else:
            retry_state["next_attempt_at"] = now + timedelta(
                seconds=retry_delay_seconds(attempts)
            )
        self._queue_collection.update_one(
            {"_id": job_doc["_id"]},
            {"$set": retry_state},
        )
        self._record_cases_delivery(job_doc, delivered=False, error=error_str)
        try:
            sender = job_doc.get("sender") or {}
            self._db["admin_logs"].update_one(
                {
                    "event": "email_delivery_failed",
                    "details.job_id": str(job_doc.get("_id")),
                },
                {
                    "$set": {
                        "event": "email_delivery_failed",
                        "module": "emailer",
                        "level": "error",
                        "timestamp": now,
                        "details": {
                            "job_id": str(job_doc.get("_id")),
                            "error": error_str,
                            "attempts": attempts,
                            "dead_letter": dead,
                            "recipient_count": len(job_doc.get("recipients") or []),
                            "sender_profile": sender.get("profile") or "legacy",
                        },
                    }
                },
                upsert=True,
            )
        except Exception:
            self._logger.debug(
                "Could not record email delivery failure in admin status",
                exc_info=True,
            )

    def _config_value(self, key, default=None):
        """Read config from either an object or mapping, then canonical Config."""
        if hasattr(self._config, "get"):
            value = self._config.get(key)
        else:
            value = getattr(self._config, key, None)
        if value is None or value == "":
            value = getattr(Config, key, default)
        return default if value is None or value == "" else value

    def _delivery_settings(self, sender):
        """Resolve SMTP settings, including legacy empty ticket senders."""
        is_ticket = bool(
            sender
            and (
                getattr(sender, "profile", None) == "ticket"
                or not getattr(sender, "email_server", None)
            )
        )
        if is_ticket:
            smtp_server = self._config_value(
                "TICKET_SMTP_SERVER",
                self._config_value(
                    "TICKET_IMAP_SERVER", self._config_value("MAIL_SERVER")
                ),
            )
            smtp_port = int(self._config_value("TICKET_SMTP_PORT", 587))
            smtp_username = self._config_value(
                "TICKET_IMAP_USERNAME", self._config_value("MAIL_USERNAME", "")
            )
            smtp_password = self._config_value(
                "TICKET_IMAP_PASSWORD", self._config_value("MAIL_PASSWORD", "")
            )
            sender_address = (
                getattr(sender, "email_address", None)
                or self._config_value("TICKET_SENDER", smtp_username)
            )
            use_tls = bool(self._config_value("TICKET_SMTP_USE_TLS", True))
        elif sender:
            sender_address = sender.email_address
            smtp_server = sender.email_server
            smtp_port = int(sender.email_port)
            smtp_username = sender.username
            smtp_password = sender.password
            use_tls = bool(sender.use_tls)
        else:
            sender_address = self._config_value("MAIL_DEFAULT_SENDER")
            smtp_server = self._config_value("MAIL_SERVER")
            smtp_port = int(self._config_value("MAIL_PORT", 587))
            smtp_username = self._config_value("MAIL_USERNAME", "")
            smtp_password = self._config_value("MAIL_PASSWORD", "")
            use_tls = bool(self._config_value("MAIL_USE_TLS", True))

        if not smtp_server:
            raise ValueError("SMTP server is not configured")
        if not sender_address:
            raise ValueError("Email sender address is not configured")
        return {
            "sender_address": sender_address,
            "smtp_server": smtp_server,
            "smtp_port": smtp_port,
            "smtp_username": smtp_username,
            "smtp_password": smtp_password,
            "use_tls": use_tls,
        }

    def send_email(self, email_job, raise_on_error=False):
        try:
            settings = self._delivery_settings(email_job.sender)
            sender_address = settings["sender_address"]
            smtp_server = settings["smtp_server"]
            smtp_port = settings["smtp_port"]
            smtp_username = settings["smtp_username"]
            smtp_password = settings["smtp_password"]
            use_tls = settings["use_tls"]

            has_attachments = bool(getattr(email_job, "attachments", []))
            if has_attachments:
                msg = MIMEMultipart("mixed")
                alt_part = MIMEMultipart("alternative")
            else:
                msg = MIMEMultipart("alternative")
                alt_part = msg

            # Standard headers
            msg["Subject"] = email_job.subject
            msg["From"] = sender_address
            msg["To"] = ", ".join(email_job.recipients)
            msg["X-Mailer"] = f"{self._mailer_name}/{self._mailer_version}"

            # Extra headers from job
            for key, value in (email_job.extra_headers or {}).items():
                msg[key] = value

            # Body
            if email_job.body:
                alt_part.attach(MIMEText(email_job.body, "plain"))
            if email_job.html:
                # Jobs queued as finished HTML (e.g. by the Go API) get the shared
                # layout here; already-wrapped mail passes through unchanged.
                alt_part.attach(MIMEText(polish_html(email_job.html), "html"))

            # Attachments
            if has_attachments:
                msg.attach(alt_part)
                for attachment in email_job.attachments:
                    from email.mime.base import MIMEBase
                    from email import encoders

                    maintype, subtype = attachment["mime_type"].split("/")
                    part = MIMEBase(maintype, subtype, name=attachment["filename"])
                    part.set_payload(attachment["content"])
                    encoders.encode_base64(part)
                    part.add_header(
                        "Content-Disposition",
                        f'attachment; filename="{attachment["filename"]}"',
                    )
                    if attachment["mime_type"] == "text/calendar":
                        part.add_header(
                            "Content-Type",
                            f'text/calendar; method=REQUEST; charset=UTF-8; name="{attachment["filename"]}"'
                        )
                    else:
                        part.add_header("Content-Type", attachment["mime_type"])
                    msg.attach(part)

            # Send
            with smtplib.SMTP(smtp_server, smtp_port, timeout=EMAIL_SMTP_TIMEOUT_SECONDS) as server:
                if use_tls:
                    server.starttls()
                server.login(smtp_username, smtp_password)
                server.sendmail(sender_address, email_job.recipients, msg.as_string())
            return True

        except Exception as e:
            self._logger.error(f"Failed to send email: {str(e)}")
            if raise_on_error:
                raise
            return False

    def _resolve_locale(self, recipients, locale):
        """An explicit ``locale`` wins; otherwise the only recipient's stored language."""
        if locale:
            return locale
        return recipient_locale(
            getattr(self, "_db", None), recipients,
            getattr(getattr(self, "_config", None), "BABEL_PUBLIC_LOCALES", None),
        )

    def queue_email(
        self, template_name, subject, recipients, context,
        sender=None, attachments=None, extra_headers=None, plain_body=None,
        require_acknowledged=False, track=None, locale=None, bulk=False,
    ):
        """Queue an email; strict callers require an insert receipt without retries.

        ``bulk`` marks one message of a large batch: it is sent after all other mail.
        """
        locale = self._resolve_locale(recipients, locale)
        html_body, text_body = render_email(self._env, getattr(self, "_db", None), template_name, context, track, locale=locale)
        email_job = EmailJob(
            subject=translate_subject(subject, locale),
            recipients=recipients,
            body=plain_body if plain_body is not None else text_body,
            html=html_body,
            sender=sender,
            attachments=attachments,
            extra_headers=extra_headers,
            instance_id=self._instance_id,
        )

        def queue_document():
            return {**email_job.to_dict(), **({"bulk": True} if bulk else {})}

        if require_acknowledged:
            result = self._queue_collection.insert_one(queue_document())
            if not result.acknowledged:
                raise RuntimeError("Email queue insert was not acknowledged")
            return result.inserted_id

        retry_attempts = 3

        def attempt_insert(attempt):
            try:
                self._queue_collection.insert_one(queue_document())
            except Exception as e:
                self._logger.error(f"Failed to queue email: {str(e)}")
                if attempt < retry_attempts - 1:
                    self._logger.info("Retrying in 1 hour...")
                    self._start_retry_timer(3600, attempt_insert, [attempt + 1])
                else:
                    self._logger.error("Max retry attempts reached. Email not queued.")

        attempt_insert(0)

    def send_now(
        self, template_name, subject, recipients, context,
        sender=None, attachments=None, extra_headers=None, raise_on_error=False,
        track=None, locale=None,
    ):
        """Send email immediately without queueing"""
        locale = self._resolve_locale(recipients, locale)
        html_body, text_body = render_email(self._env, getattr(self, "_db", None), template_name, context, track, locale=locale)
        email_job = EmailJob(
            subject=translate_subject(subject, locale),
            recipients=recipients,
            body=text_body,
            html=html_body,
            sender=sender,
            attachments=attachments,
            extra_headers=extra_headers,
            instance_id=self._instance_id,
        )

        if raise_on_error:
            return self.send_email(email_job, raise_on_error=True)

        retry_attempts = 3

        def attempt_send(attempt):
            try:
                self.send_email(email_job)
            except Exception as e:
                self._logger.error(f"Failed to send email immediately: {str(e)}")
                if attempt < retry_attempts - 1:
                    self._logger.info("Retrying in 1 hour...")
                    self._start_retry_timer(3600, attempt_send, [attempt + 1])
                else:
                    self._logger.error("Max retry attempts reached. Email not sent.")

        attempt_send(0)

    def _die_when_no_jobs(self):
        """Wait until this instance's queue is empty"""
        while self._queue_collection.count_documents({"instance_id": self._instance_id}) > 0:
            time.sleep(1)
        self._logger.info("No email jobs in the queue. Stopping EmailSender.")
        return True
