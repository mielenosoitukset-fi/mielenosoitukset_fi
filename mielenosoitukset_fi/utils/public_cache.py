"""Drop one demonstration from the public caches right after it changes state.

The Go public API keeps details in process and in Redis for up to 15 minutes.
A cancellation or restore must show at once, so Flask asks the local Go API
(loopback, ``POST /internal/cache/demonstration``, see ``go-api/cache_invalidate.go``)
to drop the entry and clear its Redis response namespace. The token is a keyed hash
of ``SECRET_KEY``; ``deploy/go-api/configure_environment.py`` derives the same value
for the Go service. Everything here is best effort: a failure is logged, never raised,
and the caches then expire on their own as before. Cloudflare is not purged here.
"""
import hashlib
import hmac
import json
import urllib.request

from flask import current_app, has_app_context

from mielenosoitukset_fi.utils.logger import logger

LABEL = b"moso-public-cache-invalidate-v1"
DEFAULT_URL = "http://127.0.0.1:8091"
PATH = "/internal/cache/demonstration"


def invalidation_token(secret: str) -> str:
    return hmac.new(secret.encode(), LABEL, hashlib.sha256).hexdigest()


def invalidate_public_demo(demo_id, *, opener=None) -> bool:
    """Ask the local Go API to forget ``demo_id``. True when it answered 200."""
    if not has_app_context():
        return False
    app_config = current_app.config
    secret = app_config.get("SECRET_KEY")
    if app_config.get("TESTING") or app_config.get("GO_CACHE_INVALIDATE") is False:
        return False
    if not isinstance(secret, str) or len(secret) < 32:
        return False
    url = str(app_config.get("GO_CACHE_INVALIDATE_URL") or DEFAULT_URL).rstrip("/") + PATH
    request = urllib.request.Request(
        url, data=json.dumps({"id": str(demo_id)}).encode(), method="POST",
        headers={"Content-Type": "application/json", "X-Cache-Token": invalidation_token(secret)},
    )
    try:
        with (opener or urllib.request.urlopen)(request, timeout=1.5) as response:
            return response.status == 200
    except Exception:
        logger.warning("Public cache invalidation failed for demonstration %s", demo_id)
        return False
