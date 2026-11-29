"""Background job: send queued SMS through our own Android phones.

    python -m mielenosoitukset_fi.scripts.deliver_sms

Does nothing unless ``SMS_GATEWAY_ENABLED`` is ``1``/``true``/``on``. See
``docs/sms-gateway.md``.
"""
import json

from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.utils import sms_gateway


def main(db=None, environ=None):
    if not sms_gateway.is_enabled(environ):
        return {"enabled": False}
    db = db if db is not None else DatabaseManager().get_instance().get_db()
    return {"enabled": True, **sms_gateway.deliver_pending(db, environ=environ)}


if __name__ == "__main__":
    print(json.dumps(main(), default=str))
