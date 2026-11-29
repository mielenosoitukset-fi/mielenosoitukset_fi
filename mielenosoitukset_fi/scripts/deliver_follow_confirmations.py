"""Background job: queue confirmation mails for follow subscriptions."""
from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.utils.follow_subscriptions import send_confirmations


def main(db=None):
    db = db if db is not None else DatabaseManager().get_instance().get_db()
    return send_confirmations(db)
