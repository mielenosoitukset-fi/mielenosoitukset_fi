"""Rules and storage for the render signal counters (share of views without JavaScript).

One document per (Europe/Helsinki date, page kind, signal) in
``render_signal_daily``; nothing about the visitor or the page address is
stored. Standard library only, so the rules can be tested without the app.
"""

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

COLLECTION_NAME = "render_signal_daily"
RETENTION_DAYS = 400
SIGNALS = frozenset({"all", "script", "noscript", "canary"})
KINDS = frozenset({"home", "listing", "detail", "calendar", "information", "other"})
_HELSINKI = ZoneInfo("Europe/Helsinki")


def signals_enabled(config):
    """Both the site analytics switch and this feature's own switch must be on."""
    return bool(config.get("SITE_ANALYTICS_ENABLED", True)
                and config.get("SITE_ANALYTICS_RENDER_SIGNALS_ENABLED", False))


def should_count(method, signal, kind, headers, declared_bot):
    """Whether one request may be counted. ``headers`` only needs ``get``."""
    return (
        method == "GET"  # Flask also routes HEAD to a GET view.
        and signal in SIGNALS
        and kind in KINDS
        and headers.get("DNT") != "1"
        and headers.get("Sec-GPC") != "1"
        and headers.get("Sec-Fetch-Site") != "cross-site"
        and not declared_bot
    )


def helsinki_date(moment):
    """The Helsinki calendar date of ``moment``; a naive value means UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_HELSINKI).date()


def count_signal(collection, signal, kind, moment=None):
    """Add one to the daily counter. The caller has applied ``should_count``."""
    day = helsinki_date(moment or datetime.now(timezone.utc))
    expires_at = datetime.combine(day, time(), _HELSINKI) + timedelta(days=RETENTION_DAYS)
    collection.update_one(
        {"date": day.isoformat(), "kind": kind, "signal": signal},
        {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": expires_at}},
        upsert=True,
    )
