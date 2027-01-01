"""Migration: add storage/indexes for the daily render signal counters.

``render_signal_daily`` holds one document per (Helsinki-local date, page kind,
signal) with a count; a TTL index removes it when ``expires_at`` has passed.
"""

from mielenosoitukset_fi.utils.render_signals import COLLECTION_NAME, RETENTION_DAYS


def migrate_render_signals(db):
    """Ensure the counter collection exists with its unique and TTL indexes."""
    collection = db[COLLECTION_NAME]
    collection.create_index(
        [("date", 1), ("kind", 1), ("signal", 1)],
        unique=True,
        name="render_signal_daily_date_kind_signal",
    )
    collection.create_index(
        "expires_at",
        expireAfterSeconds=0,
        name="render_signal_daily_expiry",
    )
    return {
        "render_signal_daily_indexes": sorted(collection.index_information()),
        "render_signal_daily_retention_days": RETENTION_DAYS,
    }
