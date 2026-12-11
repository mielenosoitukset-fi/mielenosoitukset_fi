"""Whether the public site is closed (hätäsulku).

One definition for every reader. The shared public gate already treats a lock
set by the security cases (name ``security``) and the older one (name
``global``) alike; the dashboard card and the outreach pause used to read only
``global`` and showed "off" while the site was closed.
"""

import pymongo

LOCK_NAMES = ["global", "security"]


def site_locked(db, timeout=None) -> bool:
    """``timeout`` (seconds) bounds the whole read, server selection included."""
    query = {"name": {"$in": LOCK_NAMES}, "panic": True}
    if timeout is None:
        return bool(db.panic.find_one(query, {"_id": 1}))
    with pymongo.timeout(timeout):
        return bool(db.panic.find_one(query, {"_id": 1}))
