"""Background job: Bark pushes for city admin applications and overdue moderation reviews.

    python -m mielenosoitukset_fi.scripts.deliver_admin_alerts

On by default; ``BARK_CASE_ALERTS_ENABLED=0`` switches it off. Only admins who saved
their own Bark key are pushed to (see ``utils/admin_alerts.py``).
"""
import json

from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.utils import admin_alerts
from mielenosoitukset_fi.utils.logger import logger


def main(db=None, environ=None, sender=None):
    db = db if db is not None else DatabaseManager().get_instance().get_db()
    result = admin_alerts.deliver_event_alerts(db, environ=environ, sender=sender)
    if any(result.values()):
        logger.info("Admin alerts: %s", result)
    return result


if __name__ == "__main__":
    print(json.dumps(main(), default=str))
