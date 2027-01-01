"""Links that are sent by email.

The scheme and host come from the configuration.
"""
import ipaddress
import re
from urllib.parse import urlsplit

from flask import current_app, has_request_context, request, url_for

from mielenosoitukset_fi.utils.logger import logger

SITE_ORIGIN = "https://mielenosoitukset.fi"


def _is_loopback(host):
    host = (host or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _origin(value):
    parts = urlsplit(str(value or "").strip())
    if parts.scheme in ("http", "https") and parts.hostname:
        return f"{parts.scheme}://{parts.netloc}"
    return None


def mail_url_for(endpoint, **values):
    """Absolute URL of ``endpoint`` for an email.

    Origin, in order: ``PUBLIC_ORIGIN``; ``SERVER_NAME``; ``WEBAUTHN_ORIGIN`` when it is
    a real site; the local address on a development server; otherwise the public site.
    """
    config = current_app.config
    origin = _origin(config.get("PUBLIC_ORIGIN"))
    if origin is None:
        if config.get("SERVER_NAME") or not has_request_context():
            return url_for(endpoint, _external=True, **values)
        configured = _origin(config.get("WEBAUTHN_ORIGIN"))
        if configured and not _is_loopback(urlsplit(configured).hostname):
            origin = configured
        elif re.fullmatch(r"[A-Za-z0-9.:\[\]-]+", request.host) and _is_loopback(
                urlsplit(f"//{request.host}").hostname):
            return url_for(endpoint, _external=True, **values)
        else:
            logger.error("PUBLIC_ORIGIN is not configured; email links use %s", SITE_ORIGIN)
            origin = SITE_ORIGIN
    return origin + url_for(endpoint, _external=False, **values)
